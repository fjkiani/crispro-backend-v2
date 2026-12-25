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
import os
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
_EXPECTED_DOSAGE_V1_RAW_SHA256 = (
    "e90ae84ae06202fe4837e593a9190625e258fa296d255d4a2f44aa3fa457739d"
)
_EXPECTED_DOSAGE_V1_CANONICAL_SHA256 = (
    "ab46870dcb50afb29b0102f2c8562f3aa7852ed806aae3ccec96e457b4deb61e"
)
_EXPECTED_KILL_V2_RAW_SHA256 = (
    "945a2c41a6820b5e6eabf2ae3a3c335aafdb6870c10fc718b1ee36748cc26cf3"
)
_EXPECTED_KILL_V2_CANONICAL_SHA256 = (
    "c3ebd9fc182f2e20c5722cf18998e81d51d59833f992f938f1d775e9f90af1d6"
)
_EXPECTED_MATRIX_V2_RAW_SHA256 = (
    "01abed34a0e75662a9af9462a100945838b9f1ec9e330d6c072a558838fa6572"
)
_EXPECTED_MATRIX_V2_CANONICAL_SHA256 = (
    "5eb8028a569f25ee1cc1ee9205b7d05b96a3ba5d1425187a41c55899e611d9c6"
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
    if re.search(r"[+-][12](?:[^0-9]|$)", c):
        return True
    return False


_EXTENDED_SPLICE_OR_UTR_CONSEQUENCE_TOKENS = (
    "splice_region",
    "extended_splice",
    "cryptic_splice",
    "intronic_splice",
    "5_prime_utr",
    "5'utr",
    "5-utr",
    "promoter",
    "upstream_gene",
)


def _is_extended_splice_or_regulatory_hgvs(hgvs_p: str, hgvs_c: str, consequence: str = "") -> bool:
    if _is_truncating_hgvs(hgvs_p, hgvs_c):
        return False
    c = str(hgvs_c or "").strip().lower()
    cons = str(consequence or "").strip().lower()
    if re.search(r"[+-](?:[3-9]|1[0-9]|20)(?:[^0-9]|$)", c):
        return True
    if re.search(r"c\.-\d+", c):
        return True
    if any(tok in cons for tok in _EXTENDED_SPLICE_OR_UTR_CONSEQUENCE_TOKENS):
        return True
    return False


def _load_clinical_gate_zygosity_supplements(models_dir: Path) -> Tuple[frozenset, frozenset, Tuple[str, ...]]:
    """Load haplosufficient gene set + overlapping-myelo drug keys from clinical gate catalog (safe fallback)."""
    catalog_path = models_dir / "therapy_fit_v4_clinical_gate_catalog_v1.json"
    try:
        payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return frozenset(), frozenset(), tuple()
    hap_genes = frozenset(
        str(g).strip().upper()
        for g in (payload.get("haplosufficient_monoallelic_genes") or ())
        if str(g).strip()
    )
    overlap_drugs = frozenset(
        _norm_token(str(d))
        for d in (payload.get("overlapping_myelosuppression_drugs") or ())
        if str(d).strip()
    )
    myelo_axes = tuple(
        str(ax).strip()
        for ax in (payload.get("overlapping_myelosuppression_moa_axes") or ())
        if str(ax).strip()
    )
    return hap_genes, overlap_drugs, myelo_axes


def _variant_origin_is_germline(variant: Dict[str, Any]) -> bool:
    origin_raw = str(
        variant.get("origin")
        or variant.get("source")
        or variant.get("variant_origin")
        or ""
    ).strip().lower()
    if variant.get("germline") is True or variant.get("is_germline") is True:
        return True
    zyg_raw = str(variant.get("zygosity") or "").strip().lower()
    return "germline" in origin_raw or zyg_raw.startswith("germline")


def _opt_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        out = float(val)
        return out if np.isfinite(out) else None
    except (TypeError, ValueError):
        return None


_CANONICAL_PAYLOAD_SHA_RE = re.compile(
    r'"canonical_payload_sha256"\s*:\s*"([a-f0-9]{64})"'
)


def _env_truthy(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


def _defer_v1_tier_b_bundle() -> bool:
    """Skip parsing multi‑MB v1 `associations` on memory‑constrained bundle workers."""
    if _env_truthy("EMPIRICAL_DEFER_V1_TIER_B"):
        return True
    return _env_truthy("RENDER") and _env_truthy("AYESHA_BUNDLE_V4_PRIMARY")


def _parse_canonical_sha_from_v1_bytes(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    match = _CANONICAL_PAYLOAD_SHA_RE.search(text)
    if not match:
        raise RuntimeError("canonical_payload_sha256 not found in empirical_gene_drug_matrix_v1.json")
    return match.group(1)


def _load_verified_sl_feature_store(models_dir: Path) -> Dict[str, Any]:
    store_path = models_dir / "sl_5layer_feature_store_v1.json"
    raw = store_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != _EXPECTED_SL_FEATURE_STORE_SHA256:
        raise RuntimeError(
            f"sl_5layer_feature_store_v1.json SHA mismatch: "
            f"expected {_EXPECTED_SL_FEATURE_STORE_SHA256}, got {sha}"
        )
    return json.loads(raw.decode("utf-8"))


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
        self.defer_v1_tier_b = _defer_v1_tier_b_bundle()
        self._ml_engine: Any = None
        sl_feature_store: Dict[str, Any]

        if self.defer_v1_tier_b:
            self.canonical_sha256 = _parse_canonical_sha_from_v1_bytes(raw_bytes)
            self.schema_version = "1.0"
            self.gene_profiles = {}
            self.tested_alteration_counts = {}
            self.screened_gdsc_drugs = frozenset()
            self.drug_registry = {}
            self.drug_synonyms = {}
            self.civic_predictive = {}
            self.associations = {}
            sl_feature_store = _load_verified_sl_feature_store(models_dir)
            logger.info("Empirical matrix: deferred v1 associations parse (Render bundle mode)")
        else:
            payload = json.loads(raw_bytes.decode("utf-8"))
            self.canonical_sha256 = str(payload.get("canonical_payload_sha256") or "")
            self.schema_version = str(payload.get("schema_version") or "1.0")
            self.gene_profiles = payload.get("gene_empirical_profiles") or {}
            self.tested_alteration_counts = payload.get("tested_alteration_counts") or {}
            self.screened_gdsc_drugs = frozenset(payload.get("screened_gdsc_drugs") or [])
            self.drug_registry = payload.get("drug_registry") or {}
            self.drug_synonyms = payload.get("drug_synonyms") or {}
            self.civic_predictive = payload.get("civic_predictive") or {}
            self.associations = payload.get("associations") or {}
            from api.ml.crispro_unified_ml import get_crispro_unified_ml

            self._ml_engine = get_crispro_unified_ml()
            if self._ml_engine.verified_shas.get("sl_s2_feature_store") != _EXPECTED_SL_FEATURE_STORE_SHA256:
                raise RuntimeError(
                    f"sl_5layer_feature_store_v1.json SHA mismatch: "
                    f"expected {_EXPECTED_SL_FEATURE_STORE_SHA256}, "
                    f"got {self._ml_engine.verified_shas.get('sl_s2_feature_store')}"
                )
            sl_feature_store = self._ml_engine.sl_feature_store or {}

        self.canonical_payload_sha256 = self.canonical_sha256
        if self.canonical_sha256 != _EXPECTED_EMPIRICAL_MATRIX_CANONICAL_SHA256:
            raise RuntimeError(
                f"Empirical matrix canonical payload SHA mismatch: "
                f"expected {_EXPECTED_EMPIRICAL_MATRIX_CANONICAL_SHA256}, got {self.canonical_sha256}"
            )

        self.biomarker_keys: List[str] = [
            k.split(":")[0]
            for k in self.tested_alteration_counts
            if str(k).endswith(":BIOMARKER")
        ]
        self.structural_domain_catalog: Dict[str, Dict[str, Any]] = dict(
            sl_feature_store.get("structural_domain_catalog") or {}
        )

        # Load side-by-side Stage-1 Variant Dosage + Zygosity v1 & Stage-2 Multi-Gene Kill v2
        dosage_path = models_dir / "evo2_sae_variant_dosage_v1.json"
        dosage_bytes = dosage_path.read_bytes()
        self.dosage_v1_raw_sha256 = hashlib.sha256(dosage_bytes).hexdigest()
        if self.dosage_v1_raw_sha256 != _EXPECTED_DOSAGE_V1_RAW_SHA256:
            raise RuntimeError(
                f"evo2_sae_variant_dosage_v1.json SHA mismatch: "
                f"expected {_EXPECTED_DOSAGE_V1_RAW_SHA256}, got {self.dosage_v1_raw_sha256}"
            )
        dosage_payload = json.loads(dosage_bytes.decode("utf-8"))
        self.dosage_v1_canonical_sha256 = str(dosage_payload.get("canonical_payload_sha256") or "")
        if self.dosage_v1_canonical_sha256 != _EXPECTED_DOSAGE_V1_CANONICAL_SHA256:
            raise RuntimeError(
                f"evo2_sae_variant_dosage_v1.json canonical SHA mismatch: "
                f"expected {_EXPECTED_DOSAGE_V1_CANONICAL_SHA256}, got {self.dosage_v1_canonical_sha256}"
            )
        for g_cat, dom_spec in (dosage_payload.get("structural_domain_catalog") or {}).items():
            if g_cat not in self.structural_domain_catalog:
                self.structural_domain_catalog[g_cat] = dom_spec
        self.evo2_sae_receipt_variants: Dict[str, Dict[str, Any]] = (
            dosage_payload.get("evo2_sae_receipt_variants") or {}
        )
        self.biophysical_fallback_table: Dict[str, Dict[str, Any]] = (
            dosage_payload.get("biophysical_fallback_table") or {}
        )
        self.biophysical_fallback_policy: Dict[str, Any] = (
            dosage_payload.get("biophysical_fallback_policy") or {}
        )
        self.truncation_boundaries: Dict[str, Dict[str, Any]] = (
            dosage_payload.get("truncation_boundaries") or {}
        )
        self.conserved_structural_motif_residues: Dict[str, Dict[str, Any]] = (
            dosage_payload.get("conserved_structural_motif_residues") or {}
        )
        self.clinical_zygosity_law: Dict[str, Any] = (
            (dosage_payload.get("two_domain_zygosity_law") or {}).get("clinical_runtime") or {}
        )

        kill_v2_path = models_dir / "crispro_multigene_kill_v2.json"
        kill_v2_bytes = kill_v2_path.read_bytes()
        self.kill_v2_raw_sha256 = hashlib.sha256(kill_v2_bytes).hexdigest()
        if self.kill_v2_raw_sha256 != _EXPECTED_KILL_V2_RAW_SHA256:
            raise RuntimeError(
                f"crispro_multigene_kill_v2.json SHA mismatch: "
                f"expected {_EXPECTED_KILL_V2_RAW_SHA256}, got {self.kill_v2_raw_sha256}"
            )
        kill_v2_payload = json.loads(kill_v2_bytes.decode("utf-8"))
        self.kill_v2_canonical_sha256 = str(kill_v2_payload.get("canonical_payload_sha256") or "")
        self.multigene_v2_canonical_sha256 = self.kill_v2_canonical_sha256
        if self.kill_v2_canonical_sha256 != _EXPECTED_KILL_V2_CANONICAL_SHA256:
            raise RuntimeError(
                f"crispro_multigene_kill_v2.json canonical SHA mismatch: "
                f"expected {_EXPECTED_KILL_V2_CANONICAL_SHA256}, got {self.kill_v2_canonical_sha256}"
            )
        self.v2_bilateral_hazards: Dict[str, Dict[str, Dict[str, Any]]] = (
            kill_v2_payload.get("bilateral_hazards") or {}
        )
        self.noisy_or_law: Dict[str, Any] = kill_v2_payload.get("noisy_or_combination_law") or {}
        self.driver_gene_loci_grch38: Dict[str, Dict[str, Any]] = (
            kill_v2_payload.get("driver_gene_loci_grch38") or {}
        )
        self.v2_held_out_cv: Dict[str, Any] = (
            kill_v2_payload.get("held_out_5fold_cell_line_cv") or {}
        )

        matrix_v2_path = models_dir / "empirical_gene_drug_matrix_v2.json"
        matrix_v2_bytes = matrix_v2_path.read_bytes()
        self.matrix_v2_raw_sha256 = hashlib.sha256(matrix_v2_bytes).hexdigest()
        if self.matrix_v2_raw_sha256 != _EXPECTED_MATRIX_V2_RAW_SHA256:
            raise RuntimeError(
                f"empirical_gene_drug_matrix_v2.json SHA mismatch: "
                f"expected {_EXPECTED_MATRIX_V2_RAW_SHA256}, got {self.matrix_v2_raw_sha256}"
            )
        matrix_v2_payload = json.loads(matrix_v2_bytes.decode("utf-8"))
        self.matrix_v2_canonical_sha256 = str(matrix_v2_payload.get("canonical_payload_sha256") or "")
        if self.matrix_v2_canonical_sha256 != _EXPECTED_MATRIX_V2_CANONICAL_SHA256:
            raise RuntimeError(
                f"empirical_gene_drug_matrix_v2.json canonical SHA mismatch: "
                f"expected {_EXPECTED_MATRIX_V2_CANONICAL_SHA256}, got {self.matrix_v2_canonical_sha256}"
            )
        self.v2_drug_synonyms: Dict[str, str] = matrix_v2_payload.get("drug_synonyms") or {}
        self.v2_drug_registry: Dict[str, Dict[str, Any]] = matrix_v2_payload.get("drug_registry") or {}
        self.v2_associations: Dict[str, Dict[str, Dict[str, Any]]] = (
            matrix_v2_payload.get("associations") or {}
        )
        if self.defer_v1_tier_b:
            self._overlay_v2_tier_b_metadata(matrix_v2_payload)
        contra_path = models_dir / "molecular_contraindication_matrix_v1.json"
        contra_payload = json.loads(contra_path.read_text(encoding="utf-8"))
        self.reversion_binding_spec: Dict[str, Any] = (
            (contra_payload.get("structural_classifier_bindings") or {}).get("EVO2_READING_FRAME_REVERSION") or {}
        )
        (
            self.haplosufficient_monoallelic_genes,
            self.overlapping_myelosuppression_drugs,
            self.overlapping_myelosuppression_moa_axes,
        ) = _load_clinical_gate_zygosity_supplements(models_dir)

    @property
    def ml_engine(self) -> Any:
        if self._ml_engine is None:
            from api.ml.crispro_unified_ml import get_crispro_unified_ml

            self._ml_engine = get_crispro_unified_ml()
            if self._ml_engine.verified_shas.get("sl_s2_feature_store") != _EXPECTED_SL_FEATURE_STORE_SHA256:
                raise RuntimeError(
                    f"sl_5layer_feature_store_v1.json SHA mismatch: "
                    f"expected {_EXPECTED_SL_FEATURE_STORE_SHA256}, "
                    f"got {self._ml_engine.verified_shas.get('sl_s2_feature_store')}"
                )
        return self._ml_engine

    def _overlay_v2_tier_b_metadata(self, matrix_v2_payload: Dict[str, Any]) -> None:
        self.gene_profiles = matrix_v2_payload.get("gene_empirical_profiles") or {}
        self.civic_predictive = matrix_v2_payload.get("civic_predictive") or {}
        self.drug_registry = dict(self.v2_drug_registry)
        self.drug_synonyms = dict(self.v2_drug_synonyms)
        self.screened_gdsc_drugs = frozenset(self.v2_drug_registry.keys())
        self.tested_alteration_counts = {ak: 1 for ak in self.v2_associations}
        self.biomarker_keys = [
            k.split(":")[0]
            for k in self.tested_alteration_counts
            if str(k).endswith(":BIOMARKER")
        ]

    def _tier_b_associations(self) -> Dict[str, Dict[str, Dict[str, Any]]]:
        if self.associations:
            return self.associations
        return self.v2_associations

    def _detect_reverted_genes(self, variants: Sequence[Dict[str, Any]]) -> frozenset[str]:
        """Identify HRR genes whose primary LOF is functionally cancelled by cis ORF restoration."""
        rev_genes = frozenset(
            str(x).strip().upper() for x in (self.reversion_binding_spec.get("genes") or ()) if x
        )
        if not rev_genes:
            return frozenset()
        max_rev_nats = float(self.reversion_binding_spec.get("max_abs_delta_ll_rev_to_wt_nats", 2.5))
        reverted: set[str] = set()
        per_gene_indel_shifts: Dict[str, List[int]] = {}
        per_gene_haplotype_nats: Dict[str, List[float]] = {}

        for v in variants or []:
            if not isinstance(v, dict):
                continue
            g = str(v.get("gene") or "").strip().upper()
            if not g or g not in rev_genes:
                continue
            conseq = str(v.get("consequence") or v.get("variant_type") or "").lower()
            if (
                bool(v.get("reversion"))
                or bool(v.get("is_reversion"))
                or bool(v.get("restores_reading_frame"))
                or "reversion" in conseq
                or "frame_restoring" in conseq
                or "in_frame_restoration" in conseq
            ):
                reverted.add(g)
                continue
            rev_ll = (
                v.get("delta_ll_rev_to_wt_nats")
                if v.get("delta_ll_rev_to_wt_nats") is not None
                else (
                    v.get("delta_ll_rev_to_wt")
                    if v.get("delta_ll_rev_to_wt") is not None
                    else v.get("evo2_delta_ll_rev_to_wt")
                )
            )
            if rev_ll is not None:
                val_ll = _opt_float(rev_ll)
                if val_ll is not None and abs(val_ll) <= max_rev_nats:
                    reverted.add(g)
                    continue
            ref_nt = str(v.get("ref") or "").strip().upper()
            alt_nt = str(v.get("alt") or "").strip().upper()
            if ref_nt and alt_nt and len(ref_nt) != len(alt_nt):
                per_gene_indel_shifts.setdefault(g, []).append(len(alt_nt) - len(ref_nt))
                hap_val = _opt_float(v.get("haplotype_delta_ll_nats"))
                if hap_val is not None:
                    per_gene_haplotype_nats.setdefault(g, []).append(abs(hap_val))

        for g, shifts in per_gene_indel_shifts.items():
            if len(shifts) >= 2 and (sum(shifts) % 3) == 0:
                hap_vals = per_gene_haplotype_nats.get(g) or []
                if not hap_vals or min(hap_vals) <= max_rev_nats:
                    reverted.add(g)

        return frozenset(reverted)

    def evaluate_domain_disruption(
        self,
        gene: str,
        hgvs_p: str,
        hgvs_c: str,
        *,
        consequence: str = "",
        classification: str = "",
        is_known_pathogenic: bool = False,
        is_del: bool = False,
        total_delta_nats: Optional[float] = None,
        sae_layer26_focal_peak: Optional[float] = None,
        calibrated_seq_percentile: Optional[float] = None,
        use_sequence_signal: bool = True,
    ) -> Dict[str, Any]:
        """
        Generic UniProt/Pfam Domain x Evo2/Layer-26 SAE Shock evaluator backed strictly by
        `sl_5layer_feature_store_v1.json["structural_domain_catalog"]` across all SL anchor genes.

        Rules (zero hardcoded gene literals):
          1. Truncating (frameshift / nonsense / canonical splice [+-][12]) or homdel -> dosage_weight = 1.0
             (TRUNCATING_OR_HOMDEL_LOF — never multiply Evo2 noise into obvious truncating hits).
          2. Non-coding / extended splice (c.+3..+20 / 5'-UTR / promoter) + high Evo2 multi-window shock
             (total_delta_nats >= 15.0) -> is_disrupted = True, dosage_weight in [0.75, 0.95]
             (EVO2_CRYPTIC_SPLICE_LOF).
          3. Coding missense inside UniProt essential catalytic domain + high Evo2/SAE shock
             (total_delta_nats >= 12.0 or sae_layer26_focal_peak >= 1.2 or calibrated_seq_percentile >= 0.75)
             -> is_disrupted = True, continuous dosage_weight in [0.80, 1.0] (EVO2_CATALYTIC_MISSENSE_RESCUED).
          4. Coding missense inside catalytic domain + low/flat Evo2/SAE shock
             (total_delta_nats < 4.0 and sae_layer26_focal_peak < 0.50 and calibrated_seq_percentile < 0.25)
             -> is_disrupted = False, dosage_weight = 0.0 (BENIGN_IN_DOMAIN_EXCLUDED).
          5. Coding missense outside essential domain -> missense_excluded_outside_domain = True,
             dosage_weight = 0.0 (OUTSIDE_CATALYTIC_DOMAIN_EXCLUDED).
        """
        g_sym = str(gene or "").strip().upper()
        spec = self.structural_domain_catalog.get(g_sym)
        pos = _hgvs_protein_position(hgvs_p)
        cons_lo = str(consequence or "").strip().lower()
        cls_lo = str(classification or "").strip().lower()
        is_trunc = _is_truncating_hgvs(hgvs_p, hgvs_c) or any(
            t in cons_lo for t in _LOF_CONSEQUENCE_TOKENS
        )
        is_ext_splice = _is_extended_splice_or_regulatory_hgvs(hgvs_p, hgvs_c, cons_lo)

        t_nats = _opt_float(total_delta_nats)
        sae_pk = _opt_float(sae_layer26_focal_peak)
        seq_pct = _opt_float(calibrated_seq_percentile)
        is_clinvar_benign = any(tok in cls_lo for tok in ("benign", "likely_benign"))

        matched_all: List[str] = []
        matched_essential: List[str] = []
        if spec and pos is not None:
            for dom in spec.get("domains") or []:
                lo = int(dom.get("start_aa", 0))
                hi = int(dom.get("end_aa", 0))
                if lo <= pos <= hi:
                    dname = str(dom.get("name") or "")
                    matched_all.append(dname)
                    if bool(dom.get("essential_for_sl_function", True)):
                        matched_essential.append(dname)
        in_essential = bool(matched_essential)
        strict_gate = bool(spec.get("strict_catalytic_missense_gate", False)) if spec else False

        missense_excluded = bool(
            spec is not None
            and (not is_trunc)
            and (not is_del)
            and (pos is not None)
            and (not in_essential)
            and (strict_gate or not is_known_pathogenic)
        )

        verdict = "UNCATALOGED_OR_UNSCORED"
        gate_is_disrupted: Optional[bool] = None
        gate_dosage_weight: Optional[float] = None

        p_norm = str(hgvs_p or "").strip()
        p_prefixed = p_norm if p_norm.startswith("p.") else (f"p.{p_norm}" if p_norm else "")
        rec_v = (
            self.evo2_sae_receipt_variants.get(f"{g_sym}:{p_prefixed}")
            or self.evo2_sae_receipt_variants.get(f"{g_sym}:{p_norm}")
        )
        fb_v = (
            self.biophysical_fallback_table.get(f"{g_sym}:{p_prefixed}")
            or self.biophysical_fallback_table.get(f"{g_sym}:{p_norm}")
        )
        tb_spec = self.truncation_boundaries.get(g_sym)
        min_stars = int(self.biophysical_fallback_policy.get("min_clinvar_review_stars", 2))
        min_am = float(self.biophysical_fallback_policy.get("min_alphamissense_pathogenic", 0.85))
        fb_sig = str((fb_v or {}).get("clinvar_significance") or "").lower()
        fb_stars = int((fb_v or {}).get("clinvar_review_stars") or 0)
        fb_am = float((fb_v or {}).get("alphamissense_score") or 0.0)
        fb_d = float((fb_v or {}).get("biophysical_dosage_d_v", 0.0))
        fb_is_path = bool(
            fb_v is not None
            and fb_d > 0.0
            and not is_clinvar_benign
            and (
                (fb_stars >= min_stars and "pathogenic" in fb_sig and "benign" not in fb_sig)
                or (in_essential and fb_am >= min_am)
            )
        )
        fb_explicit_benign = bool(
            fb_v is not None and "benign" in fb_sig and fb_stars >= min_stars
        )

        if rec_v is not None and use_sequence_signal:
            d_v = float(rec_v.get("dosage_d_v", 0.0))
            raw_v_str = str(rec_v.get("verdict") or "EVO2_SAE_RECEIPT")
            gate_is_disrupted = bool(d_v > 0.0)
            gate_dosage_weight = float(np.clip(d_v, 0.0, 1.0))
            if is_trunc or is_del:
                verdict = "TRUNCATING_OR_HOMDEL_LOF" if d_v > 0.0 else raw_v_str
                if d_v > 0.0:
                    gate_dosage_weight = 1.0
            elif d_v > 0.0:
                verdict = "EVO2_CRYPTIC_SPLICE_LOF" if is_ext_splice else "EVO2_CATALYTIC_MISSENSE_RESCUED"
            else:
                verdict = "BENIGN_IN_DOMAIN_EXCLUDED" if in_essential else "OUTSIDE_CATALYTIC_DOMAIN_EXCLUDED"
                missense_excluded = True
        elif fb_v is not None and use_sequence_signal and not (is_trunc or is_del) and (fb_is_path or fb_explicit_benign):
            if fb_is_path:
                verdict = "BIOPHYSICAL_CATALYTIC_MISSENSE_RESCUED"
                gate_is_disrupted = True
                gate_dosage_weight = float(np.clip(fb_d, 0.0, 1.0))
            else:
                verdict = str(fb_v.get("verdict") or "BIOPHYSICAL_PASSENGER_BENIGN")
                gate_is_disrupted = False
                gate_dosage_weight = 0.0
                missense_excluded = True
        elif (
            is_trunc
            and (not is_del)
            and tb_spec is not None
            and pos is not None
            and pos > int(tb_spec.get("functional_end_aa", 999999))
        ):
            verdict = str(tb_spec.get("excluded_verdict") or "BENIGN_CTERM_POLYMORPHIC_TRUNCATION_EXCLUDED")
            gate_is_disrupted = False
            gate_dosage_weight = 0.0
        elif is_trunc and (not is_del) and is_clinvar_benign:
            verdict = "BENIGN_POLYMORPHIC_TRUNCATION_EXCLUDED"
            gate_is_disrupted = False
            gate_dosage_weight = 0.0
        elif is_trunc or is_del:
            verdict = "TRUNCATING_OR_HOMDEL_LOF"
            gate_is_disrupted = True
            gate_dosage_weight = 1.0
        elif (
            is_ext_splice
            and use_sequence_signal
            and t_nats is not None
            and t_nats >= 15.0
            and not is_clinvar_benign
        ):
            verdict = "EVO2_CRYPTIC_SPLICE_LOF"
            gate_is_disrupted = True
            shock_ext = min(1.0, max(0.0, (t_nats - 15.0) / 20.0))
            gate_dosage_weight = float(np.clip(0.75 + 0.20 * shock_ext, 0.75, 0.95))
        elif spec is not None and pos is not None:
            if in_essential:
                has_shock = use_sequence_signal and any(
                    x is not None for x in (t_nats, sae_pk, seq_pct)
                )
                high_shock = (
                    use_sequence_signal
                    and (not is_clinvar_benign)
                    and (
                        (t_nats is not None and t_nats >= 12.0)
                        or (sae_pk is not None and sae_pk >= 1.2)
                        or (seq_pct is not None and seq_pct >= 0.75)
                    )
                )
                low_shock = (
                    has_shock
                    and (t_nats is None or t_nats < 4.0)
                    and (sae_pk is None or sae_pk < 0.50)
                    and (seq_pct is None or seq_pct < 0.25)
                )
                if high_shock:
                    verdict = "EVO2_CATALYTIC_MISSENSE_RESCUED"
                    gate_is_disrupted = True
                    n_s = min(1.0, max(0.0, (t_nats - 12.0) / 16.0)) if (t_nats is not None and t_nats >= 12.0) else 0.0
                    s_s = min(1.0, max(0.0, (sae_pk - 1.2) / 1.2)) if (sae_pk is not None and sae_pk >= 1.2) else 0.0
                    p_s = min(1.0, max(0.0, (seq_pct - 0.75) / 0.25)) if (seq_pct is not None and seq_pct >= 0.75) else 0.0
                    gate_dosage_weight = float(np.clip(0.80 + 0.20 * max(n_s, s_s, p_s), 0.80, 1.0))
                elif low_shock or is_clinvar_benign:
                    verdict = "BENIGN_IN_DOMAIN_EXCLUDED"
                    gate_is_disrupted = False
                    gate_dosage_weight = 0.0
                    missense_excluded = True
                else:
                    verdict = "IN_CATALYTIC_DOMAIN_UNSCORED"
            elif missense_excluded:
                verdict = "OUTSIDE_CATALYTIC_DOMAIN_EXCLUDED"
                gate_is_disrupted = False
                gate_dosage_weight = 0.0

        if not spec:
            return {
                "cataloged": False,
                "aa_position": pos,
                "in_functional_domain": True if (is_trunc or is_del) else None,
                "matched_domains": [],
                "matched_essential_domains": [],
                "missense_excluded_outside_domain": False,
                "verdict": verdict,
                "gate_is_disrupted": gate_is_disrupted,
                "gate_dosage_weight": gate_dosage_weight,
            }

        return {
            "cataloged": True,
            "uniprot_id": spec.get("uniprot_id"),
            "aa_position": pos,
            "in_functional_domain": True if (is_trunc or is_del) else (in_essential if pos is not None else None),
            "matched_domains": matched_all,
            "matched_essential_domains": matched_essential,
            "missense_excluded_outside_domain": missense_excluded,
            "verdict": verdict,
            "gate_is_disrupted": gate_is_disrupted,
            "gate_dosage_weight": gate_dosage_weight,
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
        # Index SeqScore telemetry per (gene, hgvs_p/hgvs_c/pos) and per gene
        variant_seq_telemetry: Dict[Tuple[str, str], Dict[str, Optional[float]]] = {}
        gene_best_telemetry: Dict[str, Dict[str, Optional[float]]] = {}
        for sc in seq_scores or []:
            is_d = isinstance(sc, dict)
            v_sc = (sc.get("variant") if is_d else getattr(sc, "variant", None)) or {}
            strat = (sc.get("scoring_strategy") if is_d else getattr(sc, "scoring_strategy", None)) or {}
            g_sc = str(v_sc.get("gene") or (sc.get("gene") if is_d else "") or "").strip().upper()
            if not g_sc:
                continue
            pct = _opt_float(
                sc.get("calibrated_seq_percentile") if is_d else getattr(sc, "calibrated_seq_percentile", None)
            )
            t_nats = _opt_float(
                (sc.get("total_delta_nats") if is_d else None)
                or strat.get("total_delta_nats")
                or v_sc.get("total_delta_nats")
                or v_sc.get("evo2_delta_nats")
            )
            sae_pk = _opt_float(
                (sc.get("sae_layer26_focal_peak") if is_d else None)
                or strat.get("sae_layer26_focal_peak")
                or v_sc.get("sae_layer26_focal_peak")
                or v_sc.get("composite_peak_delta_sum")
            )
            tel = {"pct": pct, "nats": t_nats, "sae": sae_pk}
            for tok_raw in (
                v_sc.get("hgvs_p"),
                v_sc.get("protein_change"),
                v_sc.get("hgvs_c"),
                str(v_sc.get("pos") or ""),
            ):
                tok = str(tok_raw or "").strip().upper()
                if tok:
                    variant_seq_telemetry[(g_sc, tok)] = tel
            prev = gene_best_telemetry.get(g_sc)
            if prev is None or (pct or -1.0) > (prev.get("pct") or -1.0):
                gene_best_telemetry[g_sc] = tel

        records: List[Dict[str, Any]] = []
        has_disrupted = False
        reverted_genes = self._detect_reverted_genes(variants)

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

            matched_tel: Optional[Dict[str, Optional[float]]] = None
            for cand_tok in (hgvs_p, hgvs_c, str(v.get("pos") or "")):
                ct = str(cand_tok or "").strip().upper()
                if ct and (gene, ct) in variant_seq_telemetry:
                    matched_tel = variant_seq_telemetry[(gene, ct)]
                    break
            if matched_tel is None:
                matched_tel = gene_best_telemetry.get(gene) or {}

            seq_pct = _opt_float(v.get("calibrated_seq_percentile"))
            if seq_pct is None:
                seq_pct = matched_tel.get("pct")

            total_nats = _opt_float(
                v.get("total_delta_nats")
                if v.get("total_delta_nats") is not None
                else v.get("evo2_delta_nats")
            )
            if total_nats is None:
                total_nats = matched_tel.get("nats")

            sae_peak = _opt_float(
                v.get("sae_layer26_focal_peak")
                if v.get("sae_layer26_focal_peak") is not None
                else (
                    v.get("composite_peak_delta_sum")
                    if v.get("composite_peak_delta_sum") is not None
                    else v.get("peak_sae")
                )
            )
            if sae_peak is None:
                sae_peak = matched_tel.get("sae")

            has_any_shock_telemetry = any(x is not None for x in (seq_pct, total_nats, sae_peak))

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

            dom_eval = self.evaluate_domain_disruption(
                gene,
                hgvs_p,
                hgvs_c,
                consequence=consequence,
                classification=classification,
                is_known_pathogenic=is_known_path,
                is_del=is_del,
                total_delta_nats=total_nats,
                sae_layer26_focal_peak=sae_peak,
                calibrated_seq_percentile=seq_pct,
                use_sequence_signal=use_sequence_signal,
            )
            structural_missense_excluded = bool(dom_eval["missense_excluded_outside_domain"])

            # Determine functional disruption without gene-name heuristics
            if is_amp:
                is_disrupted = True
            elif dom_eval.get("gate_is_disrupted") is not None:
                is_disrupted = bool(dom_eval["gate_is_disrupted"])
            elif is_del or is_trunc or is_known_path:
                is_disrupted = True
            elif use_sequence_signal and has_any_shock_telemetry:
                is_disrupted = bool(
                    (seq_pct is not None and float(seq_pct) >= 0.50)
                    or (total_nats is not None and float(total_nats) >= 12.0)
                    or (sae_peak is not None and float(sae_peak) >= 1.2)
                )
            elif not is_explicit_benign_or_vus:
                # P-only / E-only ablation or unmeasured structural variant without explicit VUS/benign flag
                is_disrupted = bool(hgvs_p or hgvs_c or consequence)
            else:
                is_disrupted = False

            if structural_missense_excluded and not is_amp:
                is_disrupted = False

            prof = self.gene_profiles.get(gene) or {}
            dom_mode = str(prof.get("dominant_mode") or "ANY").upper()

            if is_amp:
                primary_mode = "AMP"
                alt_keys = [f"{gene}:AMP", f"{gene}:ACT", f"{gene}:ANY"]
                functional_dosage = 1.0
            elif is_del:
                primary_mode = "DEL"
                alt_keys = [f"{gene}:DEL", f"{gene}:LOF", f"{gene}:ANY"]
                functional_dosage = 1.0
            elif not is_disrupted:
                primary_mode = "ANY"
                alt_keys = [f"{gene}:ANY"]
                functional_dosage = 0.0
            elif is_trunc:
                primary_mode = "LOF"
                alt_keys = [f"{gene}:LOF", f"{gene}:ANY"]
                functional_dosage = float(
                    dom_eval["gate_dosage_weight"]
                    if dom_eval.get("gate_dosage_weight") is not None
                    else 1.0
                )
            else:
                if dom_mode in ("ACT", "LOF"):
                    primary_mode = dom_mode
                    alt_keys = [f"{gene}:{dom_mode}", f"{gene}:ANY"]
                else:
                    primary_mode = "LOF"
                    alt_keys = [f"{gene}:LOF", f"{gene}:ACT", f"{gene}:ANY"]
                if dom_eval.get("gate_dosage_weight") is not None:
                    functional_dosage = float(dom_eval["gate_dosage_weight"])
                else:
                    eff_pct = float(seq_pct) if (use_sequence_signal and seq_pct is not None) else 0.85
                    if zygosity == "homozygous" or is_known_path or eff_pct >= 0.92:
                        functional_dosage = float(np.clip(0.88 + 0.12 * eff_pct, 0.88, 1.0))
                    else:
                        functional_dosage = float(np.clip(0.55 + 0.35 * eff_pct, 0.65, 0.90))

            zyg_weight, zyg_status, zyg_verify = self.compute_clinical_zygosity_weight(
                v,
                primary_mode=primary_mode,
                is_amp=is_amp,
                is_del=is_del,
                tumor_context=tumor_context,
            )
            domain_verdict_out = dom_eval.get("verdict")
            if gene in reverted_genes and not is_amp:
                is_disrupted = False
                functional_dosage = 0.0
                domain_verdict_out = "CIS_READING_FRAME_REVERSION_RESTORES_ORF"

            dosage_weight = float(round(functional_dosage * zyg_weight, 6)) if is_disrupted else 0.0
            locus_meta = self.driver_gene_loci_grch38.get(gene) or {}
            genomic_bin_2mb = str(locus_meta.get("genomic_bin_2mb") or f"unbinned:{gene}")

            if is_disrupted and dosage_weight > 0.0:
                has_disrupted = True
            else:
                is_disrupted = False

            records.append(
                {
                    "gene": gene,
                    "hgvs_p": hgvs_p or None,
                    "primary_mode": primary_mode,
                    "alt_keys": alt_keys,
                    "is_disrupted": is_disrupted,
                    "dosage_weight": dosage_weight,
                    "functional_dosage_d_v": round(functional_dosage, 6),
                    "zygosity_weight": round(zyg_weight, 6),
                    "zygosity_status": zyg_status,
                    "zygosity_verification_required": bool(zyg_verify),
                    "genomic_bin_2mb": genomic_bin_2mb,
                    "seq_pct": seq_pct,
                    "total_delta_nats": total_nats,
                    "sae_layer26_focal_peak": sae_peak,
                    "domain_verdict": domain_verdict_out,
                    "verdict": domain_verdict_out,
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
            if not _env_truthy("AYESHA_BUNDLE_SKIP_UNIFIED_ML"):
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
                assoc_for_ak = self._tier_b_associations().get(ak)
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

        zygosity_verification_required = any(
            bool(rec.get("zygosity_verification_required")) for rec in alt_records
        )

        return {
            "tier_used": tier_used,
            "support_score": round(support_score, 4),
            "contradiction_score": round(contradiction_score, 4),
            "net_signal": round(net_signal, 4),
            "confidence_cap": confidence_cap,
            "has_disrupted_driver": True,
            "tested_empirical_null": (tier_used == "TIER_B_TESTED_NULL"),
            "zygosity_verification_required": zygosity_verification_required,
            "classified_alterations": alt_records,
            "badges": badges,
            "rationale_notes": notes,
            "pairs_evaluated": pairs_evaluated,
        }

    def _drug_moa_axis_keys(self, canonical_drug: str) -> frozenset:
        reg = self.v2_drug_registry.get(canonical_drug) or {}
        moa_block = reg.get("moa") if isinstance(reg.get("moa"), dict) else {}
        return frozenset(str(k) for k, w in moa_block.items() if float(w or 0.0) > 0.0)

    def _combo_has_overlapping_myelosuppression(self, canon_drugs: Sequence[str]) -> bool:
        if len(canon_drugs) < 2:
            return False
        normed = {_norm_token(str(d)) for d in canon_drugs if str(d).strip()}
        if self.overlapping_myelosuppression_drugs and len(normed & self.overlapping_myelosuppression_drugs) >= 2:
            return True
        myelo_axes = set(self.overlapping_myelosuppression_moa_axes or ())
        if not myelo_axes:
            return False
        hits = 0
        for cd in canon_drugs:
            if self._drug_moa_axis_keys(cd) & myelo_axes:
                hits += 1
        return hits >= 2

    def _combo_diminishing_gamma(self, canon_drugs: Sequence[str]) -> float:
        if len(canon_drugs) < 2:
            return 1.0
        if self._combo_has_overlapping_myelosuppression(canon_drugs):
            return 0.10
        return 0.35

    def compute_clinical_zygosity_weight(
        self,
        variant: Dict[str, Any],
        *,
        primary_mode: str,
        is_amp: bool = False,
        is_del: bool = False,
        tumor_context: Optional[Dict[str, Any]] = None,
    ) -> Tuple[float, str, bool]:
        """Two-Domain Clinical Zygosity resolver driven by `evo2_sae_variant_dosage_v1.json`."""
        law = self.clinical_zygosity_law
        w_act = float(law.get("oncogene_act_amp_weight", 1.0))
        w_bi = float(law.get("tsg_biallelic_weight", 1.0))
        w_mono = float(law.get("tsg_monoallelic_carrier_weight", 0.25))
        w_unspec = float(law.get("tsg_unspecified_legacy_weight", 1.0))
        tol = float(law.get("loh_vaf_tolerance", 0.08))

        if is_amp or primary_mode in ("ACT", "AMP"):
            return (w_act, "ONCOGENE_DOMINANT_GAIN", False)
        if is_del:
            return (w_bi, "HOMDEL_BIALLELIC_LOSS", False)

        bi_tokens = {str(t).strip().lower() for t in (law.get("explicit_biallelic_tokens") or [])}
        mono_tokens = {str(t).strip().lower() for t in (law.get("explicit_monoallelic_tokens") or [])}

        zyg_raw = str(variant.get("zygosity") or "").strip().lower().replace("-", "_").replace(" ", "_")
        loh_flag = variant.get("loh")
        bi_flag = variant.get("biallelic")
        cn_val = _opt_float(variant.get("copy_number"))
        if cn_val is None:
            cn_val = _opt_float(variant.get("cna"))
        vaf_val = _opt_float(
            variant.get("vaf")
            if variant.get("vaf") is not None
            else variant.get("allele_fraction")
        )
        tc = tumor_context if isinstance(tumor_context, dict) else {}
        purity_val = _opt_float(
            variant.get("tumor_purity")
            if variant.get("tumor_purity") is not None
            else tc.get("tumor_purity")
        )
        if purity_val is not None:
            purity_val = float(np.clip(purity_val, 0.05, 1.0))

        gene_sym = str(variant.get("gene") or "").strip().upper()
        is_germline = _variant_origin_is_germline(variant)

        if loh_flag is True or bi_flag is True or (zyg_raw and zyg_raw in bi_tokens):
            return (w_bi, "BIALLELIC_TWO_HIT_LOF", False)
        if cn_val is not None and cn_val <= 1.2:
            return (w_bi, "CN_LOH_BIALLELIC_LOF", False)

        is_monoallelic = (
            loh_flag is False
            or bi_flag is False
            or (zyg_raw and zyg_raw in mono_tokens)
        )

        if vaf_val is not None and purity_val is not None:
            exp_germ_no_loh = 0.50
            exp_germ_del_loh = 1.0 / (2.0 - purity_val)
            exp_germ_cn_loh = 0.50 + 0.50 * purity_val
            exp_som_loh = purity_val / (purity_val + 2.0 * (1.0 - purity_val))
            if is_germline:
                if abs(vaf_val - exp_germ_no_loh) <= tol:
                    is_monoallelic = True
                elif vaf_val >= min(exp_germ_del_loh, exp_germ_cn_loh) - tol:
                    return (w_bi, "GERMLINE_VAF_CONSISTENT_LOH", False)
            else:
                if vaf_val >= exp_som_loh - tol:
                    return (w_bi, "SOMATIC_VAF_CONSISTENT_LOH", False)
                if vaf_val < max(0.35, exp_som_loh - tol):
                    is_monoallelic = True
        elif vaf_val is not None:
            if vaf_val >= 0.55:
                return (w_bi, "HIGH_VAF_BIALLELIC_OR_LOH", False)
            if vaf_val < 0.35:
                is_monoallelic = True

        if is_monoallelic and gene_sym in self.haplosufficient_monoallelic_genes:
            return (0.0, "HAPLOSUFFICIENT_MONOALLELIC_CARRIER_NO_LOH", False)
        if is_monoallelic:
            return (w_mono, "LOW_VAF_SUBCLONAL_OR_MONOALLELIC_NO_LOH", False)

        missing_vaf_cna = vaf_val is None and cn_val is None
        if missing_vaf_cna:
            return (w_unspec, "UNSPECIFIED_LEGACY_DEFAULT", True)

        return (w_unspec, "UNSPECIFIED_LEGACY_DEFAULT", False)

    def resolve_v2_canonical_drug(self, raw_drug: str) -> str:
        tok = _norm_token(raw_drug)
        if tok in self.v2_drug_synonyms:
            return self.v2_drug_synonyms[tok]
        base = _norm_token(str(raw_drug or "").split("(")[0].split("/")[0].split("+")[0])
        if base in self.v2_drug_synonyms:
            return self.v2_drug_synonyms[base]
        if tok in self.drug_synonyms:
            mapped = self.drug_synonyms[tok]
            return self.v2_drug_synonyms.get(_norm_token(mapped), mapped)
        return tok

    def compute_noisy_or_regimen_hazard(
        self,
        *,
        variants: Sequence[Dict[str, Any]],
        seq_scores: Sequence[Any] = (),
        drug_names: Sequence[str],
        regimen_mode: str = "monotherapy",
        tumor_context: Optional[Dict[str, Any]] = None,
        use_sequence_signal: bool = True,
    ) -> Dict[str, Any]:
        """
        Compute de-mined Noisy-OR Multi-Gene / Multi-Drug Kill Probability from
        `crispro_multigene_kill_v2.json` with 2 Mb genomic-bin max-pooling and
        Two-Domain Zygosity attenuation.
        """
        alpha = float(self.noisy_or_law.get("alpha_hazard_scale", 0.95))
        beta_contra = float(self.noisy_or_law.get("beta_contra_scale", 0.85))

        alt_records, has_disrupted = self.classify_patient_alterations(
            variants=variants,
            seq_scores=seq_scores,
            tumor_context=tumor_context,
            use_sequence_signal=use_sequence_signal,
        )

        # Deduplicate per (gene, mode) taking max dosage_weight
        dedup_alts: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for rec in alt_records:
            if not rec["is_disrupted"] or float(rec["dosage_weight"]) <= 0.0:
                continue
            key = (str(rec["gene"]), str(rec["primary_mode"]))
            prev = dedup_alts.get(key)
            if prev is None or float(rec["dosage_weight"]) > float(prev["dosage_weight"]):
                dedup_alts[key] = rec

        canon_list: List[str] = []
        seen_cd: set[str] = set()
        for raw_d in drug_names or []:
            if not raw_d:
                continue
            cd = self.resolve_v2_canonical_drug(raw_d)
            if cd and cd not in seen_cd:
                seen_cd.add(cd)
                canon_list.append(cd)

        if not dedup_alts or not canon_list:
            return {
                "assessed": False,
                "regimen_mode": regimen_mode,
                "canonical_drugs_evaluated": canon_list,
                "h_plus": 0.0,
                "h_minus": 0.0,
                "p_kill": 0.0,
                "g_contra": 1.0,
                "cumulative_hazard_h_plus": 0.0,
                "cumulative_resistance_h_minus": 0.0,
                "max_contradiction_score": 0.0,
                "g_contra_attenuation": 1.0,
                "noisy_or_p_kill": 0.0,
                "per_drug_hazards": {},
                "genomic_bin_contributions": {},
                "classified_alterations": alt_records,
            }

        per_drug: Dict[str, Dict[str, Any]] = {}
        bin_trace_by_drug: Dict[str, Dict[str, Dict[str, Any]]] = {}

        for cd in canon_list:
            bin_plus: Dict[str, Tuple[float, str, float]] = {}
            bin_minus: Dict[str, float] = {}
            bin_contra: Dict[str, float] = {}
            drug_assessed = False

            for (gene, mode), rec in dedup_alts.items():
                x_a = float(rec["dosage_weight"])
                g_bin = str(rec.get("genomic_bin_2mb") or f"unbinned:{gene}")
                candidate_keys = [f"{gene}:{mode}"]
                if mode == "DEL":
                    candidate_keys.append(f"{gene}:LOF")

                best_cell: Optional[Dict[str, Any]] = None
                matched_ak = candidate_keys[0]
                for ak in candidate_keys:
                    haz_map = self.v2_bilateral_hazards.get(ak)
                    if haz_map and cd in haz_map:
                        best_cell = haz_map[cd]
                        matched_ak = ak
                        break
                if best_cell is None:
                    continue

                drug_assessed = True
                dp = float(best_cell.get("delta_plus", 0.0))
                dm = float(best_cell.get("delta_minus", 0.0))
                cs = float(best_cell.get("contradiction_score", 0.0))
                lfsr = float(best_cell.get("lfsr", 1.0))

                eff_plus = x_a * dp
                eff_minus = x_a * dm
                eff_contra = x_a * cs

                prev_p = bin_plus.get(g_bin)
                if prev_p is None or eff_plus > prev_p[0]:
                    bin_plus[g_bin] = (eff_plus, matched_ak, lfsr)
                bin_minus[g_bin] = max(bin_minus.get(g_bin, 0.0), eff_minus)
                bin_contra[g_bin] = max(bin_contra.get(g_bin, 0.0), eff_contra)

            h_plus_d = float(sum(v[0] for v in bin_plus.values()))
            h_minus_d = float(sum(bin_minus.values()))
            max_c_d = float(max(bin_contra.values())) if bin_contra else 0.0
            contra_prod = 1.0
            for c_val in bin_contra.values():
                if c_val >= 0.35:
                    contra_prod *= float(max(0.05, 1.0 - 0.80 * c_val))
            g_contra_d = float(np.exp(-beta_contra * h_minus_d) * contra_prod)
            p_kill_d = float(g_contra_d * (1.0 - np.exp(-alpha * h_plus_d)))

            per_drug[cd] = {
                "assessed": drug_assessed,
                "h_plus": round(h_plus_d, 5),
                "h_minus": round(h_minus_d, 5),
                "max_contradiction": round(max_c_d, 4),
                "g_contra": round(g_contra_d, 5),
                "p_kill": round(p_kill_d, 5),
            }
            bin_trace_by_drug[cd] = {
                b: {
                    "winning_alteration": meta[1],
                    "effective_delta_plus": round(meta[0], 5),
                    "lfsr": round(meta[2], 5),
                }
                for b, meta in bin_plus.items()
                if meta[0] > 0.0
            }

        ranked_monotherapies = sorted(
            [
                {
                    "drug": cd,
                    "h_plus": per_drug[cd]["h_plus"],
                    "h_minus": per_drug[cd]["h_minus"],
                    "p_kill": per_drug[cd]["p_kill"],
                    "g_contra": per_drug[cd]["g_contra"],
                    "max_contradiction": per_drug[cd]["max_contradiction"],
                }
                for cd in canon_list
                if per_drug.get(cd, {}).get("assessed")
            ],
            key=lambda row: (-float(row["p_kill"]), -float(row["h_plus"]), float(row["h_minus"])),
        )

        any_assessed = any(v["assessed"] for v in per_drug.values())
        combo_gamma = 1.0
        combo_gamma_applied = 1.0
        ranked_combinations: List[Dict[str, Any]] = []
        if str(regimen_mode or "").strip().lower() == "combination":
            h_plus_vals = [float(v["h_plus"]) for v in per_drug.values()]
            h_plus_raw = float(sum(h_plus_vals))
            h_plus_max = float(max(h_plus_vals, default=0.0))
            combo_gamma = self._combo_diminishing_gamma(canon_list)
            h_plus_tot = float(h_plus_max + combo_gamma * max(0.0, h_plus_raw - h_plus_max))
            combo_gamma_applied = combo_gamma
            h_minus_tot = float(sum(v["h_minus"] for v in per_drug.values()))
            max_contra_tot = float(max((v["max_contradiction"] for v in per_drug.values()), default=0.0))
            g_contra_tot = float(np.prod([v["g_contra"] for v in per_drug.values()])) if per_drug else 1.0
            p_kill_tot = float(g_contra_tot * (1.0 - np.exp(-alpha * h_plus_tot)))
            selected_drugs = canon_list
            if len(canon_list) >= 2:
                ranked_combinations = [
                    {
                        "drugs": list(canon_list),
                        "regimen_mode": "combination",
                        "h_plus_raw": round(h_plus_raw, 5),
                        "combo_diminishing_gamma": round(combo_gamma, 4),
                        "combo_gamma_applied": round(combo_gamma_applied, 4),
                        "h_plus": round(h_plus_tot, 5),
                        "h_minus": round(h_minus_tot, 5),
                        "p_kill": round(p_kill_tot, 5),
                        "g_contra": round(g_contra_tot, 5),
                        "overlapping_myelosuppression": self._combo_has_overlapping_myelosuppression(canon_list),
                        "max_contradiction": round(max_contra_tot, 4),
                    }
                ]
        else:
            best_cd = max(
                canon_list,
                key=lambda d: (per_drug[d]["p_kill"], -per_drug[d]["h_minus"], -per_drug[d]["max_contradiction"]),
            )
            h_plus_tot = float(per_drug[best_cd]["h_plus"])
            h_minus_tot = float(per_drug[best_cd]["h_minus"])
            max_contra_tot = float(per_drug[best_cd]["max_contradiction"])
            g_contra_tot = float(per_drug[best_cd]["g_contra"])
            p_kill_tot = float(per_drug[best_cd]["p_kill"])
            selected_drugs = [best_cd]

        return {
            "assessed": any_assessed,
            "regimen_mode": regimen_mode,
            "canonical_drugs_evaluated": canon_list,
            "selected_drugs": selected_drugs,
            "h_plus": round(h_plus_tot, 5),
            "h_minus": round(h_minus_tot, 5),
            "p_kill": round(p_kill_tot, 5),
            "g_contra": round(g_contra_tot, 5),
            "cumulative_hazard_h_plus": round(h_plus_tot, 5),
            "cumulative_resistance_h_minus": round(h_minus_tot, 5),
            "max_contradiction_score": round(max_contra_tot, 4),
            "g_contra_attenuation": round(g_contra_tot, 5),
            "noisy_or_p_kill": round(p_kill_tot, 5),
            "per_drug_hazards": per_drug,
            "genomic_bin_contributions": bin_trace_by_drug,
            "classified_alterations": alt_records,
            "ranked_monotherapies": ranked_monotherapies,
            "ranked_combinations": ranked_combinations,
            "combo_diminishing_gamma": round(combo_gamma, 4) if combo_gamma != 1.0 else None,
            "combo_gamma_applied": round(combo_gamma_applied, 4),
            "zygosity_verification_required": any(
                bool(rec.get("zygosity_verification_required")) for rec in alt_records
            ),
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
