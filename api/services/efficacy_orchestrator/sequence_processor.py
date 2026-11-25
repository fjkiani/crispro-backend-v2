"""
Sequence Processor: Handles sequence scoring orchestration.
"""
import os
from typing import Dict, Any, List, Tuple

from .models import EfficacyRequest
from ..sequence_scorers import FusionAMScorer, Evo2Scorer, MassiveOracleScorer, SeqScore
from api.config import get_feature_flags


class SequenceProcessor:
    """Handles sequence scoring using appropriate scorers."""
    
    def __init__(self, fusion_scorer: FusionAMScorer = None,
                 evo_scorer: Evo2Scorer = None,
                 massive_scorer: MassiveOracleScorer = None):
        self.fusion_scorer = fusion_scorer or FusionAMScorer()
        self.evo_scorer = evo_scorer or Evo2Scorer()
        self.massive_scorer = massive_scorer or MassiveOracleScorer()
    
    async def score_sequences(self, request: EfficacyRequest, feature_flags: Dict[str, Any]) -> Tuple[List[SeqScore], Dict[str, Any]]:
        """Score sequences using appropriate scorer and return engine receipts."""
        fusion_url = os.getenv("FUSION_AM_URL")
        disable_fusion = feature_flags.get("disable_fusion", False)
        disable_evo2 = feature_flags.get("disable_evo2", False)

        def _sort_scores(scores: List[SeqScore]) -> List[SeqScore]:
            """
            IMPORTANT: some downstream logic historically assumed `seq_scores[0]` is the
            most-informative variant. Make that deterministic by sorting high→low.
            """
            try:
                return sorted(
                    scores or [],
                    key=lambda s: (
                        float(getattr(s, "calibrated_seq_percentile", 0.0) or 0.0),
                        float(getattr(s, "sequence_disruption", 0.0) or 0.0),
                    ),
                    reverse=True,
                )
            except Exception:
                return scores or []

        # For "true" scoring, we require VCF-normalized allele-complete coordinates
        # (SNVs or left-padded indels with non-empty A/C/G/T ref!=alt; never ad-hoc '-' or '').
        valid_base = {"A", "C", "G", "T"}

        def _as_int(v: Any):
            try:
                return int(v)
            except Exception:
                return None

        def _allele_complete_vcf(m: Dict[str, Any]) -> bool:
            try:
                if not isinstance(m, dict):
                    return False
                chrom = m.get("chrom")
                pos = _as_int(m.get("pos"))
                ref = (m.get("ref") or "").upper()
                alt = (m.get("alt") or "").upper()
                if not chrom or not pos:
                    return False
                if len(ref) < 1 or len(alt) < 1 or ref == alt:
                    return False
                if not (set(ref) <= valid_base) or not (set(alt) <= valid_base):
                    return False
                return True
            except Exception:
                return False

        def _allele_complete_snv(m: Dict[str, Any]) -> bool:
            return (
                _allele_complete_vcf(m)
                and len(str(m.get("ref") or "")) == 1
                and len(str(m.get("alt") or "")) == 1
            )

        opts = request.options or {}
        true_scoring_required = bool(opts.get("true_scoring_required", False))
        allow_heuristic_requested = bool(opts.get("allow_heuristic_sequence", False))
        allow_heuristic_effective = bool(allow_heuristic_requested and (not true_scoring_required))

        # Engine receipts (manager-required).
        receipts: Dict[str, Any] = {
            "engine_used": "none",  # evo2 | fusion_am | massive_oracle | heuristic | none
            "true_scoring_required": true_scoring_required,
            "allow_heuristic_sequence": allow_heuristic_effective,
            "heuristic_used": False,
            "variants_sent_to_engine": [],
            "variants_excluded": [],
        }

        def _variant_key(m: Dict[str, Any]) -> str:
            try:
                return f"{m.get('gene','')}|{m.get('chrom','')}|{m.get('pos','')}|{m.get('ref','')}|{m.get('alt','')}"
            except Exception:
                return str(id(m))

        # Coordinate resolution BEFORE the allele-completeness filter.
        #
        # This is the interception point that actually matters for the efficacy
        # pipeline. A mutation supplied as {"gene": "KRAS", "hgvs_p": "p.G12D"}
        # has no chrom/pos/ref/alt, so every branch below excludes it and the run
        # returns zero drugs with engine_used="none". Resolving here converts a
        # resolvable protein change into an allele-complete SNV so Evo2 receives
        # something it can score.
        #
        # Fails closed: an unresolvable or ambiguous change is left exactly as it
        # arrived and is then excluded by the same filter as before. The resolver
        # never guesses a coordinate and never overwrites a supplied one, so a
        # caller who provides coordinates gets their own coordinates scored.
        mutations_in = list(request.mutations or [])
        try:
            if os.getenv("MYVARIANT_RESOLVE_ENABLED", "1") in ("1", "true", "yes"):
                from ..variant_resolution import resolve_mutations as _resolve_mutations
                mutations_in, _res_receipt = await _resolve_mutations(
                    mutations_in, assembly="GRCh38"
                )
                receipts["coordinate_resolution"] = _res_receipt
            else:
                receipts["coordinate_resolution"] = {"resolver": "myvariant.info", "enabled": False}
        except Exception as exc:
            # Resolution is an enrichment step. If it breaks, the pipeline must
            # behave exactly as it did before it existed, not fail the request.
            receipts["coordinate_resolution"] = {
                "resolver": "myvariant.info",
                "enabled": True,
                "resolver_error": "%s: %s" % (type(exc).__name__, exc),
                "fell_back_to_unresolved_mutations": True,
            }
            mutations_in = list(request.mutations or [])

        # Track exclusions early and deterministically.
        scorable_mutations: List[Dict[str, Any]] = []
        seen = set()
        for m in mutations_in:
            if not isinstance(m, dict):
                continue
            k = _variant_key(m)
            if k in seen:
                continue
            seen.add(k)

            chrom = m.get("chrom")
            pos = _as_int(m.get("pos"))
            ref = (m.get("ref") or "").upper()
            alt = (m.get("alt") or "").upper()
            if not chrom or not pos:
                receipts["variants_excluded"].append({"variant": {"gene": m.get("gene"), "hgvs_p": m.get("hgvs_p"), "hgvs_c": m.get("hgvs_c")}, "reason": "missing_chrom_or_pos"})
                continue
            if not ref or not alt:
                receipts["variants_excluded"].append({"variant": {"gene": m.get("gene"), "chrom": chrom, "pos": pos, "ref": m.get("ref"), "alt": m.get("alt")}, "reason": "missing_ref_or_alt"})
                continue
            if ref in ("-", ".") or alt in ("-", "."):
                receipts["variants_excluded"].append({"variant": {"gene": m.get("gene"), "chrom": chrom, "pos": pos, "ref": m.get("ref"), "alt": m.get("alt")}, "reason": "non_snv_requires_normalization"})
                continue
            if not (set(ref) <= valid_base) or not (set(alt) <= valid_base) or ref == alt:
                receipts["variants_excluded"].append({"variant": {"gene": m.get("gene"), "chrom": chrom, "pos": pos, "ref": m.get("ref"), "alt": m.get("alt")}, "reason": "invalid_base"})
                continue
            if _allele_complete_vcf(m):
                scorable_mutations.append(m)
        
        # Try Fusion first (ONLY for GRCh38 missense SNVs, and ONLY if ALL scorable variants are Fusion-eligible)
        if fusion_url and not disable_fusion:
            try:
                # P0 Gate: Only use Fusion for GRCh38 missense SNVs
                fusion_eligible = []
                for m in scorable_mutations:
                    build = str(m.get("build", "")).lower()
                    consequence = str(m.get("consequence", "")).lower()
                    is_grch38 = build in ["grch38", "hg38", "38"]
                    is_missense = "missense" in consequence
                    if _allele_complete_snv(m) and is_grch38 and is_missense:
                        fusion_eligible.append(m)
                
                # IMPORTANT: Only short-circuit to Fusion if it can score ALL scorable variants.
                # Otherwise we'd drop indels or non-missense SNVs on the floor.
                if fusion_eligible and len(fusion_eligible) == len(scorable_mutations):
                    receipts["variants_sent_to_engine"] = [
                        {"gene": m.get("gene"), "chrom": m.get("chrom"), "pos": m.get("pos"), "ref": m.get("ref"), "alt": m.get("alt"), "build": m.get("build"), "consequence": m.get("consequence")}
                        for m in fusion_eligible
                    ]
                    scores = await self.fusion_scorer.score(fusion_eligible)
                    if scores:
                        receipts["engine_used"] = "fusion_am"
                        return _sort_scores(scores), receipts
            except Exception:
                pass
        
        # Try Evo2 (supports both SNVs and VCF-normalized indels via evo_proxy)
        if not disable_evo2 and scorable_mutations:
            try:
                window_flanks = [4096, 8192, 16384] if request.options.get("adaptive", True) else [4096]
                ensemble = False  # hard-disable multi-model to 1B only
                # Force exon scan when ablation includes S (default) to capture missense impact
                force_exon = True
                import logging
                logger = logging.getLogger(__name__)
                logger.info(
                    f"🔬 Attempting Evo2 scoring for {len(scorable_mutations)} allele-complete variants with model {request.model_id}"
                )
                receipts["variants_sent_to_engine"] = [
                    {"gene": m.get("gene"), "chrom": m.get("chrom"), "pos": m.get("pos"), "ref": m.get("ref"), "alt": m.get("alt"), "build": m.get("build"), "consequence": m.get("consequence")}
                    for m in scorable_mutations
                ]
                scores = await self.evo_scorer.score(
                    scorable_mutations, request.model_id, window_flanks, ensemble, force_exon_scan=force_exon
                )
                if scores:
                    logger.info(f"✅ Evo2 scoring successful: {len(scores)} scores returned")
                    receipts["engine_used"] = "evo2"
                    return _sort_scores(scores), receipts
                else:
                    logger.warning(f"⚠️ Evo2 scoring returned empty results")
            except Exception as e:
                import logging
                logger = logging.getLogger(__name__)
                logger.error(f"❌ Evo2 scoring failed: {e}", exc_info=True)
                pass

        # Heuristic fallback (L1 / missing coords):
        # If we have mutations but none are scorable (no GRCh38 coords), Evo2/Fusion will return empty.
        # In that case, allow a conservative RUO heuristic to keep the S/P/E pipeline functional
        # for "preview" contexts (fast mode / explicit opt-in).
        try:
            # IMPORTANT: Heuristic scoring must be explicit opt-in.
            # Do NOT enable heuristics just because a request is "fast".
            allow_heuristic = allow_heuristic_effective

            def _has_coords(m: Dict[str, Any]) -> bool:
                return (
                    m is not None
                    and m.get("chrom") is not None
                    and m.get("pos") is not None
                    and m.get("ref") is not None
                    and m.get("alt") is not None
                )

            any_coords = any(_has_coords(m) for m in (request.mutations or []))
            if allow_heuristic and (request.mutations or []) and not any_coords:
                heuristic_scores: List[SeqScore] = []
                for m in (request.mutations or []):
                    if not isinstance(m, dict):
                        continue
                    hgvs_p_raw = str(m.get("hgvs_p") or "")
                    hgvs_p = hgvs_p_raw.lower()
                    hgvs_c_raw = str(m.get("hgvs_c") or m.get("variant") or "")
                    hgvs_c = hgvs_c_raw.lower()
                    consequence = str(m.get("consequence") or "").lower()

                    # Note: In L1 preview we often have hgvs_c (e.g., "c.1293delA") but no hgvs_p.
                    # We use conservative heuristics to infer truncation-like impact from hgvs_c indels.
                    c_indel_like = False
                    try:
                        if hgvs_c:
                            # Basic indel cues (del/dup/ins) - treat as frameshift-like in RUO preview,
                            # unless explicitly delins (often more complex).
                            if ("delins" not in hgvs_c) and (("del" in hgvs_c) or ("dup" in hgvs_c) or ("ins" in hgvs_c)):
                                c_indel_like = True
                    except Exception:
                        c_indel_like = False

                    frameshift = (
                        ("fs" in hgvs_p)
                        or ("frameshift" in hgvs_p)
                        or ("frameshift" in consequence)
                        or c_indel_like
                    )
                    truncation = (
                        frameshift
                        or ("*" in hgvs_p_raw)
                        or ("ter" in hgvs_p)
                        or ("stop" in hgvs_p)
                        or ("stop_gained" in consequence)
                    )
                    splice = ("splice" in consequence) or ("splice" in hgvs_p)
                    missense = ("missense" in consequence) or (hgvs_p.startswith("p.") and not truncation and not splice and "del" not in hgvs_p and "ins" not in hgvs_p)

                    # Conservative, deterministic mappings (RUO):
                    # - Truncation/frameshift implies high disruption.
                    # - Splice implies major disruption.
                    # - Missense implies moderate disruption.
                    if truncation:
                        sequence_disruption = 0.12
                        calibrated_pct = 0.95
                        impact_level = "catastrophic"
                    elif splice:
                        sequence_disruption = 0.08
                        calibrated_pct = 0.85
                        impact_level = "major"
                    elif missense:
                        sequence_disruption = 0.03
                        calibrated_pct = 0.60
                        impact_level = "moderate"
                    else:
                        sequence_disruption = 0.01
                        calibrated_pct = 0.50
                        impact_level = "minor"

                    heuristic_scores.append(
                        SeqScore(
                            variant=m,
                            sequence_disruption=sequence_disruption,
                            min_delta=None,
                            exon_delta=None,
                            calibrated_seq_percentile=calibrated_pct,
                            impact_level=impact_level,
                            scoring_mode="heuristic_hgvs_no_coords",
                            best_model=request.model_id,
                            best_window_bp=None,
                            scoring_strategy={"source": "heuristic", "reason": "missing_coords"},
                            forward_reverse_meta={"note": "heuristic fallback; no genomic coordinates provided"},
                        )
                    )

                if heuristic_scores:
                    receipts["engine_used"] = "heuristic"
                    receipts["heuristic_used"] = True
                    # Heuristics do not send variants to any external engine.
                    receipts["variants_sent_to_engine"] = []
                    return heuristic_scores, receipts
        except Exception:
            # Never fail the pipeline due to heuristic logic; fall through to massive/empty.
            pass
        
        # Try Massive Oracle if enabled
        massive_impact = request.options.get("massive_impact", False)
        massive_real = request.options.get("massive_real_context", False)
        enable_massive = feature_flags.get("enable_massive_modes", False)
        
        if enable_massive:
            if massive_real:
                try:
                    scores = await self.massive_scorer.score_real_context(request.mutations)
                    if scores:
                        receipts["engine_used"] = "massive_oracle"
                        receipts["variants_sent_to_engine"] = [{"note": "massive_real_context", "count": len(request.mutations or [])}]
                        return scores, receipts
                except Exception:
                    pass
            
            if massive_impact:
                try:
                    scores = await self.massive_scorer.score_synthetic(request.mutations)
                    if scores:
                        receipts["engine_used"] = "massive_oracle"
                        receipts["variants_sent_to_engine"] = [{"note": "massive_synthetic", "count": len(request.mutations or [])}]
                        return scores, receipts
                except Exception:
                    pass
        
        return [], receipts



        return []


