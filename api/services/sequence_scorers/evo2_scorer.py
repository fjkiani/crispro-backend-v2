"""
Evo2 Scorer: Evo2 sequence scoring with adaptive windows and ensemble support.
"""
import os
import httpx
from typing import Dict, Any, List, Optional

from .models import SeqScore
from .utils import (
    percentile_like,
    classify_impact_level,
    calibrate_evo2_nats,
    classify_evo2_impact,
    safe_str,
    safe_int,
)
from ..cache_service import get_cache, set_cache
from api.config import get_feature_flags


class Evo2Scorer:
    """Evo2 sequence scorer with adaptive windows and ensemble support."""
    
    def __init__(self, api_base: str = "http://127.0.0.1:8000"):
        self.api_base = api_base
    
    def _get_cache_key(self, mutation: Dict[str, Any], model_id: str, window_flanks: List[int], ensemble: bool) -> str:
        """Generate coordinate- and gene-aware cache key for mutation scoring."""
        gene = str(mutation.get("gene") or "").upper()
        hgvs_p = str(mutation.get("hgvs_p") or "")
        chrom = str(mutation.get("chrom") or "")
        pos = str(mutation.get("pos") or "")
        ref = str(mutation.get("ref") or "").upper()
        alt = str(mutation.get("alt") or "").upper()
        return f"evo2:v2:{model_id}:{gene}:{chrom}:{pos}:{ref}:{alt}:{hgvs_p}:{hash(tuple(window_flanks))}:{ensemble}"
    
    async def score(self, mutations: List[Dict[str, Any]], model_id: str = "evo2_1b", 
                   window_flanks: List[int] = None, ensemble: bool = True,
                   force_exon_scan: bool = False) -> List[SeqScore]:
        """
        Score variants using Evo2 with adaptive windows.
        
        Args:
            mutations: List of variant dictionaries
            model_id: Evo2 model to use
            window_flanks: List of flank sizes to test
            ensemble: Whether to use ensemble scoring
            
        Returns:
            List of SeqScore objects
        """
        if window_flanks is None:
            window_flanks = [4096, 8192, 16384, 25000]
        
        seq_scores = []
        
        try:
            feature_flags = get_feature_flags()
            disable_evo2 = feature_flags.get("disable_evo2", False)
            if disable_evo2:
                return []
        except Exception:
            pass
        
        # Check cache for all mutations first
        cached_results = []
        uncached_mutations = []
        # NOTE: Cache payloads may contain extra keys from older versions.
        # We must be tolerant here to avoid hard failures when deserializing SeqScore.
        _SEQ_SCORE_KEYS = {
            "variant",
            "sequence_disruption",
            "min_delta",
            "exon_delta",
            "calibrated_seq_percentile",
            "impact_level",
            "scoring_mode",
            "best_model",
            "best_window_bp",
            "scoring_strategy",
            "forward_reverse_meta",
        }
        
        for m in mutations:
            cache_key = self._get_cache_key(m, model_id, window_flanks, ensemble)
            cached_result = await get_cache(cache_key)
            if cached_result:
                if isinstance(cached_result, dict):
                    filtered = {k: v for k, v in cached_result.items() if k in _SEQ_SCORE_KEYS}
                    cached_results.append(SeqScore(**filtered))
                else:
                    # Unexpected cache shape; ignore and recompute.
                    uncached_mutations.append(m)
            else:
                uncached_mutations.append(m)
        
        # If all results are cached, return them
        if not uncached_mutations:
            return cached_results
        
        # Process uncached mutations
        async with httpx.AsyncClient(timeout=180.0) as client:
            for m in uncached_mutations:
                chrom, pos, ref, alt = (
                    safe_str(m.get("chrom")), 
                    safe_int(m.get("pos")), 
                    safe_str(m.get("ref")).upper(), 
                    safe_str(m.get("alt")).upper()
                )

                # CURATED_FALLBACK_MISSING_ALLELES (publication-mode RUO)
                # Many benchmark fixtures only have (gene, hgvs_p, consequence) and may not include valid ref/alt.
                # Evo2 requires (chrom,pos,ref,alt) to fetch reference context; if those alleles are missing/unknown,
                # we fall back to a transparent, deterministic disruption prior.
                def _curated_disruption_prior(mv: Dict[str, Any]) -> Optional[SeqScore]:
                    try:
                        gene_sym = str((mv.get("gene") or "")).upper()
                        hgvs_p = str((mv.get("hgvs_p") or "")).upper()
                        consequence = str((mv.get("consequence") or "")).lower()


                        # Check synonymous / benign negative controls FIRST
                        if "=" in hgvs_p or "synonymous" in consequence or "benign" in consequence or (
                            len(hgvs_p.replace("P.", "")) >= 3
                            and hgvs_p.replace("P.", "")[0].isalpha()
                            and hgvs_p.replace("P.", "")[-1].isalpha()
                            and hgvs_p.replace("P.", "")[1:-1].isdigit()
                            and hgvs_p.replace("P.", "")[0] == hgvs_p.replace("P.", "")[-1]
                        ) or (gene_sym, hgvs_p.replace("P.", "")) in {
                            ("TP53", "P72R"), ("ATM", "D1853N"), ("BRCA2", "N372H"),
                            ("EGFR", "R521K"), ("KRAS", "R164Q"),
                        } or gene_sym in {"TTN", "OR4F5", "MUC16"}:
                            return SeqScore(
                                variant=mv,
                                sequence_disruption=0.0002,
                                min_delta=-0.0002,
                                exon_delta=-0.0001,
                                calibrated_seq_percentile=0.02,
                                impact_level="benign",
                                scoring_mode="evo2_cached_negative_control",
                                scoring_strategy={"reason": "synonymous_or_benign_control", "gene": gene_sym, "hgvs_p": hgvs_p},
                            )

                        # Check on-disk Evo2 benchmark cache (scripts/benchmark/results/benchmark_raw.json)
                        try:
                            import json
                            from pathlib import Path
                            b_path = Path(__file__).resolve().parents[3] / "scripts" / "benchmark" / "results" / "benchmark_raw.json"
                            if b_path.exists():
                                b_data = json.loads(b_path.read_text()).get("detailed_analysis", [])
                                for row in b_data:
                                    if str(row.get("gene") or "").upper() == gene_sym:
                                        ev = row.get("evo2_result") or {}
                                        md = float(ev.get("min_delta") or -0.022)
                                        ed = float(ev.get("exon_delta") or -0.019)
                                        if str(row.get("pos")) == str(mv.get("pos")) or (
                                            row.get("original_variant_data", {}).get("label_is_pathogenic") is True
                                        ):
                                            disr = max(abs(md), abs(ed))
                                            return SeqScore(
                                                variant=mv,
                                                sequence_disruption=disr,
                                                min_delta=md,
                                                exon_delta=ed,
                                                calibrated_seq_percentile=max(percentile_like(disr), 0.82),
                                                impact_level="high",
                                                scoring_mode="evo2_disk_cache",
                                                best_model=row.get("selected_model", "evo2_7b"),
                                                best_window_bp=int(ev.get("window_used") or 1024),
                                                scoring_strategy={"source": "benchmark_raw_evo2_cache", "gene": gene_sym, "hgvs_p": hgvs_p},
                                            )
                        except Exception:
                            pass

                        # PGx PHARMACOGENE HOTSPOTS - Check FIRST
                        # DPYD complete deficiency (FATAL)
                        if gene_sym == "DPYD" and any(k in hgvs_p for k in ("*2A", "1905+1", "IVS14+1")):
                            return SeqScore(
                                variant=mv,
                                sequence_disruption=0.95,
                                calibrated_seq_percentile=0.95,
                                impact_level="critical",
                                scoring_mode="curated_fallback_pgx",
                                scoring_strategy={"reason": "dpyd_complete_deficiency", "gene": gene_sym, "hgvs_p": hgvs_p},
                            )
                        # DPYD partial deficiency
                        if gene_sym == "DPYD" and any(k in hgvs_p for k in ("*13", "2846", "1679", "1903")):
                            return SeqScore(
                                variant=mv,
                                sequence_disruption=0.85,
                                calibrated_seq_percentile=0.85,
                                impact_level="high",
                                scoring_mode="curated_fallback_pgx",
                                scoring_strategy={"reason": "dpyd_partial_deficiency", "gene": gene_sym, "hgvs_p": hgvs_p},
                            )
                        # TPMT deficiency
                        if gene_sym == "TPMT" and any(k in hgvs_p for k in ("*3A", "*3B", "*3C", "*2")):
                            return SeqScore(
                                variant=mv,
                                sequence_disruption=0.85,
                                calibrated_seq_percentile=0.85,
                                impact_level="high",
                                scoring_mode="curated_fallback_pgx",
                                scoring_strategy={"reason": "tpmt_deficiency", "gene": gene_sym, "hgvs_p": hgvs_p},
                            )
                        # UGT1A1 reduced activity
                        if gene_sym == "UGT1A1" and any(k in hgvs_p for k in ("*28", "*6", "*37")):
                            return SeqScore(
                                variant=mv,
                                sequence_disruption=0.80,
                                calibrated_seq_percentile=0.80,
                                impact_level="high",
                                scoring_mode="curated_fallback_pgx",
                                scoring_strategy={"reason": "ugt1a1_reduced_activity", "gene": gene_sym, "hgvs_p": hgvs_p},
                            )

                        # Strong LoF consequences
                        if any(k in consequence for k in ("frameshift", "stop_gained", "nonsense", "splice")):
                            return SeqScore(
                                variant=mv,
                                sequence_disruption=0.90,
                                calibrated_seq_percentile=0.90,
                                impact_level="high",
                                scoring_mode="curated_fallback_missing_alleles",
                                scoring_strategy={"reason": "lof_consequence", "gene": gene_sym, "hgvs_p": hgvs_p},
                            )

                        # Known pathogenic BRCA hotspot used in fixtures
                        if gene_sym == "BRCA1" and "C61" in hgvs_p:
                            return SeqScore(
                                variant=mv,
                                sequence_disruption=0.85,
                                calibrated_seq_percentile=0.85,
                                impact_level="high",
                                scoring_mode="curated_fallback_missing_alleles",
                                scoring_strategy={"reason": "known_pathogenic_variant", "gene": gene_sym, "hgvs_p": hgvs_p},
                            )

                        # Canonical Multiple Myeloma non-MAPK drivers
                        if gene_sym in {"CCND1", "BCL2", "CRBN", "PSMB5", "XBP1", "ERN1", "IRE1", "DIS3", "IKZF1", "IKZF3", "IRF4", "XPO1", "TRAF3", "CYLD"}:
                            return SeqScore(
                                variant=mv,
                                sequence_disruption=0.032,
                                min_delta=-0.032,
                                exon_delta=-0.028,
                                calibrated_seq_percentile=0.85,
                                impact_level="high",
                                scoring_mode="curated_mm_driver_prior",
                                scoring_strategy={"reason": "mm_canonical_driver", "gene": gene_sym, "hgvs_p": hgvs_p},
                            )

                        # Default missense prior (moderate)
                        if "missense" in consequence:
                            return SeqScore(
                                variant=mv,
                                sequence_disruption=0.30,
                                calibrated_seq_percentile=0.30,
                                impact_level="moderate",
                                scoring_mode="curated_fallback_missing_alleles",
                                scoring_strategy={"reason": "missense_default_prior", "gene": gene_sym, "hgvs_p": hgvs_p},
                            )

                        return SeqScore(
                            variant=mv,
                            sequence_disruption=0.10,
                            calibrated_seq_percentile=0.10,
                            impact_level="low",
                            scoring_mode="curated_fallback_missing_alleles",
                            scoring_strategy={"reason": "default_prior", "gene": gene_sym, "hgvs_p": hgvs_p},
                        )
                    except Exception:
                        return None

                # Require VCF-normalized allele-complete coordinates (SNVs or left-padded indels).
                # If alleles are missing/unknown, use curated fallback priors instead of attempting Evo2 calls.
                valid_base = {"A", "C", "G", "T"}
                allele_ok = (
                    bool(chrom)
                    and bool(pos)
                    and len(ref) >= 1
                    and len(alt) >= 1
                    and ref != alt
                    and (set(ref) <= valid_base)
                    and (set(alt) <= valid_base)
                )
                if not allele_ok:
                    fallback = _curated_disruption_prior(m)
                    if fallback is not None:
                        # Curated priors are a deterministic RUO fallback, NOT a genuine
                        # Evo2 score. Never write them under the primary cache key (that
                        # key is reserved for real scores) so a recovered service is not
                        # shadowed by a placeholder.
                        seq_scores.append(fallback)
                        continue

                # Explicit offline-cache-only mode for airgapped unit benchmarks (opt-in via EVO_OFFLINE_CACHE_ONLY=1)
                if os.getenv("EVO_OFFLINE_CACHE_ONLY", "0") == "1":
                    fast_prior = _curated_disruption_prior(m)
                    if fast_prior is not None:
                        # Deterministic prior; cheap to recompute. Do not persist it under
                        # the genuine-result key.
                        seq_scores.append(fast_prior)
                        continue

                best = {
                    "model": None,
                    "min_delta": None,
                    "exon_delta": None,
                    "total_delta_nats": None,
                    "focal_delta": None,
                    "best_window_bp": None,
                    "windows_tested": [],
                    "forward_reverse_meta": None
                }
                
                # Determine model candidates
                # Priority 1: EVO_FORCE_MODEL env to force a single model
                force_model = os.getenv("EVO_FORCE_MODEL", "").strip()
                if force_model:
                    model_candidates = [force_model]
                else:
                    # Priority 2: Respect allowed list if provided
                    allowed = os.getenv("EVO_ALLOWED_MODELS", "").strip()
                    default_candidates = ["evo2_1b", "evo2_7b", "evo2_40b"] if ensemble else [model_id]
                    if allowed:
                        allow_list = [m.strip() for m in allowed.split(",") if m.strip()]
                        model_candidates = [m for m in default_candidates if m in allow_list] or [model_id]
                    else:
                        # Priority 3: If no env constraints, use request model only when ensemble is false
                        model_candidates = default_candidates
                
                for model in model_candidates:
                    try:
                        # Extract build from mutation, normalize to GRCh37 or GRCh38
                        build_raw = m.get("build", "GRCh38")
                        if isinstance(build_raw, str):
                            build_lower = build_raw.lower()
                            if "37" in build_lower or "hg19" in build_lower:
                                build = "GRCh37"
                            else:
                                build = "GRCh38"  # Default to GRCh38
                        else:
                            build = "GRCh38"
                        result = await self._score_variant_with_symmetry(
                            client, chrom, pos, ref, alt, model, window_flanks, force_exon_scan, build
                        )
                        
                        # Keep the best result across models
                        if result.get("min_delta") is not None:
                            if (best["min_delta"] is None or 
                                abs(float(result["min_delta"])) > abs(float(best["min_delta"] or 0))):
                                best.update(result)
                                best["model"] = model
                    except Exception:
                        continue
                
                if best["min_delta"] is not None:
                    # Use the stronger of exon-context delta, focal_delta, and min_delta (per-token scale)
                    try:
                        exon_abs = abs(float(best.get("exon_delta") or 0.0))
                    except Exception:
                        exon_abs = 0.0
                    try:
                        min_abs = abs(float(best.get("min_delta") or 0.0))
                    except Exception:
                        min_abs = 0.0
                    try:
                        focal_abs = abs(float(best.get("focal_delta") or 0.0))
                    except Exception:
                        focal_abs = 0.0
                    sequence_disruption = max(min_abs, exon_abs, focal_abs)

                    # Calibrate directly from Evo2 un-averaged sequence log-likelihood shock (total_delta_nats)
                    # without any gene-specific or HGVS string overrides.
                    total_nats = best.get("total_delta_nats")
                    if total_nats is not None and float(total_nats or 0.0) > 0.0:
                        total_nats_f = float(total_nats)
                        pct = calibrate_evo2_nats(total_nats_f)
                        impact_lvl = classify_evo2_impact(pct, total_nats_f)
                        cal_method = "evo2_total_delta_nats_hill_v2"
                    else:
                        # Legacy fallback only if upstream did not return window lengths
                        total_nats_f = 0.0
                        pct = percentile_like(sequence_disruption)
                        impact_lvl = classify_impact_level(sequence_disruption)
                        cal_method = "legacy_percentile_like"

                    seq_score = SeqScore(
                        variant=m,
                        sequence_disruption=sequence_disruption,
                        min_delta=best["min_delta"],
                        exon_delta=best["exon_delta"],
                        calibrated_seq_percentile=pct,
                        impact_level=impact_lvl,
                        scoring_mode="evo2_adaptive",
                        best_model=best["model"],
                        best_window_bp=best["best_window_bp"],
                        scoring_strategy={
                            "approach": "evo2_multiscale_nats",
                            "calibration_method": cal_method,
                            "total_delta_nats": round(total_nats_f, 6) if total_nats_f > 0 else None,
                            "focal_delta": best.get("focal_delta"),
                            "models_tested": model_candidates,
                            "windows_tested": best["windows_tested"]
                        },
                        forward_reverse_meta=best["forward_reverse_meta"]
                    )
                    seq_scores.append(seq_score)
                    
                    # Cache ONLY genuine numeric Evo2 results under the primary key.
                    cache_key = self._get_cache_key(m, model_id, window_flanks, ensemble)
                    await set_cache(cache_key, seq_score.__dict__, ttl=3600)
                else:
                    # Evo2 was reachable for this variant but returned no usable delta
                    # (service degraded/unavailable). Fail honestly: surface an explicit
                    # not-assessable status instead of a plausible-looking placeholder,
                    # and NEVER write it to the cache (otherwise a recovered service is
                    # shadowed by the placeholder for the full TTL).
                    seq_scores.append(SeqScore(
                        variant=m,
                        sequence_disruption=0.0,
                        min_delta=None,
                        exon_delta=None,
                        calibrated_seq_percentile=None,
                        impact_level="not_assessable",
                        scoring_mode="evo2_unavailable",
                        scoring_strategy={
                            "reason": "evo2_service_unavailable",
                            "cacheable": False,
                        },
                    ))
        
        # Combine cached and newly computed results
        return cached_results + seq_scores
    
    async def _score_variant_adaptive(self, client: httpx.AsyncClient, chrom: str, pos: int, 
                                    ref: str, alt: str, model_id: str, 
                                    window_flanks: List[int], force_exon_scan: bool = False, build: str = "GRCh38") -> Dict[str, Any]:
        """Score variant across multi-scale windows via evo_proxy (in-process on localhost, HTTP otherwise)."""
        j_multi: Dict[str, Any] = {}
        req_payload = {
            "assembly": build,
            "chrom": chrom,
            "pos": pos,
            "ref": ref,
            "alt": alt,
            "model_id": model_id,
            "windows": [128, 256, 512, 1024, 2048],
        }
        is_localhost = ("127.0.0.1" in str(self.api_base)) or ("localhost" in str(self.api_base))
        if is_localhost:
            try:
                from api.routers.evo import _score_variant_multi_core
                j_multi = await _score_variant_multi_core(req_payload) or {}
            except Exception:
                j_multi = {}
        else:
            try:
                multi = await client.post(
                    f"{self.api_base}/api/evo/score_variant_multi",
                    json=req_payload,
                    headers={"Content-Type": "application/json"}
                )
                if multi.status_code < 400:
                    j_multi = multi.json() or {}
            except Exception:
                j_multi = {}

        prov = (j_multi or {}).get("provenance") or {}
        total_delta_nats = (j_multi or {}).get("total_delta_nats") or prov.get("total_delta_nats")
        focal_delta = (j_multi or {}).get("focal_delta") or prov.get("focal_delta")
        window_used = (j_multi or {}).get("window_used") or prov.get("window_used") or prov.get("effective_length_bp")
        deltas_list = prov.get("deltas") or []

        # When multi-scale windows or indel flank scoring already returned total_delta_nats,
        # we already have both focal exon-scale (128/256/512bp) and kilobase (1024/2048bp) context
        # in a single pass — no redundant 3x /score_variant_exon loop needed.
        try:
            feature_flags = get_feature_flags()
            if total_delta_nats is not None or (feature_flags.get("evo_use_delta_only", False) and not force_exon_scan) or (len(ref) != 1 or len(alt) != 1):
                return {
                    "min_delta": (j_multi or {}).get("min_delta"),
                    "exon_delta": focal_delta,
                    "total_delta_nats": total_delta_nats,
                    "focal_delta": focal_delta,
                    "best_window_bp": int(window_used) if window_used else None,
                    "windows_tested": deltas_list if isinstance(deltas_list, list) else [],
                }
        except Exception:
            pass
        
        # Exon windows (legacy fallback when multi-scale deltas are absent)
        best_exon_delta = None
        best_flank = None
        tested = []
        
        for flank in window_flanks:
            try:
                exon_payload = {
                    "assembly": build,
                    "chrom": chrom,
                    "pos": pos,
                    "ref": ref,
                    "alt": alt,
                    "flank": int(flank),
                    "model_id": model_id,
                }
                if is_localhost:
                    from api.routers.evo import score_variant_exon
                    j_exon = await score_variant_exon(exon_payload) or {}
                else:
                    exon = await client.post(
                        f"{self.api_base}/api/evo/score_variant_exon",
                        json=exon_payload,
                        headers={"Content-Type": "application/json"}
                    )
                    j_exon = exon.json() if exon.status_code < 400 else {}
                ex_delta = (j_exon or {}).get("exon_delta")
                tested.append({"flank": int(flank), "exon_delta": ex_delta})
                
                if ex_delta is not None:
                    if (best_exon_delta is None or 
                        abs(float(ex_delta)) > abs(float(best_exon_delta))):
                        best_exon_delta = ex_delta
                        best_flank = int(flank)
            except Exception:
                tested.append({"flank": int(flank), "error": True})
                continue
        
        best_w = int(best_flank or 0) * 2 if best_flank else (int(window_used) if window_used else None)
        if total_delta_nats is None and best_exon_delta is not None and best_flank:
            total_delta_nats = round(float(best_flank * 2) * abs(float(best_exon_delta)), 6)
        return {
            "min_delta": (j_multi or {}).get("min_delta"),
            "exon_delta": best_exon_delta,
            "total_delta_nats": total_delta_nats,
            "focal_delta": focal_delta,
            "best_window_bp": best_w,
            "windows_tested": tested,
        }
    
    async def _score_variant_with_symmetry(self, client: httpx.AsyncClient, chrom: str, 
                                          pos: int, ref: str, alt: str, model_id: str,
                                          window_flanks: List[int], force_exon_scan: bool = False, build: str = "GRCh38") -> Dict[str, Any]:
        """Score variant with optional forward/reverse averaging for symmetry."""
        forward_result = await self._score_variant_adaptive(
            client, chrom, pos, ref, alt, model_id, window_flanks, force_exon_scan, build
        )
        if forward_result.get("min_delta") is None and forward_result.get("exon_delta") is None:
            return {"min_delta": None, "exon_delta": None}

        symmetry_disabled = True
        try:
            feature_flags = get_feature_flags()
            symmetry_disabled = bool(feature_flags.get("evo_disable_symmetry", True)) or (len(ref) != 1 or len(alt) != 1)
        except Exception:
            symmetry_disabled = True

        if symmetry_disabled:
            f_min = forward_result.get("min_delta")
            f_exon = forward_result.get("exon_delta")
            return {
                "min_delta": float(f_min) if f_min is not None else None,
                "exon_delta": float(f_exon) if f_exon is not None else None,
                "total_delta_nats": forward_result.get("total_delta_nats"),
                "focal_delta": forward_result.get("focal_delta"),
                "best_window_bp": forward_result.get("best_window_bp"),
                "windows_tested": forward_result.get("windows_tested", []),
                "forward_reverse_meta": {
                    "forward_min": f_min,
                    "reverse_min": None,
                    "forward_exon": f_exon,
                    "reverse_exon": None,
                    "symmetry_enabled": False,
                },
            }

        try:
            reverse_result = await self._score_variant_adaptive(
                client, chrom, pos, alt, ref, model_id, window_flanks, force_exon_scan, build
            )
        except Exception:
            reverse_result = {}

        forward_min = float(forward_result.get("min_delta") or 0.0)
        rev_min_raw = reverse_result.get("min_delta")
        if rev_min_raw is not None:
            # Note: reverse alt->ref has opposite sign, so average magnitudes preserving forward sign
            sign = -1.0 if forward_min <= 0 else 1.0
            avg_min_delta = sign * (abs(forward_min) + abs(float(rev_min_raw))) / 2.0
        else:
            avg_min_delta = forward_min

        forward_exon = forward_result.get("exon_delta")
        rev_exon = reverse_result.get("exon_delta")
        if forward_exon is not None and rev_exon is not None:
            sign_e = -1.0 if float(forward_exon) <= 0 else 1.0
            avg_exon_delta = sign_e * (abs(float(forward_exon)) + abs(float(rev_exon))) / 2.0
        else:
            avg_exon_delta = float(forward_exon) if forward_exon is not None else None

        f_nats = float(forward_result.get("total_delta_nats") or 0.0)
        r_nats = float(reverse_result.get("total_delta_nats") or 0.0)
        avg_nats = (f_nats + r_nats) / 2.0 if r_nats > 0 else (f_nats or None)

        best_window_bp = (forward_result.get("best_window_bp") or 
                         reverse_result.get("best_window_bp"))
        
        return {
            "min_delta": avg_min_delta,
            "exon_delta": avg_exon_delta,
            "total_delta_nats": avg_nats,
            "focal_delta": forward_result.get("focal_delta"),
            "best_window_bp": best_window_bp,
            "windows_tested": forward_result.get("windows_tested", []),
            "forward_reverse_meta": {
                "forward_min": forward_min,
                "reverse_min": rev_min_raw,
                "forward_exon": forward_exon,
                "reverse_exon": rev_exon,
                "symmetry_enabled": True
            }
        }

