"""
Gene Essentiality Scorer - Evo2 Integration

Scores gene essentiality using Evo2 foundation model.

Formula:
essentiality = base_score + evo2_delta_boost + variant_type_boost

Where:
- base_score: 0.2 (baseline)
- evo2_delta_boost: normalized Evo2 delta (0-0.5)
- variant_type_boost: truncation=0.3, frameshift=0.25, hotspot=0.2

Evo2 usage is reported per-variant via flags.evo2_called receipts; no aggregate claim.
"""
from typing import Dict, Optional, Tuple, Any
from urllib.parse import urlparse
import httpx
import logging
import os

from api.services.sequence_scorers.utils import (
    is_wide_window_tier as _is_wide_window_tier,
)
from .models import GeneEssentialityScore, EssentialityLevel, MutationInput
from .constants import (
    TRUNCATING_CONSEQUENCES,
    FRAMESHIFT_CONSEQUENCES,
    HOTSPOT_MUTATIONS,
    GENE_PATHWAY_MAP
)

logger = logging.getLogger(__name__)

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def evo2_scoring_disabled() -> bool:
    """True when SL must not call Evo2 / Modal.

    Reads the live env first so a process-level DISABLE_EVO2=true is honored even
    if api.config was imported earlier with the flag unset.
    """
    raw = os.getenv("DISABLE_EVO2")
    if raw is not None and str(raw).strip() != "":
        return str(raw).strip().lower() in ("true", "1", "yes")
    try:
        from api.config import DISABLE_EVO2, get_feature_flags

        if bool(DISABLE_EVO2):
            return True
        return bool(get_feature_flags().get("disable_evo2", False))
    except Exception:
        return False


def _is_in_process_api_base(api_base: Optional[str]) -> bool:
    """
    True when this scorer is running inside the backend and api_base is unset or
    points at loopback.

    Loopback HTTP is a silent-404 trap: a foreign process on :8000 (or a
    single-worker Render instance calling itself) can answer without ever
    reaching _score_variant_multi_core. In-process scoring skips that hop.
    """
    raw = ("" if api_base is None else str(api_base)).strip()
    if not raw:
        return True
    host = (urlparse(raw).hostname or "").strip().lower()
    return host in _LOOPBACK_HOSTS


class EssentialityScorer:
    """
    Score gene essentiality using Evo2 foundation model.
    
    Formula:
    essentiality = base_score + evo2_delta_boost + variant_type_boost
    
    Where:
    - base_score: 0.2 (baseline)
    - evo2_delta_boost: normalized Evo2 delta (0-0.5)
    - variant_type_boost: truncation=0.3, frameshift=0.25, hotspot=0.2
    
    Evo2 usage is reported per-variant via flags.evo2_called receipts; no aggregate claim.
    """
    
    def __init__(self, api_base: str = "http://127.0.0.1:8000"):
        self.api_base = api_base
        # Keep aligned with evo proxy timeouts (which may include Ensembl fetch + upstream compute).
        self.timeout = 60.0
    
    async def score(
        self,
        mutation: MutationInput,
        disease: str,
        model_id: Optional[str] = None,
    ) -> GeneEssentialityScore:
        """
        Score essentiality for a single gene mutation.
        
        Args:
            mutation: Mutation input (gene, position, etc.)
            disease: Disease context
        
        Returns:
            GeneEssentialityScore with full breakdown
        """
        gene = mutation.gene.upper()
        
        # Step 1: Get Evo2 sequence disruption score
        evo2_delta, evo2_window, evo2_receipt = await self._get_evo2_score(
            mutation, model_id=model_id
        )
        
        # Step 2: Calibrate Evo2 sequence disruption to [0, 1] using un-averaged sequence
        # log-likelihood shock (total_delta_nats = L_eff * max(0, -delta_mean)), falling
        # back to legacy _normalize_delta only if total_delta_nats is absent.
        from api.services.sequence_scorers.utils import (
            calibrate_evo2_nats_tiered,
            evo2_disruption_band,
        )
        raw_response = evo2_receipt.get("response") if isinstance(evo2_receipt, dict) else None
        # A non-200 remote response stores the body as a string. Treat that as
        # missing metadata rather than calling .get on a str.
        resp_meta = raw_response if isinstance(raw_response, dict) else {}
        resp_prov = resp_meta.get("provenance") if isinstance(resp_meta.get("provenance"), dict) else {}
        total_delta_nats = resp_meta.get("total_delta_nats")
        if total_delta_nats is None and resp_prov:
            total_delta_nats = resp_prov.get("total_delta_nats")
        # The band edges were measured at a specific tier AND window, so calibration
        # must be keyed on both: a 7B score taken at 1024bp is not comparable to the
        # 4096bp pilot and keeps the legacy 1B curve.
        scored_model = resp_prov.get("model") or model_id
        scored_window = resp_meta.get("window_used") or resp_prov.get("effective_length_bp")
        if total_delta_nats is not None and float(total_delta_nats or 0.0) > 0.0:
            sequence_disruption = calibrate_evo2_nats_tiered(
                float(total_delta_nats), model_id=scored_model, window_bp=scored_window
            )
        else:
            sequence_disruption = self._normalize_delta(evo2_delta)
        
        # Step 3: Check variant type flags
        flags = self._get_variant_flags(mutation)
        # HC source-of-truth boolean: did we actually get a usable Evo2 delta back?
        # (Do not infer from numeric magnitudes elsewhere.)
        receipt_min_delta = resp_meta.get("min_delta")
        flags["evo2_called"] = bool(evo2_receipt.get("ok") and (receipt_min_delta is not None))
        if evo2_scoring_disabled() or (isinstance(evo2_receipt, dict) and evo2_receipt.get("reason") == "evo2_disabled"):
            flags["evo2_called"] = False
            flags["evo2_disabled"] = True
        if flags.get("evo2_called") and total_delta_nats is not None:
            flags["evo2_delta_nats"] = round(float(total_delta_nats), 4)
            flags["evo2_calibrated_disruption"] = round(sequence_disruption, 4)
        # Carry tier + window + band so heuristic_controller can gate without
        # re-deriving them (and without assuming every score came from evo2_1b).
        if flags.get("evo2_called"):
            flags["evo2_model"] = scored_model
            flags["evo2_window_used"] = scored_window
            flags["evo2_selected_window_signed_delta"] = resp_meta.get(
                "selected_window_signed_delta"
            )
            flags["evo2_disruption_band"] = evo2_disruption_band(
                total_delta_nats, model_id=scored_model, window_bp=scored_window
            )
        # Attach a machine-readable receipt for auditability.
        flags["evo2_receipt"] = evo2_receipt
        evo2_error = None
        if isinstance(evo2_receipt, dict):
            evo2_error = evo2_receipt.get("evo2_error") or evo2_receipt.get("error")
            rec_prov = evo2_receipt.get("provenance")
            if not evo2_error and isinstance(rec_prov, dict):
                evo2_error = rec_prov.get("evo2_error")
        if evo2_error:
            flags["evo2_error"] = evo2_error
        
        # Step 4: Calculate essentiality score
        # When Evo2 is active, calibrated sequence disruption (0.55 weight) suffices on its own
        # to reach HIGH essentiality (>=0.70) for pathogenic variants (>12 nats) without string tags,
        # while keeping VUS/benign variants (<4 nats -> <0.20 disruption) in LOW (<0.50).
        base_score = 0.2 + (0.15 * 1)  # 0.35 base for having a mutation
        if flags.get("evo2_called"):
            type_boost = 0.0
            evo2_boost = sequence_disruption * 0.65
        else:
            evo2_boost = sequence_disruption * 0.55
            type_boost = 0.0
            if flags.get("truncation"):
                type_boost = max(type_boost, 0.35)
            if flags.get("frameshift"):
                type_boost = max(type_boost, 0.35)
            if flags.get("hotspot"):
                type_boost = max(type_boost, 0.25)
        
        essentiality_score = min(1.0, base_score + evo2_boost + type_boost)
        
        # Step 5: Determine level
        if essentiality_score >= 0.7:
            level = EssentialityLevel.HIGH
        elif essentiality_score >= 0.5:
            level = EssentialityLevel.MODERATE
        else:
            level = EssentialityLevel.LOW
        
        # Step 6: Get pathway impact (Evo2-driven first, flags fallback)
        pathway_impact = self._get_pathway_impact(gene, flags, sequence_disruption=sequence_disruption)
        
        # Step 7: Get functional consequence description
        functional_consequence = self._get_functional_consequence(mutation, flags, sequence_disruption=sequence_disruption)
        
        # Step 8: Calculate confidence
        confidence = self._calculate_confidence(evo2_delta, flags, sequence_disruption=sequence_disruption)
        
        return GeneEssentialityScore(
            gene=gene,
            essentiality_score=round(essentiality_score, 3),
            essentiality_level=level,
            sequence_disruption=round(sequence_disruption, 3),
            pathway_impact=pathway_impact,
            functional_consequence=functional_consequence,
            flags=flags,
            evo2_raw_delta=evo2_delta,
            evo2_window_used=evo2_window,
            confidence=round(confidence, 3)
        )
    
    async def _get_evo2_score(
        self,
        mutation: MutationInput,
        model_id: Optional[str] = None,
    ) -> Tuple[float, int, Dict[str, Any]]:
        """
        Call Evo2 API for sequence disruption score.

        Requests an explicit ~1kb context first (then larger fallbacks) so the proxy
        does not return a meaningless 0.0 min_delta from default tiny/wrong windows.

        Returns:
            Tuple of (delta_disruption, window_size, receipt) where delta_disruption is
            max(0, -min_delta): positive deltas are stabilizing and score 0.0 disruption,
            with the raw signed value kept in receipt["response"]["signed_min_delta"].
            window_size=0 indicates Evo2 window is unknown/not provided for this path.
        """
        if evo2_scoring_disabled():
            return 0.0, 0, {
                "ok": False,
                "engine": "evo_disabled",
                "reason": "evo2_disabled",
                "request": {
                    "chrom": mutation.chrom,
                    "pos": mutation.pos,
                    "ref": mutation.ref,
                    "alt": mutation.alt,
                    "assembly": "GRCh38",
                    "model_id": model_id,
                },
                "response": None,
                "error": None,
                "http_status": None,
            }

        # FIX: Use 'is not None' checks instead of truthiness
        # This correctly handles deletions with alt="" (empty string is valid for deletions)
        # Required fields: chrom, pos, ref (ref must have content for deletions)
        has_chrom = mutation.chrom is not None and mutation.chrom != ""
        has_pos = mutation.pos is not None and mutation.pos > 0
        has_ref = mutation.ref is not None and len(mutation.ref) > 0
        # alt can be empty string for deletions - that's valid!
        has_alt = mutation.alt is not None  # Empty string is OK
        
        if not (has_chrom and has_pos and has_ref and has_alt):
            logger.info(f"Missing allele-complete coords for {mutation.gene}: "
                       f"chrom={mutation.chrom}, pos={mutation.pos}, "
                       f"ref={mutation.ref}, alt={mutation.alt} - using fallback")
            return 0.0, 0, {
                "ok": False,
                "engine": "evo_proxy",
                "reason": "missing_allele_complete_fields",
                "request": {
                    "chrom": mutation.chrom,
                    "pos": mutation.pos,
                    "ref": mutation.ref,
                    "alt": mutation.alt,
                    "assembly": "GRCh38",
                },
                "response": None,
                "error": None,
            }
        
        req_payload = {
            "chrom": mutation.chrom,
            "pos": mutation.pos,
            "ref": mutation.ref,
            "alt": mutation.alt,
            # NOTE: evo proxy expects "assembly" (not "build").
            "assembly": "GRCh38",
            # evo2_7b/40b measure disruption at 4096bp; asking for the 1B focal ladder
            # on a wide tier made every SNV trip window_fallback (PDGFRA p.S755P read
            # 0.97 nats at 1024bp vs 8.34 at 4096bp on the same live endpoint).
            "windows": (
                [1024, 2048, 4096]
                if _is_wide_window_tier(model_id)
                else [128, 256, 512, 1024, 2048]
            ),
        }
        if model_id:
            req_payload["model_id"] = model_id

        def _parse_evo_data(data: Dict[str, Any], http_status: int = 200) -> Tuple[float, int, Dict[str, Any]]:
            min_delta = data.get("min_delta", None)
            try:
                min_delta_f = float(min_delta) if min_delta is not None else None
            except Exception:
                min_delta_f = None

            prov = data.get("provenance") if isinstance(data.get("provenance"), dict) else {}
            window_used = data.get("window_used") or prov.get("window_used") or prov.get("effective_length_bp")
            try:
                window_used_i = int(window_used) if window_used is not None else 0
            except Exception:
                window_used_i = 0

            total_nats = data.get("total_delta_nats") or prov.get("total_delta_nats")
            focal_delta = data.get("focal_delta") or prov.get("focal_delta")

            receipt = {
                "ok": min_delta_f is not None,
                "engine": "evo_proxy",
                "request": req_payload,
                "response": {
                    "min_delta": min_delta_f,
                    # The delta OF window_used, so window_used * max(0,-delta) closes
                    # back to total_delta_nats. The cross-window upstream minimum is
                    # carried separately and must not be used for that arithmetic.
                    "signed_min_delta": prov.get("selected_window_signed_delta", min_delta_f),
                    "selected_window_signed_delta": prov.get("selected_window_signed_delta"),
                    "upstream_min_delta": prov.get("upstream_min_delta", min_delta_f),
                    "upstream_min_delta_window": prov.get("upstream_min_delta_window"),
                    "total_delta_nats": total_nats,
                    "focal_delta": focal_delta,
                    "provenance": data.get("provenance"),
                    "window_used": window_used_i or None,
                },
                "http_status": http_status,
                "error": None,
            }
            # Directional: only a negative delta (alt less likely than ref) is disruption.
            # abs() here would score a stabilizing variant as if it were damaging.
            delta_disruption = max(0.0, -min_delta_f) if min_delta_f is not None else 0.0
            return delta_disruption, window_used_i, receipt

        async def _score_in_process() -> Tuple[float, int, Dict[str, Any]]:
            from api.routers.evo import _score_variant_multi_core

            data = await _score_variant_multi_core(req_payload) or {}
            parsed = _parse_evo_data(data, 200)
            parsed[2]["engine"] = "evo_in_process"
            return parsed

        # Inside the backend, loopback HTTP is never the right hop: a foreign
        # listener on :8000 answers 404 without raising ConnectError, so the old
        # fallback never fired and Evo2 silently scored 0.0. Call the core directly.
        if _is_in_process_api_base(self.api_base):
            try:
                return await _score_in_process()
            except Exception as inner_e:
                logger.error(
                    "In-process Evo2 scoring failed for %s: %s", mutation.gene, inner_e
                )
                err = str(inner_e)
                return 0.0, 0, {
                    "ok": False,
                    "engine": "evo_in_process",
                    "request": req_payload,
                    "response": None,
                    "http_status": None,
                    "error": err,
                    "evo2_error": err,
                    "provenance": {"evo2_error": err},
                }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    f"{self.api_base}/api/evo/score_variant_multi",
                    json=req_payload
                )
                if response.status_code == 200:
                    return _parse_evo_data(response.json() or {}, response.status_code)
                # Explicit remote api_base: a 404/5xx is a hard miss. Stamp it.
                # Returning 0.0 with error=None is how a dead URL used to look like
                # "no sequence disruption".
                status = int(response.status_code)
                err = f"HTTP {status} from {self.api_base}/api/evo/score_variant_multi"
                logger.error("Evo2 %s for %s", err, mutation.gene)
                return 0.0, 0, {
                    "ok": False,
                    "engine": "evo_proxy",
                    "request": req_payload,
                    "response": (response.text or "")[:500],
                    "http_status": status,
                    "error": err,
                    "evo2_error": err,
                    "provenance": {"evo2_error": err, "http_status": status},
                }
        except (httpx.ConnectError, httpx.ConnectTimeout) as conn_err:
            logger.error("Evo2 connection failed for %s: %s", mutation.gene, conn_err)
            return 0.0, 0, {
                "ok": False,
                "engine": "evo_proxy",
                "request": req_payload,
                "response": None,
                "http_status": None,
                "error": str(conn_err),
                "evo2_error": str(conn_err),
                "provenance": {"evo2_error": str(conn_err)},
            }
        except Exception as e:
            logger.error(f"Evo2 call failed for {mutation.gene}: {e}")
            return 0.0, 0, {
                "ok": False,
                "engine": "evo_proxy",
                "request": {
                    "chrom": mutation.chrom,
                    "pos": mutation.pos,
                    "ref": mutation.ref,
                    "alt": mutation.alt,
                    "assembly": "GRCh38",
                },
                "response": None,
                "http_status": None,
                "error": str(e),
                "evo2_error": str(e),
                "provenance": {"evo2_error": str(e)},
            }
    
    def _normalize_delta(self, delta: float) -> float:
        """
        Normalize Evo2 delta to 0-1 range.
        
        Based on observed distribution:
        - delta < 1: low impact
        - delta 1-3: moderate impact
        - delta > 3: high impact
        - delta > 5: very high impact
        """
        if delta <= 0:
            return 0.0
        elif delta < 1:
            return delta * 0.3  # 0-0.3
        elif delta < 3:
            return 0.3 + (delta - 1) * 0.2  # 0.3-0.7
        elif delta < 5:
            return 0.7 + (delta - 3) * 0.1  # 0.7-0.9
        else:
            return min(0.9 + (delta - 5) * 0.02, 1.0)  # 0.9-1.0
    
    def _get_variant_flags(self, mutation: MutationInput) -> Dict[str, bool]:
        """Determine variant type flags."""
        consequence = (mutation.consequence or "").lower()
        hgvs_p = mutation.hgvs_p or ""
        hgvs_p_lc = hgvs_p.lower()

        # Robustness: many upstream sources (IHC reports, germline panel summaries)
        # do not provide `consequence`, but do provide HGVS protein strings.
        #
        # Example: "p.K431Nfs*54" contains frameshift + premature stop, but consequence may be missing.
        trunc_from_consequence = any(t in consequence for t in TRUNCATING_CONSEQUENCES)
        fs_from_consequence = any(f in consequence for f in FRAMESHIFT_CONSEQUENCES)

        trunc_from_hgvs = ("*" in hgvs_p) or ("ter" in hgvs_p_lc) or ("stop" in hgvs_p_lc)
        fs_from_hgvs = ("fs" in hgvs_p_lc) or ("frameshift" in hgvs_p_lc)

        truncation = bool(trunc_from_consequence or trunc_from_hgvs)
        frameshift = bool(fs_from_consequence or fs_from_hgvs)

        # Heuristic: treat frameshift as truncating for pathway impact purposes when only HGVS is present.
        if frameshift:
            truncation = True

        return {
            "truncation": truncation,
            "frameshift": frameshift,
            "hotspot": self._is_hotspot(mutation.gene, hgvs_p),
            "missense": ("missense" in consequence) if consequence else ("missense" in hgvs_p_lc and not frameshift and not truncation),
            "splice": ("splice" in consequence) if consequence else ("splice" in hgvs_p_lc),
        }
    
    def _is_hotspot(self, gene: str, hgvs_p: str) -> bool:
        """Check if mutation is a known hotspot."""
        gene_hotspots = HOTSPOT_MUTATIONS.get(gene.upper(), [])
        return any(h in hgvs_p for h in gene_hotspots)
    
    def _get_pathway_impact(self, gene: str, flags: Dict[str, Any], sequence_disruption: float = 0.0) -> str:
        """Generate pathway impact description (Evo2 quantitative shock first, variant flags fallback)."""
        pathway = GENE_PATHWAY_MAP.get(gene, "Unknown pathway")
        
        if sequence_disruption >= 0.90 or flags.get('truncation') or flags.get('frameshift'):
            return f"{pathway} NON-FUNCTIONAL"
        elif sequence_disruption >= 0.75 or flags.get('hotspot'):
            return f"{pathway} COMPROMISED"
        elif sequence_disruption >= 0.45:
            return f"{pathway} moderately disrupted"
        elif flags.get('missense') and not flags.get('evo2_called'):
            return f"{pathway} potentially compromised"
        else:
            return f"{pathway} intact / VUS-level sequence signal"
    
    def _get_functional_consequence(self, mutation: MutationInput, flags: Dict[str, Any], sequence_disruption: float = 0.0) -> str:
        """Generate functional consequence description."""
        if flags.get('frameshift'):
            return "Frameshift → premature stop codon → loss of function"
        elif flags.get('truncation'):
            return "Truncating mutation → non-functional protein"
        elif sequence_disruption >= 0.90:
            return "Severe Evo2 sequence log-likelihood collapse → predicted loss of function"
        elif sequence_disruption >= 0.75:
            return "High Evo2 focal sequence disruption → predicted pathogenic functional impairment"
        elif flags.get('hotspot'):
            return "Hotspot mutation → known pathogenic"
        elif flags.get('evo2_called') and sequence_disruption < 0.25:
            return "Low Evo2 sequence disruption → passenger / benign-like VUS signal"
        elif flags.get('missense'):
            return "Missense variant → altered protein function"
        elif flags.get('splice'):
            return "Splice site variant → aberrant splicing"
        else:
            return "Variant effect uncertain"
    
    def _calculate_confidence(self, evo2_delta: float, flags: Dict[str, Any], sequence_disruption: float = 0.0) -> float:
        """Calculate confidence in essentiality score."""
        base_conf = 0.5
        
        # Quantitative Evo2 separation (strong high OR strong low negative-control signal) increases confidence
        if flags.get("evo2_called"):
            if sequence_disruption >= 0.80 or sequence_disruption <= 0.20:
                base_conf += 0.30
            else:
                base_conf += 0.20
        elif evo2_delta > 0:
            base_conf += 0.20
        
        # Structural LOF / hotspot corroboration
        if flags.get('truncation') or flags.get('frameshift'):
            base_conf += 0.10
        elif flags.get('hotspot'):
            base_conf += 0.05
        
        return min(base_conf, 0.95)


