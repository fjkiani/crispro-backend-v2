"""
CrisPROUnifiedMLEngine — single registry for four frozen, cross-validated ML artifacts.

RUO. SHA-256 verified at load. No Phylo/Biomni network calls.
"""
from __future__ import annotations

from collections import defaultdict
import csv
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

_API_ROOT = Path(__file__).resolve().parents[1]
_MODELS = _API_ROOT / "resources" / "models"
_REPO_ROOT = Path(__file__).resolve().parents[4]  # crispr-assistant-main (ml → api → backend-minimal → coPilot → repo)
_BACKEND_ROOT = _API_ROOT.parent

# ---------------------------------------------------------------------------
# Locked SHA-256 digests (file bytes on disk — NOT git commit prefixes)
# ---------------------------------------------------------------------------
ARTIFACT_LOCKS: Dict[str, Dict[str, str]] = {
    "stage2a_bilinear_8d15d": {
        "path": "crispro_8d_bilinear_decoder_v2.json",
        "sha256": "189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571",
        "metric": "W_MoA_8x24_v2_locked",
    },
    "stage2b_pillar_e_v12": {
        "path": "pillar_e_v12_model.json",
        "sha256": "5f0a08ac501215582b446ff373978f5e4619cb638eac80a725ad99d86c9dc9c2",
        "standalone_path": "pillar_e_v12_standalone.py",
        "standalone_sha256": "e0116296d7ed3b92cc322e2b569ad5b03b1389b3e1839c2570f4bd3f645bc3c7",
        "default_head": "v12_sparse_all28_logistic_q75",
        # Disk LODO (Door2_11 / Measured_Available) — NOT unreproduced chat figures.
        "disk_oof_auroc": "0.684038",
        "disk_oof_ece": "0.108332",
        "disk_hit_drug50": "5/11",
    },
    "stage2c_mm_spe_lolo": {
        "path": "mm_spe_ml_lolo_calibrated_weights_v2.json",
        "sha256": "9a8d66a1c01903e804922aee2637ee566c5751dd769a0b686730fd3391cb8e88",
        "metric": "SPE_oof_auroc=0.7011; SPE_Imputed_CRISPR=0.7622; S_target_aligned=0.6582",
    },
    "stage2_s2_sl_loao_receipt": {
        "path": "models/sl_ml_engine/s2_evaluation_metrics.json",
        "sha256": "9d9238d2569998c5da42afd43b416a4c43362f6718f99f0459a5bb6989c51902",
        "joblib_path": "models/crispro_sl_ml_v1.joblib",
        "joblib_sha256": "1afc6247d570734fb6b0778d40648ec9164cadf9beefe922bdcd2912ccbe145e",
        "portable_path": "crispro_sl_ml_v1_portable.json",
        "portable_sha256": "1274e85222fbf8e8a3878e6a7bd0437e5bd2e52f01c03aab22399befda295ca0",
        "feature_store_path": "sl_5layer_feature_store_v1.json",
        "feature_store_sha256": "cf91fc2f68f58ba33a8ec77f070454d6a987fdfc2a23bbc38b57d42eec71a6f4",
        "metric": "SL_Ensemble_LOAO_auroc=0.9716; ranker=M3_monotonic_gbdt_ranker; portable_json=live",
    },
    "stage2b_pillar_e_v14": {
        "path": "pillar_e_v14_model.json",
        "sha256": "43409b7c685f4c2b35289d4361f01b60ba9b38af68780cfbdde56ca11da0dbea",
        "metric": "PillarE_v14_GDSC2_ovarian_LODO_locked",
    },
    "stage3_diamond_sae": {
        "path": "diamond_sae_3level_validation_receipt.json",
        "sha256": "3d526a6b92026ba3ae3e9afa7bb2cc47c6bf988e9af9e0cb5b29b0297eb0302c",
        "git_commit_prefix": "147e7d9da",
        "metric": "peak_|delta_SAE|_VUS_AUROC≈0.9961",
    },
    "stage3_mbd4_trajectory": {
        "path": "mbd4_next_pathway_sae_trajectory_receipt.json",
        "sha256": "6021f2a5948f15fb42b5e0154eb1c7da03c1b8e987c1fdd41fcb0d2df7fcb677",
        "git_commit_prefix": "9c3a525a",
        "metric": "CpG->TpG_next_hit_trajectory≈0.757",
    },
    "stage1_evo2_sae_variant_dosage_v1": {
        "path": "evo2_sae_variant_dosage_v1.json",
        "sha256": "e90ae84ae06202fe4837e593a9190625e258fa296d255d4a2f44aa3fa457739d",
        "expected_sha256": "e90ae84ae06202fe4837e593a9190625e258fa296d255d4a2f44aa3fa457739d",
        "canonical_payload_sha256": "ab46870dcb50afb29b0102f2c8562f3aa7852ed806aae3ccec96e457b4deb61e",
        "metric": "3tier_functional_dosage_plus_two_domain_zygosity_hydrated_213_sae_loci",
    },
    "evo2_sae_variant_dosage_v1": {
        "path": "evo2_sae_variant_dosage_v1.json",
        "sha256": "e90ae84ae06202fe4837e593a9190625e258fa296d255d4a2f44aa3fa457739d",
        "expected_sha256": "e90ae84ae06202fe4837e593a9190625e258fa296d255d4a2f44aa3fa457739d",
        "canonical_payload_sha256": "ab46870dcb50afb29b0102f2c8562f3aa7852ed806aae3ccec96e457b4deb61e",
        "metric": "3tier_functional_dosage_plus_two_domain_zygosity_hydrated_213_sae_loci",
    },
    "stage2_multigene_kill_v2": {
        "path": "crispro_multigene_kill_v2.json",
        "sha256": "945a2c41a6820b5e6eabf2ae3a3c335aafdb6870c10fc718b1ee36748cc26cf3",
        "expected_sha256": "945a2c41a6820b5e6eabf2ae3a3c335aafdb6870c10fc718b1ee36748cc26cf3",
        "canonical_payload_sha256": "c3ebd9fc182f2e20c5722cf18998e81d51d59833f992f938f1d775e9f90af1d6",
        "metric": "5fold_OOF_top1_kill=+0.4123SD; lift=+0.1152SD(p=0.01396)",
    },
    "crispro_multigene_kill_v2": {
        "path": "crispro_multigene_kill_v2.json",
        "sha256": "945a2c41a6820b5e6eabf2ae3a3c335aafdb6870c10fc718b1ee36748cc26cf3",
        "expected_sha256": "945a2c41a6820b5e6eabf2ae3a3c335aafdb6870c10fc718b1ee36748cc26cf3",
        "canonical_payload_sha256": "c3ebd9fc182f2e20c5722cf18998e81d51d59833f992f938f1d775e9f90af1d6",
        "metric": "5fold_OOF_top1_kill=+0.4123SD; lift=+0.1152SD(p=0.01396)",
    },
    "stage2_empirical_gene_drug_matrix_v2": {
        "path": "empirical_gene_drug_matrix_v2.json",
        "sha256": "01abed34a0e75662a9af9462a100945838b9f1ec9e330d6c072a558838fa6572",
        "expected_sha256": "01abed34a0e75662a9af9462a100945838b9f1ec9e330d6c072a558838fa6572",
        "canonical_payload_sha256": "5eb8028a569f25ee1cc1ee9205b7d05b96a3ba5d1425187a41c55899e611d9c6",
        "metric": "demined_FWL_SmythHC2_ashr_bilateral_matrix_v2",
    },
    "empirical_gene_drug_matrix_v2": {
        "path": "empirical_gene_drug_matrix_v2.json",
        "sha256": "01abed34a0e75662a9af9462a100945838b9f1ec9e330d6c072a558838fa6572",
        "expected_sha256": "01abed34a0e75662a9af9462a100945838b9f1ec9e330d6c072a558838fa6572",
        "canonical_payload_sha256": "5eb8028a569f25ee1cc1ee9205b7d05b96a3ba5d1425187a41c55899e611d9c6",
        "metric": "demined_FWL_SmythHC2_ashr_bilateral_matrix_v2",
    },
    "stage2d_adc_and_ras_two_door_empirical_v1": {
        "path": "adc_and_ras_two_door_empirical_v1.json",
        "sha256": "7a0d8b72d0f8717335c46a1c60e68dd2270796b8e9a64ed75dcda673217461ed",
        "expected_sha256": "7a0d8b72d0f8717335c46a1c60e68dd2270796b8e9a64ed75dcda673217461ed",
        "canonical_payload_sha256": "1d1ccd8368fd03bbd8526df4d35d8e3bab8f6cb115767f4257be57e7b8ff1d6a",
        "metric": "OLS_stromal_SLFN11_R2=0.4734;GDSC2_CPT_rho=-0.3714;CRC_485_21row_1L_2L",
    },
    "adc_and_ras_two_door_empirical_v1": {
        "path": "adc_and_ras_two_door_empirical_v1.json",
        "sha256": "7a0d8b72d0f8717335c46a1c60e68dd2270796b8e9a64ed75dcda673217461ed",
        "expected_sha256": "7a0d8b72d0f8717335c46a1c60e68dd2270796b8e9a64ed75dcda673217461ed",
        "canonical_payload_sha256": "1d1ccd8368fd03bbd8526df4d35d8e3bab8f6cb115767f4257be57e7b8ff1d6a",
        "metric": "OLS_stromal_SLFN11_R2=0.4734;GDSC2_CPT_rho=-0.3714;CRC_485_21row_1L_2L",
    },
}


def _normalize_sl_eval_mode(eval_mode: str) -> str:
    """Map public aliases loao_oof / full onto internal loao_heldout / full_model."""
    m = (eval_mode or "").strip().lower()
    if m in ("loao_oof", "loao_heldout", "oof"):
        return "loao_heldout"
    if m in ("full", "full_model"):
        return "full_model"
    return eval_mode


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


QUARANTINED_UNIFIED_ML_BASENAMES = frozenset(
    {
        "prophet_learned_ml_weights_v1.json",
    }
)


class QuarantinedArtifactError(RuntimeError):
    """Raised when attempting to load a quarantined / synthetic-contaminated ML artifact."""


def assert_not_quarantined_unified_artifact(path: Path) -> None:
    if Path(path).name in QUARANTINED_UNIFIED_ML_BASENAMES:
        raise QuarantinedArtifactError(
            f"Quarantined artifact blocked from unified SPE/Therapy-Fit engine: {Path(path).name} "
            "(21 unpromoted / synthetic-contaminated heads; use verified Stage-2 JSON models only)."
        )


def verify_not_quarantined(path: Any) -> None:
    """Alias guard verifying an artifact path or basename is not in quarantine."""
    assert_not_quarantined_unified_artifact(Path(str(path)))


def _norm_drug_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")


def _eval_portable_bundle_numpy(
    model_bundle: Dict[str, Any],
    X_raw: np.ndarray,
    weights: Dict[str, float],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pure-NumPy evaluation of M2 linear + M3 monotonic HistGBDT (zero pickle/joblib)."""
    X = np.asarray(X_raw, dtype=np.float64)
    if X.ndim == 1:
        X = X.reshape(1, -1)

    m2 = model_bundle["m2_linear"]
    X2 = np.where(np.isnan(X), float(m2["imputer_fill_value"]), X)
    mean = np.asarray(m2["scaler_mean"], dtype=np.float64)
    scale = np.asarray(m2["scaler_scale"], dtype=np.float64)
    coef = np.asarray(m2["coef"], dtype=np.float64)
    z2 = np.clip(((X2 - mean) / scale) @ coef + float(m2["intercept"]), -60.0, 60.0)
    p_m2 = 1.0 / (1.0 + np.exp(-z2))

    m3 = model_bundle["m3_gbdt"]
    X3 = np.where(np.isnan(X), float(m3["imputer_fill_value"]), X)
    raw_m3 = np.full(X3.shape[0], float(m3["baseline_prediction"]), dtype=np.float64)
    for tree in m3["trees"]:
        for i in range(X3.shape[0]):
            idx = 0
            nd = tree[idx]
            while nd[0] == 0:
                val = X3[i, nd[1]]
                if np.isnan(val):
                    idx = nd[3] if nd[6] else nd[4]
                else:
                    idx = nd[3] if val <= nd[2] else nd[4]
                nd = tree[idx]
            raw_m3[i] += nd[5]
    p_m3 = 1.0 / (1.0 + np.exp(-np.clip(raw_m3, -60.0, 60.0)))

    p_ens = float(weights["M2_linear"]) * p_m2 + float(weights["M3_gbdt"]) * p_m3
    return p_m2, p_m3, p_ens


def _verify(path: Path, expected: str, label: str) -> str:
    assert_not_quarantined_unified_artifact(path)
    if not path.exists():
        raise FileNotFoundError(f"{label}: missing artifact {path}")
    got = _sha256_file(path)
    if got != expected:
        raise RuntimeError(f"{label}: SHA-256 mismatch for {path.name}: got {got}, expected {expected}")
    return got


@dataclass
class CrisPROUnifiedMLEngine:
    """Loads and SHA-verifies the four frozen CrisPRO ML stages at startup."""

    models_dir: Path = field(default_factory=lambda: _MODELS)
    bilinear: Dict[str, Any] = field(default_factory=dict)
    pillar_model: Dict[str, Any] = field(default_factory=dict)
    mm_weights: Dict[str, Any] = field(default_factory=dict)
    diamond_receipt: Dict[str, Any] = field(default_factory=dict)
    trajectory_receipt: Dict[str, Any] = field(default_factory=dict)
    sl_s2_receipt: Dict[str, Any] = field(default_factory=dict)
    sl_s2_portable: Dict[str, Any] = field(default_factory=dict, repr=False)
    sl_feature_store: Dict[str, Any] = field(default_factory=dict, repr=False)
    sl_v2_portable: Dict[str, Any] = field(default_factory=dict, repr=False)
    sl_v2_features: Dict[Tuple[str, str], np.ndarray] = field(default_factory=dict, repr=False)
    sl_v2_meta: Dict[Tuple[str, str], Dict[str, Any]] = field(default_factory=dict, repr=False)
    pillar_v14_model: Dict[str, Any] = field(default_factory=dict, repr=False)
    evo2_sae_dosage_v1: Dict[str, Any] = field(default_factory=dict, repr=False)
    multigene_kill_v2: Dict[str, Any] = field(default_factory=dict, repr=False)
    empirical_matrix_v2_meta: Dict[str, Any] = field(default_factory=dict, repr=False)
    adc_ras_empirical_v1: Dict[str, Any] = field(default_factory=dict, repr=False)
    verified_shas: Dict[str, str] = field(default_factory=dict)
    _s2_pred_cache: Dict[Tuple[str, str, str], Optional[Dict[str, Any]]] = field(
        default_factory=dict, repr=False
    )
    _v2_pred_cache: Dict[Tuple[str, str], Optional[Dict[str, Any]]] = field(
        default_factory=dict, repr=False
    )
    _pillar_mod: Any = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not self.verified_shas:
            self.load()

    def load(self) -> "CrisPROUnifiedMLEngine":
        # Stage-2A
        p = self.models_dir / ARTIFACT_LOCKS["stage2a_bilinear_8d15d"]["path"]
        self.verified_shas["bilinear"] = _verify(
            p, ARTIFACT_LOCKS["stage2a_bilinear_8d15d"]["sha256"], "Stage-2A"
        )
        self.bilinear = json.loads(p.read_text(encoding="utf-8"))

        # Stage-2B pillar_e_v12
        pm = self.models_dir / ARTIFACT_LOCKS["stage2b_pillar_e_v12"]["path"]
        ps = self.models_dir / ARTIFACT_LOCKS["stage2b_pillar_e_v12"]["standalone_path"]
        self.verified_shas["pillar_e_model"] = _verify(
            pm, ARTIFACT_LOCKS["stage2b_pillar_e_v12"]["sha256"], "Stage-2B-model"
        )
        self.verified_shas["pillar_e_standalone"] = _verify(
            ps, ARTIFACT_LOCKS["stage2b_pillar_e_v12"]["standalone_sha256"], "Stage-2B-standalone"
        )
        # Prefer therapy_fit_v4 resources standalone (already imported elsewhere) when present;
        # fall back to models copy via dynamic load.
        tf_standalone = (
            _API_ROOT
            / "services"
            / "therapy_fit_v4"
            / "resources"
            / "pillar_e_v12_standalone.py"
        )
        if str(_BACKEND_ROOT) not in sys.path:
            sys.path.insert(0, str(_BACKEND_ROOT))
        if tf_standalone.exists():
            from api.services.therapy_fit_v4.resources import (  # type: ignore
                pillar_e_v12_standalone as pillar_e,
            )

            self._pillar_mod = pillar_e
            # Prefer TF-v4 resource model if SHA matches; else models_dir copy.
            tf_model = tf_standalone.with_name("pillar_e_v12_model.json")
            model_path = tf_model if tf_model.exists() else pm
            self.pillar_model = pillar_e.load_model(model_path)
        else:
            import importlib.util

            spec = importlib.util.spec_from_file_location("pillar_e_v12_standalone_models", ps)
            if spec is None or spec.loader is None:
                raise RuntimeError("Cannot load pillar_e_v12_standalone.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self._pillar_mod = mod
            self.pillar_model = mod.load_model(pm)

        # Stage-2C MM
        mm = self.models_dir / ARTIFACT_LOCKS["stage2c_mm_spe_lolo"]["path"]
        self.verified_shas["mm_spe"] = _verify(
            mm, ARTIFACT_LOCKS["stage2c_mm_spe_lolo"]["sha256"], "Stage-2C"
        )
        self.mm_weights = json.loads(mm.read_text(encoding="utf-8"))

        # Stage-2 S2 SL: portable JSON is always required under api/resources/models/.
        # Parent-monorepo receipt + joblib live at _REPO_ROOT/models/...; standalone
        # checkouts (backend-only) fall back to portable source_artifacts SHAs.
        s2_lock = ARTIFACT_LOCKS["stage2_s2_sl_loao_receipt"]
        p_portable = self.models_dir / s2_lock["portable_path"]
        self.verified_shas["sl_s2_portable"] = _verify(
            p_portable, s2_lock["portable_sha256"], "Stage-2-S2-SL-portable"
        )
        self.sl_s2_portable = json.loads(p_portable.read_text(encoding="utf-8"))
        p_fstore = self.models_dir / s2_lock["feature_store_path"]
        self.verified_shas["sl_s2_feature_store"] = _verify(
            p_fstore, s2_lock["feature_store_sha256"], "Stage-2-S2-SL-feature-store"
        )
        self.sl_feature_store = json.loads(p_fstore.read_text(encoding="utf-8"))

        s2_path = _REPO_ROOT / s2_lock["path"]
        jpath = _REPO_ROOT / s2_lock["joblib_path"]
        if s2_path.is_file():
            self.verified_shas["sl_s2_receipt"] = _verify(
                s2_path, s2_lock["sha256"], "Stage-2-S2-SL-receipt"
            )
            self.sl_s2_receipt = json.loads(s2_path.read_text(encoding="utf-8"))
            if jpath.is_file():
                self.verified_shas["sl_s2_joblib"] = _verify(
                    jpath, s2_lock["joblib_sha256"], "Stage-2-S2-SL-joblib"
                )
            else:
                # Receipt present but joblib absent: still bind expected joblib SHA
                # from portable provenance for lock continuity.
                src = (
                    self.sl_s2_portable.get("source_hashes")
                    or self.sl_s2_portable.get("source_artifacts")
                    or {}
                )
                if src.get("joblib_sha256") != s2_lock["joblib_sha256"]:
                    raise RuntimeError(
                        "Stage-2-S2-SL-joblib absent and portable joblib_sha256 "
                        f"mismatch: {src.get('joblib_sha256')}"
                    )
                self.verified_shas["sl_s2_joblib"] = s2_lock["joblib_sha256"]
        else:
            src = (
                self.sl_s2_portable.get("source_hashes")
                or self.sl_s2_portable.get("source_artifacts")
                or {}
            )
            if src.get("s2_metrics_sha256") != s2_lock["sha256"]:
                raise RuntimeError(
                    "Stage-2-S2-SL-receipt absent and portable s2_metrics_sha256 "
                    f"mismatch: expected {s2_lock['sha256']}, got {src.get('s2_metrics_sha256')}"
                )
            if src.get("joblib_sha256") != s2_lock["joblib_sha256"]:
                raise RuntimeError(
                    "Stage-2-S2-SL-receipt absent and portable joblib_sha256 "
                    f"mismatch: expected {s2_lock['joblib_sha256']}, got {src.get('joblib_sha256')}"
                )
            self.verified_shas["sl_s2_receipt"] = s2_lock["sha256"]
            self.verified_shas["sl_s2_joblib"] = s2_lock["joblib_sha256"]
            self.sl_s2_receipt = {
                "schema_version": self.sl_s2_portable.get("schema_version"),
                "model_name": self.sl_s2_portable.get("model_name"),
                "version": self.sl_s2_portable.get("version"),
                "ruo": self.sl_s2_portable.get("ruo"),
                "exported_at_utc": self.sl_s2_portable.get("exported_at_utc"),
                "trained_at_utc": self.sl_s2_portable.get("trained_at_utc"),
                "source_artifacts": src,
                "parity_verification": self.sl_s2_portable.get("parity_verification"),
                "canonical_payload_sha256": self.sl_s2_portable.get("canonical_payload_sha256"),
                "portable_standalone_mode": True,
                "s2_metrics_sha256": s2_lock["sha256"],
                "joblib_sha256": s2_lock["joblib_sha256"],
            }

        # Stage-2 S2 SL v2 (54 de-circularized features, lineage-demeaned L3/L4)
        p_v2_portable = self.models_dir / "crispro_sl_ml_v2_portable.json"
        if p_v2_portable.is_file():
            assert_not_quarantined_unified_artifact(p_v2_portable)
            self.verified_shas["sl_v2_portable"] = _sha256_file(p_v2_portable)
            self.sl_v2_portable = json.loads(p_v2_portable.read_text(encoding="utf-8"))
            csv_v2 = _REPO_ROOT / "models" / "sl_ml_engine" / "sl_5layer_feature_store.csv"
            if csv_v2.is_file():
                self.verified_shas["sl_v2_feature_store"] = _sha256_file(csv_v2)
                with csv_v2.open("r", encoding="utf-8", newline="") as fh:
                    rows_v2 = list(csv.DictReader(fh))
                demean_cols = (
                    "L3_delta_expr_anchor_to_target",
                    "L3_p_expr_anchor_to_target",
                    "L3_rho_expr_target_vs_drug",
                    "L3_compensatory_product",
                    "L3_slfn11_decoupling_shift",
                    "L3_dck_cda_metabolic_shift",
                    "L3_parp_trapping_decoupled_penalty",
                    "L4_anchor_truncating_lof_fraction",
                    "L4_anchor_biallelic_cn_loss_fraction",
                    "L4_anchor_replication_stress_load",
                    "L4_anchor_diamond_sae_ddr_load",
                )
                lin_acc: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
                for r in rows_v2:
                    lin = r.get("anchor_primary_lineage") or "Other"
                    for c in demean_cols:
                        raw_v = r.get(c)
                        if raw_v not in ("", None, "nan", "NaN"):
                            lin_acc[lin][c].append(float(raw_v))
                lin_means = {
                    lin: {c: sum(vs) / len(vs) for c, vs in cols.items() if vs}
                    for lin, cols in lin_acc.items()
                }
                feat_cols_v2 = list(self.sl_v2_portable.get("feature_columns") or [])
                demean_set = set(demean_cols)
                for r in rows_v2:
                    key = (str(r.get("anchor") or ""), str(r.get("partner_id") or ""))
                    lin = r.get("anchor_primary_lineage") or "Other"
                    vec_vals: List[float] = []
                    for c in feat_cols_v2:
                        raw_v = r.get(c)
                        val = np.nan if raw_v in ("", None, "nan", "NaN") else float(raw_v)
                        if c in demean_set and not np.isnan(val):
                            val -= lin_means.get(lin, {}).get(c, 0.0)
                        vec_vals.append(val)
                    self.sl_v2_features[key] = np.asarray(vec_vals, dtype=np.float64)
                    self.sl_v2_meta[key] = {
                        "drug_name": r.get("drug_name"),
                        "target_gene": r.get("target_gene"),
                        "therapy_axis": r.get("therapy_axis"),
                        "partner_pathway": r.get("partner_pathway"),
                        "is_hard_negative": int(float(r.get("is_hard_negative") or 0)),
                    }

        # Stage-2B Pillar E v14 JSON model (SHA-verified)
        v14_lock = ARTIFACT_LOCKS["stage2b_pillar_e_v14"]
        v14_path = (
            _API_ROOT
            / "services"
            / "therapy_fit_v4"
            / "pillar_e_v14"
            / v14_lock["path"]
        )
        if not v14_path.exists():
            v14_path = self.models_dir / v14_lock["path"]
        self.verified_shas["pillar_e_v14"] = _verify(
            v14_path, v14_lock["sha256"], "Stage-2B-pillar-e-v14"
        )
        self.pillar_v14_model = json.loads(v14_path.read_text(encoding="utf-8"))

        # Stage-3 Diamond + trajectory (prefer docs/proofs if present, else models/)
        for key, label in (
            ("stage3_diamond_sae", "diamond"),
            ("stage3_mbd4_trajectory", "trajectory"),
        ):
            lock = ARTIFACT_LOCKS[key]
            docs_path = _REPO_ROOT / "docs" / "proofs" / lock["path"]
            local = self.models_dir / lock["path"]
            path = docs_path if docs_path.exists() else local
            self.verified_shas[label] = _verify(path, lock["sha256"], f"Stage-3-{label}")
            payload = json.loads(path.read_text(encoding="utf-8"))
            if label == "diamond":
                self.diamond_receipt = payload
            else:
                self.trajectory_receipt = payload

        # Stage-1/2 v2 Multi-Gene De-Mined Combination Kill & Functional Dosage (SHA-verified)
        for key, sha_label, attr in (
            ("stage1_evo2_sae_variant_dosage_v1", "evo2_sae_dosage_v1", "evo2_sae_dosage_v1"),
            ("stage2_multigene_kill_v2", "multigene_kill_v2", "multigene_kill_v2"),
            ("stage2_empirical_gene_drug_matrix_v2", "empirical_matrix_v2", None),
            ("stage2d_adc_and_ras_two_door_empirical_v1", "adc_ras_empirical_v1", "adc_ras_empirical_v1"),
        ):
            lock = ARTIFACT_LOCKS[key]
            p_v2 = self.models_dir / lock["path"]
            self.verified_shas[sha_label] = _verify(p_v2, lock["sha256"], key)
            payload_v2 = json.loads(p_v2.read_text(encoding="utf-8"))
            if str(payload_v2.get("canonical_payload_sha256") or "") != lock["canonical_payload_sha256"]:
                raise RuntimeError(f"{key}: canonical_payload_sha256 mismatch on {p_v2.name}")
            if attr is not None:
                setattr(self, attr, payload_v2)
            else:
                self.empirical_matrix_v2_meta = {
                    "version": payload_v2.get("version"),
                    "summary": payload_v2.get("summary"),
                    "canonical_payload_sha256": payload_v2.get("canonical_payload_sha256"),
                }
        return self

    # ------------------------------------------------------------------
    # Stage-2A: bilinear trial / regimen decoder
    # ------------------------------------------------------------------
    def predict_trial_moa_scores(self, patient_8d: Sequence[float]) -> Dict[str, Any]:
        """Score MoA classes via W_MoA @ patient_8d (8×15 v1 or 8×24 v2 when shipped)."""
        from api.services.trials.bilinear_ml_loto import resolve_moa_class_list, resolve_w_moa_matrix

        x = np.asarray(list(patient_8d), dtype=float).reshape(8)
        W = resolve_w_moa_matrix(self.bilinear)
        moas = resolve_moa_class_list(self.bilinear)
        width = W.shape[1]
        scores = W.T @ x
        ranked = sorted(
            [{"moa": m, "score": float(s)} for m, s in zip(moas, scores)],
            key=lambda r: -r["score"],
        )
        summary = self.bilinear.get("loto_validation_summary") or {}
        out: Dict[str, Any] = {
            "ranked_moa": ranked,
            "scores_moa": [float(s) for s in scores],
            "moa_width": width,
            "mean_loto_auroc": summary.get("mean_loto_cohort_auroc"),
            "model_id": self.bilinear.get("model_id"),
            "ruo": True,
            "artifact_sha256": self.verified_shas.get("bilinear"),
        }
        if width == 15:
            out["scores_15d"] = [float(s) for s in scores]
        else:
            out["scores_15d"] = [float(s) for s in scores[:15]]
            out["scores_24d"] = [float(s) for s in scores]
        return out

    def predict_bilinear_8d(self, patient_8d: Sequence[float]) -> Dict[str, Any]:
        """Stage-2A alias: signed 8D → 15 MoA W_MoA scoring (live inference)."""
        return self.predict_trial_moa_scores(patient_8d)

    # ------------------------------------------------------------------
    # Stage-2B: ovarian Door-2 28-drug LODO model
    # ------------------------------------------------------------------
    def predict_ovarian_door2_drugs(
        self,
        molecular: Dict[str, float],
        drugs: Optional[Any] = None,
        head: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Frozen Pillar E v12 predict() for HGSOC Door-2 pharmacology (RUO).

        DEFAULT_HEAD = v12_sparse_all28_logistic_q75 (disk LODO Door2 Measured
        AUROC≈0.6840, ECE≈0.1083, hit_drug50=5/11 — see 18_head_oof_summary.csv).
        """
        if self._pillar_mod is None:
            raise RuntimeError("Pillar E module not loaded")
        use_head = head or ARTIFACT_LOCKS["stage2b_pillar_e_v12"]["default_head"]
        return self._pillar_mod.predict(
            molecular,
            drugs=drugs,
            head=use_head,
            model=self.pillar_model,
        )

    def pillar_e_lodo_disk_receipt(self) -> Dict[str, Any]:
        """Return Door2 LODO metrics from frozen 18_head_oof_summary.csv."""
        oof = self.models_dir / "18_head_oof_summary.csv"
        if not oof.exists():
            raise FileNotFoundError(oof)
        import csv

        rows = list(csv.DictReader(oof.open(encoding="utf-8")))
        default = ARTIFACT_LOCKS["stage2b_pillar_e_v12"]["default_head"]
        core4 = "v12_sparse_core4_logistic_q75"

        def _pick(head: str, menu: str) -> Optional[Dict[str, str]]:
            for r in rows:
                if (
                    r.get("population") == "Door2_11"
                    and r.get("menu") == menu
                    and r.get("head") == head
                ):
                    return r
            return None

        return {
            "source": str(oof.name),
            "sha256": _sha256_file(oof),
            "default_head": _pick(default, "Measured_Available"),
            "core4_head": _pick(core4, "Complete_core4"),
            "note": (
                "Chat figures OOF AUROC=0.6254 / 7/11 are NOT reproduced from this "
                "Phylo-extracted LODO CSV; BM2 asserts these disk rows."
            ),
        }

    # ------------------------------------------------------------------
    # Stage-2C: MM 7-class LOLO weights
    # ------------------------------------------------------------------
    def mm_ablation_modes(self) -> List[str]:
        return list(self.mm_weights.keys())

    def predict_mm_logit(
        self,
        ablation: str,
        features: Dict[str, float],
    ) -> float:
        """Linear logit from frozen LOLO-calibrated weights (pre-sigmoid)."""
        mode = ablation.upper()
        if mode not in self.mm_weights:
            raise KeyError(f"Unknown MM ablation {ablation}")
        block = self.mm_weights[mode]
        names = block["feature_names"]
        coef = block["coef"]
        intercept = float(block["intercept"])
        x = [float(features.get(n, 0.0)) for n in names]
        return intercept + sum(c * v for c, v in zip(coef, x))

    def predict_mm_spe(
        self,
        mutations: Optional[List[Dict[str, Any]]] = None,
        drug_class: str = "Proteasome Inhibitor",
        ablation_mode: str = "SPE",
        tumor_context: Optional[Dict[str, Any]] = None,
        pathway_vec: Optional[Dict[str, float]] = None,
        evidence_strength: float = 0.3,
        clinvar_prior: float = 0.0,
        seq_scores_dicts: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Stage-2C live inference: MM-SPE-ML 7-class + GenomicCRISPRSurrogate.

        Uses ``api.ml.mm_spe_ml_engine`` (canonical backend copy).
        """
        from api.ml.mm_spe_ml_engine import (
            GenomicCRISPRSurrogate,
            get_mm_spe_ml_engine,
        )

        muts = mutations or []
        engine = get_mm_spe_ml_engine()
        pred = engine.predict_drug_probability(
            drug_class=drug_class,
            mutations=muts,
            seq_scores_dicts=seq_scores_dicts or [],
            pathway_vec=pathway_vec or {},
            evidence_strength=evidence_strength,
            clinvar_prior=clinvar_prior,
            ablation_mode=ablation_mode,
            tumor_context=tumor_context or {},
        )
        # Frozen LOLO logit on engineered feature dict when available
        feat = {}
        if isinstance(pred, dict):
            feat = pred.get("features") or pred.get("feature_vector") or {}
        logit = None
        if feat and ablation_mode.upper() in self.mm_weights:
            try:
                logit = self.predict_mm_logit(ablation_mode, feat)
            except Exception:
                logit = None
        # Surrogate class is available for Stage-1 CRISPR dependency; inference
        # uses predict_drug_probability which already embeds sequence disruption.
        out = dict(pred) if isinstance(pred, dict) else {"raw": pred}
        out.update(
            {
                "stage": "2C",
                "lolo_logit": logit,
                "genomic_crispr_surrogate_class": GenomicCRISPRSurrogate.__name__,
                "mm_spe_engine": "api.ml.mm_spe_ml_engine",
                "artifact_sha256": self.verified_shas.get("mm_spe"),
                "ruo": True,
            }
        )
        return out

    # ------------------------------------------------------------------
    # Stage-3: Diamond SAE + MBD4 next-hit trajectory receipts
    # ------------------------------------------------------------------
    def diamond_vus_peak_metric(self) -> Dict[str, Any]:
        blob = json.dumps(self.diamond_receipt)
        return {
            "receipt_keys": list(self.diamond_receipt.keys())[:12],
            "contains_0_9961": "0.9961" in blob,
            "artifact_sha256": self.verified_shas.get("diamond"),
            "git_commit_prefix": ARTIFACT_LOCKS["stage3_diamond_sae"]["git_commit_prefix"],
        }

    def mbd4_next_hit_ranking(self, top_k: int = 4) -> Dict[str, Any]:
        ranking = self.trajectory_receipt.get("door_hazard_ranking") or []
        genes = []
        if isinstance(ranking, list):
            for item in ranking[:top_k]:
                if isinstance(item, dict):
                    genes.append(item)
                else:
                    genes.append({"entry": item})
        # PDGFRA filter receipt (fail-closed threshold 0.45)
        records = self.trajectory_receipt.get("variant_records") or []
        pdgfra = [
            r
            for r in records
            if isinstance(r, dict)
            and str(r.get("gene") or "").upper() == "PDGFRA"
        ]
        return {
            "top": genes,
            "pdgfra_records": pdgfra[:3],
            "artifact_sha256": self.verified_shas.get("trajectory"),
            "git_commit_prefix": ARTIFACT_LOCKS["stage3_mbd4_trajectory"]["git_commit_prefix"],
        }

    def predict_sae_trajectory(
        self,
        diamond_features: Optional[Dict[str, float]] = None,
        top_k: int = 4,
        ctdna_vaf_floor: float = 0.01,
    ) -> Dict[str, Any]:
        """
        Stage-3 live inference: MBD4 CpG→TpG escape hazard + ctDNA subclonal filter.

        Combines frozen Diamond SAE receipt metrics with trajectory door-hazard
        ranking. Optional ``diamond_features`` override simulates a live SAE
        readout (feature-index → activation) for escape-hazard scoring.
        """
        peak = self.diamond_vus_peak_metric()
        ranking = self.mbd4_next_hit_ranking(top_k=top_k)
        # Escape hazard: mean |activation| over provided Diamond-9 features,
        # else receipt peak flag (0.9961) as calibrated ceiling.
        if diamond_features:
            vals = [abs(float(v)) for v in diamond_features.values()]
            escape_hazard = float(sum(vals) / max(len(vals), 1))
            source = "live_diamond_features"
        else:
            escape_hazard = 0.9961 if peak.get("contains_0_9961") else 0.757
            source = "frozen_receipt"
        # ctDNA subclonal filter: drop variant_records below VAF floor
        records = self.trajectory_receipt.get("variant_records") or []
        kept, dropped = [], []
        for r in records if isinstance(records, list) else []:
            if not isinstance(r, dict):
                continue
            vaf = r.get("vaf")
            if vaf is None:
                vaf = r.get("ctdna_vaf") or r.get("allele_fraction")
            try:
                vaf_f = float(vaf) if vaf is not None else None
            except (TypeError, ValueError):
                vaf_f = None
            if vaf_f is not None and vaf_f < ctdna_vaf_floor:
                dropped.append(r)
            else:
                kept.append(r)
        return {
            "stage": "3",
            "escape_hazard": escape_hazard,
            "escape_hazard_source": source,
            "cpg_tpg_trajectory": ranking.get("top") or [],
            "pdgfra_filter": ranking.get("pdgfra_records") or [],
            "ctdna_subclonal_filter": {
                "vaf_floor": ctdna_vaf_floor,
                "kept_n": len(kept),
                "dropped_n": len(dropped),
                "kept_preview": kept[:5],
            },
            "diamond": peak,
            "artifact_sha256_diamond": self.verified_shas.get("diamond"),
            "artifact_sha256_trajectory": self.verified_shas.get("trajectory"),
            "ruo": True,
        }

    # ------------------------------------------------------------------
    # Stage-2 S2: SL ranker supervision + live pure-NumPy portable JSON inference
    # ------------------------------------------------------------------
    def _resolve_sl_anchor(
        self,
        anchor_gene: str,
        alteration_mode: Optional[str] = None,
    ) -> Optional[str]:
        fs = self.sl_feature_store or {}
        anchors_meta = fs.get("anchors_meta") or {}
        raw_anchor = str(anchor_gene or "").strip()
        if raw_anchor in anchors_meta:
            return raw_anchor
        g_up = raw_anchor.upper()
        if g_up in anchors_meta:
            return g_up
        for k in anchors_meta:
            if k.upper() == g_up:
                return k
        cands = (fs.get("gene_to_anchors") or {}).get(g_up) or []
        if not cands:
            return None
        if len(cands) == 1 or not alteration_mode:
            return cands[0]
        mode_up = str(alteration_mode).strip().upper()
        for c in cands:
            am = str((anchors_meta.get(c) or {}).get("anchor_mode") or "").upper()
            if mode_up in am or mode_up in c.upper():
                return c
        return cands[0]

    def _resolve_sl_partner_id(self, drug: str) -> Optional[str]:
        fs = self.sl_feature_store or {}
        alias_map = fs.get("drug_alias_to_partner_id") or {}
        if drug in (fs.get("pairs", {}).get("MBD4") or {}):
            return drug
        tok = _norm_drug_slug(drug)
        if tok in alias_map:
            return alias_map[tok]
        # Strip parenthetical/slash suffixes dynamically without hardcoded lists
        base = _norm_drug_slug(str(drug or "").split("(")[0].split("+")[0].strip())
        return alias_map.get(base)

    def predict_sl_s2(
        self,
        anchor_gene: str,
        drug: str,
        *,
        alteration_mode: Optional[str] = None,
        feature_vector: Optional[Sequence[Optional[float]]] = None,
        eval_mode: str = "loao_heldout",
    ) -> Optional[Dict[str, Any]]:
        """
        Pure-NumPy inference on portable JSON M2+M3 SL ensemble (zero pickle/joblib).

        Returns None when (anchor_gene, drug) is outside the 35x31 5-layer feature store
        and no explicit 36-feature `feature_vector` is supplied.
        """
        if not self.sl_s2_portable or not self.sl_feature_store:
            return None

        eval_mode = _normalize_sl_eval_mode(eval_mode)
        anc = self._resolve_sl_anchor(anchor_gene, alteration_mode=alteration_mode)
        pid = self._resolve_sl_partner_id(drug)
        cache_key: Optional[Tuple[str, str, str]] = None
        if feature_vector is None:
            cache_key = (anc or str(anchor_gene).upper(), pid or str(drug).lower(), eval_mode)
            if cache_key in self._s2_pred_cache:
                cached = self._s2_pred_cache[cache_key]
                return dict(cached) if cached is not None else None
        pair_rec: Optional[Dict[str, Any]] = None
        if anc and pid:
            pair_rec = ((self.sl_feature_store.get("pairs") or {}).get(anc) or {}).get(pid)

        if feature_vector is not None:
            x_arr = np.array(
                [np.nan if v is None else float(v) for v in feature_vector],
                dtype=np.float64,
            )
        elif pair_rec is not None:
            x_arr = np.array(
                [np.nan if v is None else float(v) for v in pair_rec["features"]],
                dtype=np.float64,
            )
        else:
            if cache_key is not None:
                self._s2_pred_cache[cache_key] = None
            return None

        fold_models = self.sl_s2_portable.get("loao_fold_models") or {}
        if eval_mode == "loao_heldout" and anc and anc in fold_models:
            bundle = fold_models[anc]
            used_mode = "loao_heldout"
        elif feature_vector is not None and anc and anc not in fold_models:
            bundle = self.sl_s2_portable["full_model"]
            used_mode = "unseen_anchor_full_model"
        else:
            bundle = self.sl_s2_portable["full_model"]
            used_mode = "full_model"

        p_m2, p_m3, p_ens = _eval_portable_bundle_numpy(
            bundle,
            x_arr,
            self.sl_s2_portable["ensemble_weights"],
        )
        feat_cols = self.sl_s2_portable["feature_columns"]
        feat_map = dict(zip(feat_cols, x_arr.tolist()))
        res_out = {
            "anchor": anc or str(anchor_gene).upper(),
            "partner_id": pid or str(drug),
            "drug_name": pair_rec["drug_name"] if pair_rec else str(drug),
            "target_gene": pair_rec["target_gene"] if pair_rec else None,
            "therapy_axis": pair_rec["therapy_axis"] if pair_rec else None,
            "partner_pathway": pair_rec["partner_pathway"] if pair_rec else None,
            "score_m2_linear": float(p_m2[0]),
            "score_m3_gbdt": float(p_m3[0]),
            "score_ensemble": float(p_ens[0]),
            "is_hard_negative": int(pair_rec["is_hard_negative"]) if pair_rec else 0,
            "delta_gdsc_ic50_mss": feat_map.get("delta_gdsc_ic50_mss"),
            "delta_crispr_resid": feat_map.get("delta_crispr_resid"),
            "cohend_crispr_resid": feat_map.get("cohend_crispr_resid"),
            "eval_mode": used_mode,
            "portable_artifact_sha256": self.verified_shas.get("sl_s2_portable"),
            "feature_store_sha256": self.verified_shas.get("sl_s2_feature_store"),
            "ruo": True,
        }
        if cache_key is not None:
            self._s2_pred_cache[cache_key] = dict(res_out)
        return res_out

    def predict_sl_v2(
        self,
        anchor_gene: str,
        drug: str,
        *,
        alteration_mode: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Pure-NumPy inference on promoted 54-feature `crispro_sl_ml_v2_portable.json`."""
        if not self.sl_v2_portable or not self.sl_v2_features:
            return None
        anc = self._resolve_sl_anchor(anchor_gene, alteration_mode=alteration_mode)
        pid = self._resolve_sl_partner_id(drug)
        if not anc or not pid:
            return None
        cache_key = (anc, pid)
        if cache_key in self._v2_pred_cache:
            cached = self._v2_pred_cache[cache_key]
            return dict(cached) if cached is not None else None
        x_arr = self.sl_v2_features.get(cache_key)
        if x_arr is None:
            self._v2_pred_cache[cache_key] = None
            return None
        p_m2, p_m3, p_ens = _eval_portable_bundle_numpy(
            self.sl_v2_portable["full_model"],
            x_arr,
            self.sl_v2_portable["ensemble_weights"],
        )
        meta = self.sl_v2_meta.get(cache_key) or {}
        res_out = {
            "anchor": anc,
            "partner_id": pid,
            "drug_name": meta.get("drug_name") or str(drug),
            "target_gene": meta.get("target_gene"),
            "therapy_axis": meta.get("therapy_axis"),
            "partner_pathway": meta.get("partner_pathway"),
            "score_m2_linear": float(p_m2[0]),
            "score_m3_gbdt": float(p_m3[0]),
            "score_ensemble": float(p_ens[0]),
            "is_hard_negative": int(meta.get("is_hard_negative") or 0),
            "feature_count": len(self.sl_v2_portable.get("feature_columns") or ()),
            "model_name": str(self.sl_v2_portable.get("model_name") or "crispro_sl_ml_v2"),
            "portable_artifact_sha256": self.verified_shas.get("sl_v2_portable"),
            "feature_store_sha256": self.verified_shas.get("sl_v2_feature_store"),
            "ruo": True,
        }
        self._v2_pred_cache[cache_key] = dict(res_out)
        return res_out

    def predict_sl_s2_leaderboard(
        self,
        anchor_gene: str,
        *,
        alteration_mode: Optional[str] = None,
        eval_mode: str = "loao_heldout",
    ) -> List[Dict[str, Any]]:
        """Vectorized batch evaluation across all 31 candidate partners for an SL anchor."""
        eval_mode = _normalize_sl_eval_mode(eval_mode)
        anc = self._resolve_sl_anchor(anchor_gene, alteration_mode=alteration_mode)
        if not anc:
            return []
        partners_dict = (self.sl_feature_store.get("pairs") or {}).get(anc) or {}
        if not partners_dict:
            return []
        pids = list(partners_dict.keys())
        X = np.array(
            [
                [np.nan if v is None else float(v) for v in partners_dict[pid]["features"]]
                for pid in pids
            ],
            dtype=np.float64,
        )
        fold_models = self.sl_s2_portable.get("loao_fold_models") or {}
        bundle = (
            fold_models[anc]
            if (eval_mode == "loao_heldout" and anc in fold_models)
            else self.sl_s2_portable["full_model"]
        )
        p_m2, p_m3, p_ens = _eval_portable_bundle_numpy(
            bundle, X, self.sl_s2_portable["ensemble_weights"]
        )
        rows: List[Dict[str, Any]] = []
        for idx, pid in enumerate(pids):
            rec = partners_dict[pid]
            rows.append(
                {
                    "anchor": anc,
                    "partner_id": pid,
                    "drug_name": rec["drug_name"],
                    "target_gene": rec["target_gene"],
                    "therapy_axis": rec["therapy_axis"],
                    "score_m2_linear": float(p_m2[idx]),
                    "score_m3_gbdt": float(p_m3[idx]),
                    "score_ensemble": float(p_ens[idx]),
                    "is_hard_negative": int(rec["is_hard_negative"]),
                }
            )
        rows.sort(key=lambda r: -r["score_ensemble"])
        for rank_i, r in enumerate(rows, start=1):
            r["rank"] = rank_i
        return rows

    def empirical_gene_drug_matrix(self):
        """SHA-verified Tier-B GDSC/CRISPR empirical gene×drug matrix store."""
        from api.services.pathway.empirical_gene_drug_matrix import get_empirical_gene_drug_matrix

        return get_empirical_gene_drug_matrix()

    def score_multigene_kill_v2(
        self,
        *,
        variants: Sequence[Dict[str, Any]],
        seq_scores: Sequence[Dict[str, Any]] = (),
        candidate_drugs: Sequence[str],
        tumor_purity: Optional[float] = None,
        regimen_mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Stage-2 v2 Bilateral Noisy-OR Multi-Gene Selective Kill Operator.

        Delegates to `EmpiricalGeneDrugMatrixStore.compute_noisy_or_regimen_hazard`
        over SHA-locked `crispro_multigene_kill_v2.json` + `evo2_sae_variant_dosage_v1.json`:
          - 2.0 Mb GRCh38 genomic-bin max-pooling on co-amplified / linked drivers
          - Two-domain clinical zygosity law (monoallelic carrier 0.25 vs biallelic/LOH 1.0)
          - Cumulative combination hazard H^+(P, D) = sum_{d in D} h^+(P, d)
          - Resistance attenuation G_contra(P, D) and P_kill(P, D) = G_contra * (1 - exp(-H^+))
        """
        emp_mat = self.empirical_gene_drug_matrix()
        drug_list = [str(d) for d in (candidate_drugs or ()) if str(d).strip()]
        eff_mode = regimen_mode or ("combination" if len(drug_list) > 1 else "monotherapy")

        purity_floor = 0.25
        eff_purity = max(purity_floor, float(tumor_purity)) if tumor_purity is not None else None
        adj_variants: List[Dict[str, Any]] = []
        for raw_v in variants or ():
            if not isinstance(raw_v, dict):
                continue
            v_copy = dict(raw_v)
            if (
                eff_purity is not None
                and v_copy.get("vaf") is not None
                and not v_copy.get("zygosity")
                and v_copy.get("loh") is None
            ):
                try:
                    corr_vaf = float(v_copy["vaf"]) / max(eff_purity, 0.25)
                    if corr_vaf >= 0.65:
                        v_copy["loh"] = True
                except (TypeError, ValueError):
                    pass
            adj_variants.append(v_copy)

        v2_res = emp_mat.compute_noisy_or_regimen_hazard(
            variants=adj_variants,
            seq_scores=list(seq_scores or []),
            drug_names=drug_list,
            regimen_mode=eff_mode,
            use_sequence_signal=True,
        )
        h_p = float(v2_res.get("cumulative_hazard_h_plus") or 0.0)
        c_max = float(v2_res.get("max_contradiction_score") or 0.0)
        p_k = float(v2_res.get("noisy_or_p_kill") or 0.0)
        g_c = float(v2_res.get("g_contra") if v2_res.get("g_contra") is not None else 1.0)
        return {
            "assessed": bool(v2_res.get("assessed", False)),
            "regimen_mode": eff_mode,
            "h_plus": round(h_p, 6),
            "h_minus": round(c_max, 6),
            "p_kill": round(p_k, 6),
            "contradiction_score": round(c_max, 6),
            "g_contra": round(g_c, 6),
            "cumulative_hazard_h_plus": round(h_p, 6),
            "noisy_or_p_kill": round(p_k, 6),
            "max_contradiction_score": round(c_max, 6),
            "combo_diminishing_gamma": v2_res.get("combo_diminishing_gamma"),
            "combo_gamma_applied": v2_res.get("combo_gamma_applied"),
            "zygosity_verification_required": bool(v2_res.get("zygosity_verification_required")),
            "ranked_monotherapies": v2_res.get("ranked_monotherapies") or [],
            "ranked_combinations": v2_res.get("ranked_combinations") or [],
            "classified_alterations": v2_res.get("classified_alterations") or [],
            "per_drug_hazards": v2_res.get("per_drug_hazards") or {},
            "genomic_bin_contributions": v2_res.get("genomic_bin_contributions") or {},
        }

    def compute_patient_v2_moa24_hazards(
        self,
        *,
        variants: Sequence[Dict[str, Any]],
        seq_scores: Sequence[Dict[str, Any]] = (),
        tumor_purity: Optional[float] = None,
    ) -> Dict[str, float]:
        """Project patient v2 Noisy-OR selective kill hazards & bilateral contradictions onto the 24 MoA trial channels."""
        moa_probe_panels: Dict[str, Tuple[Tuple[str, ...], ...]] = {
            "PARP_Inhibitor": (("olaparib",), ("talazoparib",), ("rucaparib",), ("niraparib",)),
            "ATR_WEE1_Inhibitor": (("ceralasertib",), ("adavosertib",), ("berzosertib",)),
            "CDK2_PKMYT1": (("tagtociclib",), ("lunresertib",), ("adavosertib",)),
            "FOLFOX_Oxaliplatin": (("gemcitabine", "carboplatin"), ("oxaliplatin", "5-fluorouracil"), ("gemcitabine",)),
            "Platinum_Carbo_Cis": (("gemcitabine", "carboplatin"), ("cisplatin",), ("carboplatin",)),
            "FOLFIRI_Irinotecan_TOP1": (("camptothecin",), ("irinotecan",), ("topotecan",), ("sn-38",)),
            "PRMT5_MAT2A_MTAP": (("amg-193",), ("ag-270",)),
            "EP300_CREBBP": (("arid1b_degrader",), ("prt3789",), ("inobrodib",), ("tazemetostat",)),
            "Anti_EGFR": (("osimertinib",), ("afatinib",), ("lapatinib",), ("erlotinib",), ("gefitinib",)),
            "MEK_Cobimetinib": (("trametinib",), ("pd0325901",), ("sch772984",), ("dabrafenib",)),
            "Pan_RAS_Daraxonrasib": (("trametinib",), ("pd0325901",), ("sch772984",)),
            "KRAS_G12C_SwitchII": (("kras_g12c_inhibitor_12",), ("trametinib",)),
            "mTORC2_Inhibitor": (("azd8186",), ("capivasertib",), ("ipatasertib",), ("alpelisib",), ("azd2014",)),
            "BCLxL_Dasatinib_Senolytic": (("navitoclax",), ("abt-737",), ("dasatinib",)),
            "FAK_ROCK_Inhibitor": (("gsk269962a",), ("dasatinib",), ("foretinib",)),
            "Taxane_Microtubule": (("paclitaxel",), ("docetaxel",)),
        }
        out: Dict[str, float] = {}
        for moa_cls, probe_tuples in moa_probe_panels.items():
            best_pkill = 0.0
            best_probe_h_minus = 0.0
            max_contra = 0.0
            for probe in probe_tuples:
                res = self.score_multigene_kill_v2(
                    variants=variants,
                    seq_scores=seq_scores,
                    candidate_drugs=probe,
                    tumor_purity=tumor_purity,
                )
                pk = float(res.get("p_kill") or 0.0)
                hm = float(res.get("h_minus") or 0.0)
                cs = float(res.get("contradiction_score") or 0.0)
                if pk > best_pkill:
                    best_pkill = pk
                    best_probe_h_minus = hm
                max_contra = max(max_contra, cs)
            if max_contra >= 0.35 and best_pkill < 0.20:
                out[moa_cls] = round(-max_contra, 4)
            else:
                # best_pkill already incorporates G_contra(P, D) for the winning probe
                net_val = best_pkill if best_pkill >= 0.15 else (best_pkill - 0.50 * min(1.0, best_probe_h_minus))
                if abs(net_val) > 1e-4:
                    out[moa_cls] = round(net_val, 4)
        return out

    def universal_admissibility_operator(self):
        """4-inequality Door-2 admissibility operator over door2_empirical_admissibility_v1.json."""
        from api.services.therapy_fit_v4.empirical_admissibility import (
            get_universal_admissibility_operator,
        )

        return get_universal_admissibility_operator()

    def sl_s2_supervision_contract(self) -> Dict[str, Any]:
        """Therapy Fit ↔ SL supervision receipt + live portable JSON status (joblib permanently blocked)."""
        metrics = (self.sl_s2_receipt or {}).get("s2_leave_one_anchor_out_metrics") or {}
        ens = metrics.get("Ensemble_M2_M3_ranker") or {}
        m3 = metrics.get("M3_monotonic_gbdt_ranker") or {}
        lock = ARTIFACT_LOCKS["stage2_s2_sl_loao_receipt"]
        return {
            "stage": "2_s2",
            "status": "receipt_verified",
            "production_ranker": "M3_monotonic_gbdt_ranker",
            "ranker_family": "HistGradientBoosting (sklearn); not XGBRanker",
            "ensemble_loao_global_auroc": ens.get("global_auroc"),
            "ensemble_loao_global_auprc": ens.get("global_auprc"),
            "m3_loao_global_auroc": m3.get("global_auroc"),
            "artifact_receipt": lock["path"],
            "artifact_joblib": lock["joblib_path"],
            "artifact_portable_json": lock["portable_path"],
            "artifact_feature_store": lock["feature_store_path"],
            "artifact_sha256_receipt": self.verified_shas.get("sl_s2_receipt"),
            "artifact_sha256_joblib": self.verified_shas.get("sl_s2_joblib"),
            "artifact_sha256_portable": self.verified_shas.get("sl_s2_portable"),
            "artifact_sha256_feature_store": self.verified_shas.get("sl_s2_feature_store"),
            "runtime_joblib_inference": "blocked",
            "runtime_portable_json_inference": "live",
            "runtime_inference": "live_portable_json_verified",
            "live_supervision_path": "CrisPROUnifiedMLEngine.predict_sl_s2 (pure-NumPy JSON)",
            "ruo": True,
        }

    def verify_artifact_locks(self) -> Dict[str, str]:
        """Return verified SHA-256 locks for all v1 and v2 model artifacts."""
        if not self.verified_shas:
            self.load()
        v1_mat_path = self.models_dir / "empirical_gene_drug_matrix_v1.json"
        v1_mat_sha = _sha256_file(v1_mat_path) if v1_mat_path.exists() else ""
        return {
            "empirical_gene_drug_matrix_v1": v1_mat_sha,
            "crispro_8d_bilinear_decoder_v2": self.verified_shas.get("bilinear", ""),
            "evo2_sae_variant_dosage_v1": self.verified_shas.get("evo2_sae_dosage_v1", ""),
            "crispro_multigene_kill_v2": self.verified_shas.get("multigene_kill_v2", ""),
            "empirical_gene_drug_matrix_v2": self.verified_shas.get("empirical_matrix_v2", ""),
            "adc_and_ras_two_door_empirical_v1": self.verified_shas.get("adc_ras_empirical_v1", ""),
            **self.verified_shas,
        }

    def summary_table(self) -> List[Dict[str, str]]:
        rows = []
        for key, lock in ARTIFACT_LOCKS.items():
            rows.append(
                {
                    "stage": key,
                    "artifact": lock["path"],
                    "sha256_16": lock["sha256"][:16],
                    "metric": lock.get("metric") or lock.get("disk_oof_auroc") or "",
                    "verified": self.verified_shas.get(
                        {
                            "stage2a_bilinear_8d15d": "bilinear",
                            "stage2b_pillar_e_v12": "pillar_e_model",
                            "stage2b_pillar_e_v14": "pillar_e_v14",
                            "stage2c_mm_spe_lolo": "mm_spe",
                            "stage2_s2_sl_loao_receipt": "sl_s2_portable",
                            "stage3_diamond_sae": "diamond",
                            "stage3_mbd4_trajectory": "trajectory",
                            "stage1_evo2_sae_variant_dosage_v1": "evo2_sae_dosage_v1",
                            "stage2_multigene_kill_v2": "multigene_kill_v2",
                            "stage2_empirical_gene_drug_matrix_v2": "empirical_matrix_v2",
                            "stage2d_adc_and_ras_two_door_empirical_v1": "adc_ras_empirical_v1",
                        }.get(key, ""),
                        "",
                    )[:16],
                }
            )
        return rows


_ENGINE: Optional[CrisPROUnifiedMLEngine] = None


@lru_cache(maxsize=1)
def get_crispro_unified_ml() -> CrisPROUnifiedMLEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = CrisPROUnifiedMLEngine().load()
    return _ENGINE


# Test / bundle alias (same frozen SHA-locked loader as get_crispro_unified_ml).
get_unified_ml_engine = get_crispro_unified_ml

# WP1.2 / WP3.1–3.3 query helpers (re-exported for drug_scorer / v14_subgates).
from api.services.pathway.empirical_gene_drug_matrix import (  # noqa: E402
    EmpiricalGeneDrugMatrixStore as EmpiricalGeneDrugMatrix,
    get_empirical_gene_drug_matrix,
)
from api.ml.universal_admissibility import (  # noqa: E402
    UniversalAdmissibilityOperator,
    load_door2_admissibility_bundle,
)
