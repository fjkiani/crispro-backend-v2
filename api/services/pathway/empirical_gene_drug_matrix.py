"""
Empirical Gene x Drug Pharmacogenomic Matrix Resolver (Tier A + Tier B + Tier C).

Architecture & Invariants:
  - ZERO hardcoded gene-name or drug-name conditional branches (enforced by AST gate
    tests/architecture/test_zero_hardcoded_pharmacogenomics.py).
  - Singleton cached O(1) in-memory lookup (<1 ms per evaluation) backed by:
      1) Tier A: Portable pure-NumPy S2 Synthetic Lethality ML ensemble
         (crispro_sl_ml_v1_portable.json + sl_5layer_feature_store_v1.json, LOAO AUROC=0.9716).
      2) Tier B: 4-confounder-controlled (lineage + MSI + TMB + growth-rate + LOO-lineage)
         empirical GDSC1/2 + DepMap CRISPR Chronos + CIViC matrix
         (empirical_gene_drug_matrix_v1.json, 5,064,353 contrasts).
      3) Tier C: Explicit pathway-alignment prior fallback with mandatory unvalidated
         provenance badge and confidence ceiling (<= 0.55).
  - Bilateral signed scoring: evaluates BOTH positive sensitivity (support_score in [0, 1])
    AND empirical resistance / hard-negative falsification (contradiction_score in [0, 1])
    across ALL disrupted alterations in the patient profile simultaneously.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

logger = logging.getLogger(__name__)

_EXPECTED_EMPIRICAL_MATRIX_RAW_SHA256 = (
    "93ac4d8382ba9afeb56fd5a945973efaffdb7ee03830c2b8666fb1486b4b7b49"
)
_EXPECTED_EMPIRICAL_MATRIX_CANONICAL_SHA256 = (
    "51bc8a2e758189dfd3167fa643684c64e3ea4586630b176602905e1f8fc267dc"
)

_LOF_CONSEQUENCE_TOKENS = (
    "frameshift",
    "stop_gained",
    "nonsense",
    "splice_donor",
    "splice_acceptor",
    "start_lost",
    "truncat",
    "lof",
    "loss_of_function",
)
_AMP_TOKENS = ("amplification", "copy_number_gain", "high_level_gain", "cna_amp")
_DEL_TOKENS = ("deep_deletion", "homdel", "homozygous_deletion", "copy_number_loss", "cna_del")
_PATHOGENIC_CLASS_TOKENS = ("pathogenic", "likely_pathogenic", "oncogenic", "likely_oncogenic")
_EXPECTED_SL_FEATURE_STORE_SHA256 = (
    "cf91fc2f68f58ba33a8ec77f070454d6a987fdfc2a23bbc38b57d42eec71a6f4"
)

_KEEP_RAW_AUDIT_P_DEC = 0.05
_KEEP_RAW_AUDIT_LOO_P = 0.10
_CHRONOS_STRONG_P = 0.005

_BENIGN_OR_VUS_TOKENS = (
    "vus",
    "uncertain_significance",
    "variant_of_uncertain_significance",
    "benign",
    "likely_benign",
)
_CIVIC_LEVEL_WEIGHTS = {"A": 0.90, "B": 0.75, "C": 0.55, "D": 0.35}


def _norm_token(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(raw or "").strip().lower())


def _hgvs_protein_position(hgvs_p: str) -> Optional[int]:
    # HGVS protein: p.Ala143Cys (triplet) or p.F143C (single-letter)
    m = re.search(r"p\.(?:[A-Z][a-z]{2}|[A-Z])?(\d+)", hgvs_p or "")
    return int(m.group(1)) if m else None


def _is_truncating_hgvs(hgvs_p: str, hgvs_c: str) -> bool:
    p = str(hgvs_p or "").strip()
    c = str(hgvs_c or "").strip().lower()
    if "*" in p or "ter" in p.lower() or "fs" in p.lower():
        return True
    if ("del" in c or "ins" in c or "dup" in c) and not p:
        return True
    if re.search(r"[+-][12][acgt>]", c):
        return True
    return False


class EmpiricalGeneDrugMatrixStore:
    """In-memory SHA-verified store for Tier A (S2-ML) + Tier B (4-confounder empirical matrix)."""

    def __init__(self, matrix_path: Optional[Path] = None) -> None:
        models_dir = Path(__file__).resolve().parents[2] / "resources" / "models"
        self.matrix_path = Path(matrix_path) if matrix_path else (models_dir / "empirical_gene_drug_matrix_v1.json")
        raw_bytes = self.matrix_path.read_bytes()
        self.raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        if self.raw_sha256 != _EXPECTED_EMPIRICAL_MATRIX_RAW_SHA256:
            raise RuntimeError(
                f"Empirical matrix SHA mismatch on {self.matrix_path.name}: "
                f"expected {_EXPECTED_EMPIRICAL_MATRIX_RAW_SHA256}, got {self.raw_sha256}"
            )
        payload = json.loads(raw_bytes.decode("utf-8"))
        self.canonical_sha256 = str(payload.get("canonical_payload_sha256") or "")
        self.canonical_payload_sha256 = self.canonical_sha256
        if self.canonical_sha256 != _EXPECTED_EMPIRICAL_MATRIX_CANONICAL_SHA256:
            raise RuntimeError(
                f"Empirical matrix canonical payload SHA mismatch: "
                f"expected {_EXPECTED_EMPIRICAL_MATRIX_CANONICAL_SHA256}, got {self.canonical_sha256}"
            )

        self.schema_version: str = str(payload.get("schema_version") or "1.0")
        self.gene_profiles: Dict[str, Dict[str, Any]] = payload.get("gene_empirical_profiles") or {}
        self.tested_alteration_counts: Dict[str, Dict[str, int]] = payload.get("tested_alteration_counts") or {}
        self.screened_gdsc_drugs: frozenset[str] = frozenset(payload.get("screened_gdsc_drugs") or [])
        self.drug_registry: Dict[str, Dict[str, Any]] = payload.get("drug_registry") or {}
        self.drug_synonyms: Dict[str, str] = payload.get("drug_synonyms") or {}
        self.civic_predictive: Dict[str, Dict[str, Dict[str, Any]]] = payload.get("civic_predictive") or {}
        self.associations: Dict[str, Dict[str, Dict[str, Any]]] = payload.get("associations") or {}

        # Discover biomarker alteration keys dynamically from tested_alteration_counts
        self.biomarker_keys: List[str] = [
            k.split(":")[0]
            for k in self.tested_alteration_counts
            if k.endswith(":BIOMARKER")
        ]

        # Lazy / singleton reference to verified unified ML engine (Tier A + UniProt/Pfam structural domains)
        from api.ml.crispro_unified_ml import get_crispro_unified_ml

        self.ml_engine = get_crispro_unified_ml()
        if self.ml_engine.verified_shas.get("sl_s2_feature_store") != _EXPECTED_SL_FEATURE_STORE_SHA256:
            raise RuntimeError(
                f"sl_5layer_feature_store_v1.json SHA mismatch: "
                f"expected {_EXPECTED_SL_FEATURE_STORE_SHA256}, "
                f"got {self.ml_engine.verified_shas.get('sl_s2_feature_store')}"
            )
        self.structural_domain_catalog: Dict[str, Dict[str, Any]] = (
            self.ml_engine.sl_feature_store.get("structural_domain_catalog") or {}
        )

    def evaluate_domain_disruption(
        self,
        gene: str,
        hgvs_p: str,
        hgvs_c: str,
        *,
        is_known_pathogenic: bool = False,
    ) -> Dict[str, Any]:
        """
        Generic UniProt/Pfam domain disruption evaluator backed strictly by
        `sl_5layer_feature_store_v1.json["structural_domain_catalog"]` across all SL anchor genes.
        """
        g_sym = str(gene or "").strip().upper()
        spec = self.structural_domain_catalog.get(g_sym)
        pos = _hgvs_protein_position(hgvs_p)
        is_trunc = _is_truncating_hgvs(hgvs_p, hgvs_c)
        if not spec:
            return {
                "cataloged": False,
                "aa_position": pos,
                "in_functional_domain": None,
                "matched_domains": [],
                "missense_excluded_outside_domain": False,
            }
        matched_all: List[str] = []
        matched_essential: List[str] = []
        if pos is not None:
            for dom in spec.get("domains") or []:
                lo = int(dom.get("start_aa", 0))
                hi = int(dom.get("end_aa", 0))
                if lo <= pos <= hi:
                    dname = str(dom.get("name") or "")
                    matched_all.append(dname)
                    if bool(dom.get("essential_for_sl_function", True)):
                        matched_essential.append(dname)
        in_essential = bool(matched_essential)
        strict_gate = bool(spec.get("strict_catalytic_missense_gate", False))
        missense_excluded = bool(
            (not is_trunc)
            and (pos is not None)
            and (not in_essential)
            and (strict_gate or not is_known_pathogenic)
        )
        return {
            "cataloged": True,
            "uniprot_id": spec.get("uniprot_id"),
            "aa_position": pos,
            "in_functional_domain": True if is_trunc else (in_essential if pos is not None else None),
            "matched_domains": matched_all,
            "matched_essential_domains": matched_essential,
            "missense_excluded_outside_domain": missense_excluded,
        }

    def resolve_canonical_drugs(self, drug_candidates: Sequence[str]) -> List[str]:
        out: List[str] = []
        seen: set[str] = set()
        for raw in drug_candidates:
            if not raw:
                continue
            tok = _norm_token(raw)
            canon = self.drug_synonyms.get(tok, tok)
            if canon and canon not in seen:
                seen.add(canon)
                out.append(canon)
            base = _norm_token(str(raw).split("(")[0].split("/")[0].split("+")[0])
            canon_base = self.drug_synonyms.get(base, base)
            if canon_base and canon_base not in seen:
                seen.add(canon_base)
                out.append(canon_base)
        return out

    def resolve_pair(
        self,
        gene: str,
        drug_name: str,
        *,
        is_disrupted: bool = True,
        consequence: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Convenience single-(gene, drug) empirical lookup backed strictly by trained artifacts."""
        g_sym = str(gene or "").strip().upper()
        if not g_sym or not is_disrupted:
            return {
                "support_score": 0.0,
                "contradiction_score": 0.0,
                "net_signal": 0.0,
                "tier_used": "UNSCREENED",
                "matched_pairs": [],
            }
        cons = consequence or (
            "activating_missense"
            if self.gene_profiles.get(g_sym, {}).get("dominant_mode") == "ACT"
            else "loss_of_function"
        )
        return self.resolve(
            variants=[{"gene": g_sym, "consequence": cons}],
            seq_scores=[],
            drug={"name": str(drug_name or "")},
            use_sequence_signal=False,
        )

    def classify_patient_alterations(
        self,
        variants: Sequence[Dict[str, Any]],
        seq_scores: Sequence[Any],
        tumor_context: Optional[Dict[str, Any]] = None,
        use_sequence_signal: bool = True,
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """
        Infer empirical alteration keys and functional dosage weights purely from
        sequence disruption, variant consequence ontology, zygosity, CNA state,
        and DepMap empirical gene mode profiles (zero hardcoded gene lists).

        Returns:
            (alteration_records, has_any_disrupted_driver)
        """
        # Map gene -> max calibrated_seq_percentile across seq_scores
        gene_max_pct: Dict[str, float] = {}
        for sc in seq_scores or []:
            v_sc = getattr(sc, "variant", None) if not isinstance(sc, dict) else sc.get("variant")
            g_sc = str((v_sc or {}).get("gene") or "").strip().upper()
            pct = (
                getattr(sc, "calibrated_seq_percentile", None)
                if not isinstance(sc, dict)
                else sc.get("calibrated_seq_percentile")
            )
            if g_sc and pct is not None:
                gene_max_pct[g_sc] = max(gene_max_pct.get(g_sc, 0.0), float(pct or 0.0))

        records: List[Dict[str, Any]] = []
        has_disrupted = False

        for v in variants or []:
            if not isinstance(v, dict):
                continue
            gene = str(v.get("gene") or "").strip().upper()
            if not gene:
                continue
            hgvs_p = str(v.get("hgvs_p") or v.get("protein_change") or "").strip()
            hgvs_c = str(v.get("hgvs_c") or "").strip()
            consequence = str(v.get("consequence") or v.get("variant_type") or "").strip().lower()
            classification = str(v.get("classification") or v.get("clinical_significance") or "").strip().lower()
            zygosity = str(v.get("zygosity") or "").strip().lower()
            cna_type = str(v.get("cna_type") or v.get("copy_number_alteration") or "").strip().upper()
            copy_number = v.get("copy_number")

            seq_pct = gene_max_pct.get(gene)
            if seq_pct is None:
                raw_pct = v.get("calibrated_seq_percentile")
                seq_pct = float(raw_pct) if raw_pct is not None else None

            is_amp = cna_type == "AMP" or any(t in consequence for t in _AMP_TOKENS) or (
                copy_number is not None and float(copy_number) >= 4.0
            )
            is_del = cna_type in ("DEL", "HOMDEL") or any(t in consequence for t in _DEL_TOKENS) or (
                copy_number is not None and float(copy_number) <= 0.75
            )
            is_trunc = _is_truncating_hgvs(hgvs_p, hgvs_c) or any(
                t in consequence for t in _LOF_CONSEQUENCE_TOKENS
            )
            is_known_path = any(
                t == classification or (t in classification and "benign" not in classification and "uncertain" not in classification)
                for t in _PATHOGENIC_CLASS_TOKENS
            )
            is_explicit_benign_or_vus = any(t == classification or t in classification for t in _BENIGN_OR_VUS_TOKENS)

            # Determine functional disruption without gene-name heuristics
            if is_amp or is_del or is_trunc or is_known_path:
                is_disrupted = True
            elif use_sequence_signal and seq_pct is not None:
                is_disrupted = float(seq_pct) >= 0.50
            elif not use_sequence_signal and not is_explicit_benign_or_vus:
                # P-only / E-only ablation where sequence channel is intentionally masked
                is_disrupted = bool(hgvs_p or hgvs_c or consequence)
            else:
                is_disrupted = False

            dom_eval = self.evaluate_domain_disruption(
                gene,
                hgvs_p,
                hgvs_c,
                is_known_pathogenic=is_known_path,
            )
            structural_missense_excluded = bool(dom_eval["missense_excluded_outside_domain"])
            if structural_missense_excluded:
                is_disrupted = False

            prof = self.gene_profiles.get(gene) or {}
            dom_mode = str(prof.get("dominant_mode") or "ANY").upper()

            if is_amp:
                primary_mode = "AMP"
                alt_keys = [f"{gene}:AMP", f"{gene}:ACT", f"{gene}:ANY"]
                dosage_weight = 1.0
            elif is_del:
                primary_mode = "DEL"
                alt_keys = [f"{gene}:DEL", f"{gene}:LOF", f"{gene}:ANY"]
                dosage_weight = 1.0
            elif is_trunc:
                primary_mode = "LOF"
                alt_keys = [f"{gene}:LOF", f"{gene}:ANY"]
                dosage_weight = 1.0
            elif structural_missense_excluded:
                primary_mode = "ANY"
                alt_keys = [f"{gene}:ANY"]
                dosage_weight = 0.0
            elif is_disrupted:
                if dom_mode in ("ACT", "LOF"):
                    primary_mode = dom_mode
                    alt_keys = [f"{gene}:{dom_mode}", f"{gene}:ANY"]
                else:
                    primary_mode = "LOF"
                    alt_keys = [f"{gene}:LOF", f"{gene}:ACT", f"{gene}:ANY"]
                eff_pct = float(seq_pct) if (use_sequence_signal and seq_pct is not None) else 0.85
                if zygosity == "homozygous" or is_known_path or eff_pct >= 0.92:
                    dosage_weight = float(np.clip(0.88 + 0.12 * eff_pct, 0.88, 1.0))
                else:
                    dosage_weight = float(np.clip(0.55 + 0.35 * eff_pct, 0.65, 0.90))
            else:
                primary_mode = "ANY"
                alt_keys = [f"{gene}:ANY"]
                dosage_weight = float(np.clip(seq_pct or 0.08, 0.02, 0.30))

            if is_disrupted:
                has_disrupted = True

            records.append(
                {
                    "gene": gene,
                    "primary_mode": primary_mode,
                    "alt_keys": alt_keys,
                    "is_disrupted": is_disrupted,
                    "dosage_weight": dosage_weight,
                    "seq_pct": seq_pct,
                    "domain_evaluation": dom_eval,
                }
            )

        # Dynamic phenotype biomarker check (e.g., microsatellite instability high)
        tc = tumor_context if isinstance(tumor_context, dict) else {}
        msi_raw = str(tc.get("msi_status") or "").strip().upper()
        if msi_raw and "MSI" in msi_raw and ("H" in msi_raw.split("-")[-1] or "HIGH" in msi_raw):
            for bkey in self.biomarker_keys:
                has_disrupted = True
                records.append(
                    {
                        "gene": bkey,
                        "primary_mode": "BIOMARKER",
                        "alt_keys": [f"{bkey}:BIOMARKER"],
                        "is_disrupted": True,
                        "dosage_weight": 1.0,
                        "seq_pct": 1.0,
                    }
                )

        return records, has_disrupted

    def resolve(
        self,
        *,
        variants: Sequence[Dict[str, Any]],
        seq_scores: Sequence[Any],
        drug: Dict[str, Any],
        tumor_context: Optional[Dict[str, Any]] = None,
        use_sequence_signal: bool = True,
    ) -> Dict[str, Any]:
        """
        Compute bilateral empirical support and contradiction across Tier A, Tier B, and Tier C.
        """
        drug_name = str(drug.get("name") or "")
        rep_drugs = [str(x) for x in (drug.get("representative_drugs") or []) if x]
        primary_canon = self.resolve_canonical_drugs([drug_name])
        if primary_canon:
            canon_drugs = primary_canon
            drug_candidates = [drug_name]
        else:
            drug_candidates = [drug_name] + rep_drugs
            canon_drugs = self.resolve_canonical_drugs(drug_candidates)

        alt_records, has_disrupted_driver = self.classify_patient_alterations(
            variants=variants,
            seq_scores=seq_scores,
            tumor_context=tumor_context,
            use_sequence_signal=use_sequence_signal,
        )

        if not alt_records:
            return {
                "tier_used": "TIER_C_PATHWAY_FALLBACK",
                "support_score": 0.0,
                "contradiction_score": 0.0,
                "net_signal": 0.0,
                "confidence_cap": 0.55,
                "has_disrupted_driver": False,
                "badges": ["TierC-PathwayPrior"],
                "rationale_notes": [],
                "pairs_evaluated": [],
            }

        if not has_disrupted_driver:
            # All variants are low-disruption VUS / benign; evaluate tested-null status only
            tested_null_any = False
            for rec in alt_records:
                for ak in rec["alt_keys"]:
                    if ak in self.tested_alteration_counts:
                        for cd in canon_drugs:
                            if cd in self.screened_gdsc_drugs:
                                tested_null_any = True
            return {
                "tier_used": "NO_DISRUPTED_DRIVER",
                "support_score": 0.0,
                "contradiction_score": 0.0,
                "net_signal": 0.0,
                "confidence_cap": 0.28,
                "has_disrupted_driver": False,
                "tested_empirical_null": tested_null_any,
                "badges": ["Low-Disruption-VUS-Capped"]
                + (["Tested-Empirical-Null"] if tested_null_any else []),
                "rationale_notes": [
                    "No functionally disrupted driver variant (calibrated sequence percentile < 0.50 / VUS); "
                    "empirical SL/oncogene boosts withheld and confidence capped at 0.28."
                ],
                "pairs_evaluated": [],
            }

        support_terms: List[float] = []
        contradiction_terms: List[float] = []
        tier_a_hit = False
        tier_b_hit = False
        tested_null_count = 0
        screened_pair_count = 0
        notes: List[str] = []
        pairs_evaluated: List[Dict[str, Any]] = []

        for rec in alt_records:
            if not rec["is_disrupted"]:
                continue
            gene = rec["gene"]
            mode = rec["primary_mode"]
            w_dosage = float(rec["dosage_weight"])

            # ── Tier A: Portable S2-ML Ensemble (LOAO Held-Out) ──
            best_s2: Optional[Dict[str, Any]] = None
            for dc in drug_candidates:
                pred = self.ml_engine.predict_sl_s2(
                    gene,
                    dc,
                    alteration_mode=mode,
                    eval_mode="loao_heldout",
                )
                if pred is not None:
                    if best_s2 is None or float(pred["score_ensemble"]) > float(best_s2["score_ensemble"]):
                        best_s2 = pred

            if best_s2 is not None:
                p_ens = float(best_s2["score_ensemble"])
                is_hn = int(best_s2.get("is_hard_negative") or 0)
                screened_pair_count += 1
                pairs_evaluated.append(
                    {
                        "tier": "TIER_A_SL_ML",
                        "alteration": f"{gene}:{mode}",
                        "partner_id": best_s2.get("partner_id"),
                        "score_ensemble": round(p_ens, 4),
                        "is_hard_negative": is_hn,
                        "dosage_weight": round(w_dosage, 3),
                    }
                )
                if p_ens >= 0.55:
                    tier_a_hit = True
                    sup_a = float(np.clip(w_dosage * p_ens, 0.0, 1.0))
                    support_terms.append(sup_a)
                    notes.append(
                        f"Tier A S2-ML ({best_s2.get('eval_mode')}): {gene}:{mode} -> "
                        f"{best_s2.get('drug_name')} score={p_ens:.3f} (weight={w_dosage:.2f})"
                    )
                elif is_hn == 1 or p_ens <= 0.05:
                    if is_hn == 1:
                        tier_a_hit = True
                        con_a = float(np.clip(0.85 * (1.0 - p_ens / 0.10), 0.35, 0.85))
                        contradiction_terms.append(con_a)
                        notes.append(
                            f"Tier A S2-ML hard-negative falsification: {gene}:{mode} -> "
                            f"{best_s2.get('drug_name')} score={p_ens:.4f} (contradiction={con_a:.2f})"
                        )
                    else:
                        tested_null_count += 1

            # ── Tier B: 4-Confounder De-Confounded Empirical Matrix + CIViC ──
            matched_assoc: Optional[Tuple[str, str, Dict[str, Any]]] = None
            was_screened_b = False
            for ak in rec["alt_keys"]:
                if ak in self.tested_alteration_counts:
                    for cd in canon_drugs:
                        if cd in self.screened_gdsc_drugs:
                            was_screened_b = True
                assoc_for_ak = self.associations.get(ak)
                if not assoc_for_ak:
                    continue
                for cd in canon_drugs:
                    cell = assoc_for_ak.get(cd)
                    if cell is not None:
                        matched_assoc = (ak, cd, cell)
                        break
                if matched_assoc is not None:
                    break

            if matched_assoc is not None:
                ak, cd, cell = matched_assoc
                screened_pair_count += 1
                d_dec = cell.get("d_deconf")
                p_dec = cell.get("p_deconf")
                loo_p = cell.get("loo_lineage_worst_p")
                d_chr = cell.get("d_chronos_deconf")
                p_chr = cell.get("p_chronos_deconf")

                chr_strong = (
                    d_chr is not None
                    and p_chr is not None
                    and float(p_chr) < _CHRONOS_STRONG_P
                )
                weak_gdsc_screen = (
                    (p_dec is not None and float(p_dec) >= _KEEP_RAW_AUDIT_P_DEC)
                    or (loo_p is not None and float(loo_p) >= _KEEP_RAW_AUDIT_LOO_P)
                )
                if weak_gdsc_screen and not chr_strong:
                    tested_null_count += 1
                    pairs_evaluated.append(
                        {
                            "tier": "TIER_B_TESTED_NULL",
                            "alteration": ak,
                            "drug": cd,
                            "p_deconf": p_dec,
                            "loo_lineage_worst_p": loo_p,
                            "proven_tested_empirical_null": True,
                        }
                    )
                    notes.append(
                        f"Tier B proven tested-null (keep_raw_audit): {ak} -> {cd} "
                        f"(p_deconf>={_KEEP_RAW_AUDIT_P_DEC} or loo_p>={_KEEP_RAW_AUDIT_LOO_P}; "
                        "no CRISPR p_chronos_deconf<0.005)"
                    )
                    continue

                sup_b = 0.0
                con_b = 0.0
                if d_dec is not None and p_dec is not None and float(p_dec) < _KEEP_RAW_AUDIT_P_DEC and float(loo_p or 0.0) < _KEEP_RAW_AUDIT_LOO_P:
                    if float(d_dec) <= -0.25:
                        sup_b = max(sup_b, float(np.clip((-float(d_dec) - 0.10) / 1.15, 0.20, 0.96)))
                    elif float(d_dec) >= 0.25:
                        con_b = max(con_b, float(np.clip((float(d_dec) - 0.10) / 0.85, 0.25, 0.96)))

                if chr_strong:
                    if float(d_chr) <= -0.35:
                        sup_b = max(sup_b, float(np.clip((-float(d_chr) - 0.15) / 1.60, 0.25, 0.96)))
                    elif float(d_chr) >= 0.35:
                        con_b = max(con_b, float(np.clip((float(d_chr) - 0.15) / 0.80, 0.30, 0.96)))

                if sup_b > 0.0 or con_b > 0.0:
                    tier_b_hit = True
                    pairs_evaluated.append(
                        {
                            "tier": "TIER_B_EMPIRICAL_MATRIX",
                            "alteration": ak,
                            "drug": cd,
                            "d_deconf": d_dec,
                            "p_deconf": p_dec,
                            "d_chronos_deconf": d_chr,
                            "p_chronos_deconf": p_chr,
                            "support": round(sup_b * w_dosage, 4),
                            "contradiction": round(con_b, 4),
                        }
                    )
                    if sup_b > 0.0:
                        support_terms.append(sup_b * w_dosage)
                        notes.append(
                            f"Tier B 4-confounder sensitivity: {ak} -> {cd} "
                            f"(d_ic50={d_dec}, d_chronos={d_chr}, support={sup_b * w_dosage:.2f})"
                        )
                    if con_b > 0.0:
                        contradiction_terms.append(con_b)
                        notes.append(
                            f"Tier B 4-confounder empirical resistance: {ak} -> {cd} "
                            f"(d_ic50={d_dec}, d_chronos={d_chr}, contradiction={con_b:.2f})"
                        )
            elif was_screened_b:
                screened_pair_count += 1
                tested_null_count += 1

            # CIViC predictive clinical evidence overlay (disrupted drivers only)
            concordant_primary_sens = (
                best_s2 is not None
                and float(best_s2.get("score_ensemble", 0.0)) >= 0.65
                and int(best_s2.get("is_hard_negative") or 0) == 0
                and matched_assoc is not None
                and sup_b >= 0.40
                and con_b == 0.0
            )
            civ_gene = self.civic_predictive.get(gene) or {}
            for cd in canon_drugs:
                civ_cell = civ_gene.get(cd)
                if not civ_cell:
                    continue
                lvl = str(civ_cell.get("best_level") or "D").upper()
                lvl_w = _CIVIC_LEVEL_WEIGHTS.get(lvl, 0.35)
                direction = str(
                    civ_cell.get("significance") or civ_cell.get("direction") or ""
                ).upper()
                if direction == "SENSITIVITY" and lvl in ("A", "B", "C"):
                    tier_b_hit = True
                    support_terms.append(lvl_w * w_dosage)
                    notes.append(f"CIViC Level {lvl} predictive sensitivity: {gene} -> {cd}")
                elif direction == "RESISTANCE" and lvl in ("A", "B", "C"):
                    if concordant_primary_sens:
                        notes.append(
                            f"CIViC Level {lvl} unstratified secondary-resistance note ({gene} -> {cd}) "
                            "not overriding concordant Tier A S2-ML + Tier B 4-confounder primary sensitivity"
                        )
                    else:
                        tier_b_hit = True
                        contradiction_terms.append(lvl_w)
                        notes.append(f"CIViC Level {lvl} predictive resistance: {gene} -> {cd}")

        # Primary-driver anchored aggregation with bounded cooperative synergy from strong (>=0.65) co-drivers
        if support_terms:
            s_sorted = sorted((float(np.clip(x, 0.0, 0.99)) for x in support_terms), reverse=True)
            primary_sup = s_sorted[0]
            coop_bonus = sum(max(0.0, s - 0.65) * 0.15 for s in s_sorted[1:])
            support_score = float(np.clip(primary_sup + (1.0 - primary_sup) * coop_bonus, 0.0, 0.99))
        else:
            support_score = 0.0

        contradiction_score = (
            float(1.0 - np.prod([1.0 - np.clip(x, 0.0, 0.99) for x in contradiction_terms]))
            if contradiction_terms
            else 0.0
        )
        if contradiction_terms:
            contradiction_score = float(0.80 * max(contradiction_terms) + 0.20 * contradiction_score)

        net_signal = float(support_score - contradiction_score)
        badges: List[str] = []

        if tier_a_hit:
            tier_used = "TIER_A_SL_ML"
            confidence_cap = 0.95
            if support_score >= 0.55 and contradiction_score < 0.25:
                badges.extend(["SL-Detected", "TierA-SL-ML"])
            if contradiction_score >= 0.30:
                badges.append("Empirical-Contradiction")
                badges.append("EMPIRICAL_RESISTANCE_CONTRADICTION")
        elif tier_b_hit:
            tier_used = "TIER_B_EMPIRICAL_MATRIX"
            confidence_cap = 0.92
            if support_score >= 0.45 and contradiction_score < 0.25:
                badges.append("TierB-Empirical-Matrix")
            if contradiction_score >= 0.25:
                badges.append("Empirical-Contradiction")
                badges.append("EMPIRICAL_RESISTANCE_CONTRADICTION")
        elif tested_null_count > 0 and screened_pair_count > 0:
            tier_used = "TIER_B_TESTED_NULL"
            confidence_cap = 0.35
            badges.append("Tested-Empirical-Null")
            notes.append(
                "Screened across DepMap/GDSC cell lines (4-confounder controlled) with no statistically "
                "significant sensitivity or SL support; pathway-only inflation blocked (cap <= 0.35)."
            )
        else:
            tier_used = "TIER_C_PATHWAY_FALLBACK"
            confidence_cap = 0.55
            badges.append("TierC-PathwayPrior")

        return {
            "tier_used": tier_used,
            "support_score": round(support_score, 4),
            "contradiction_score": round(contradiction_score, 4),
            "net_signal": round(net_signal, 4),
            "confidence_cap": confidence_cap,
            "has_disrupted_driver": True,
            "tested_empirical_null": (tier_used == "TIER_B_TESTED_NULL"),
            "badges": badges,
            "rationale_notes": notes,
            "pairs_evaluated": pairs_evaluated,
        }


@lru_cache(maxsize=1)
def get_empirical_gene_drug_matrix() -> EmpiricalGeneDrugMatrixStore:
    return EmpiricalGeneDrugMatrixStore()


def resolve_gene_drug_empirical_signal(
    *,
    variants: Sequence[Dict[str, Any]],
    seq_scores: Sequence[Any],
    drug: Dict[str, Any],
    tumor_context: Optional[Dict[str, Any]] = None,
    use_sequence_signal: bool = True,
) -> Dict[str, Any]:
    return get_empirical_gene_drug_matrix().resolve(
        variants=variants,
        seq_scores=seq_scores,
        drug=drug,
        tumor_context=tumor_context,
        use_sequence_signal=use_sequence_signal,
    )
