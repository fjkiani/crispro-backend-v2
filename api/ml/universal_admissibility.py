"""Universal Empirical 4-Inequality Admissibility Operator (Door 2) (RUO).

Evaluates compound admissibility across non-proliferative / hibernating ovarian cancer
purely via quantitative biological, pharmacokinetic, and pharmacological coupling
inequalities — ZERO drug-name allowlists, blocklists, or gene-name string branches.

Four Mandatory Inequalities for Door 2 Authorization:
  I1 (Target Ovarian Lineage Presence):
     lead_target_ov_median_tpm >= min_target_ov_median_tpm
     AND lead_target_ov_chronos_p25 <= max_target_ov_chronos_p25
  I2 (Pharmacokinetic / Screening Exposure Feasibility):
     gdsc_exposure_ratio_p75 >= min_gdsc_exposure_ratio_p75
     (or, for non-GDSC multi-point curves, n_ovarian_donors >= min_ovarian_donors
      AND ovarian_response_iqr >= min_non_gdsc_response_iqr)
  I3 (Orthogonal Non-Proliferative Selectivity & Multi-Assay Concordance):
     max(rho_S_sen, rho_H_clean) >= min_hibernation_or_senescence_rho
     AND rho_P106_proliferation <= max_proliferation_p106_rho
     AND (max(rho_S_sen, rho_H_clean) - rho_P106_proliferation) >= min_orthogonal_margin_over_p106
     AND NOT assay_discordant
  I4 (Direct Target Pharmacological Coupling):
     target_pharmacological_coupling_rho >= min_target_pharmacological_coupling_rho
     OR lead_target_crispr_hibernation_rho <= max_target_crispr_hibernation_rho
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple


EXPECTED_DOOR2_CANONICAL_SHA256 = (
    "76b8091f4baa8e94ed200615f36246ade4f344d7c5eed8e68779d1a62a3bbfe3"
)

_API_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE_PATH = (
    _API_ROOT / "resources" / "models" / "door2_empirical_admissibility_v1.json"
)


def normalize_compound_token(raw_name: str) -> str:
    """Deterministic alphanumeric compound token normalization."""
    s = str(raw_name or "").strip().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


@lru_cache(maxsize=2)
def load_door2_admissibility_bundle(path: Optional[str] = None) -> Dict[str, Any]:
    """Load and SHA-verify door2_empirical_admissibility_v1.json."""
    p = Path(path) if path else DEFAULT_BUNDLE_PATH
    raw_bytes = p.read_bytes()
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    payload = json.loads(raw_bytes.decode("utf-8"))
    declared = str(payload.get("canonical_payload_sha256") or "")
    verify_copy = {k: v for k, v in payload.items() if k != "canonical_payload_sha256"}
    computed = hashlib.sha256(
        json.dumps(verify_copy, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if computed != declared or computed != EXPECTED_DOOR2_CANONICAL_SHA256:
        raise RuntimeError(
            f"door2 admissibility canonical sha mismatch for {p}: "
            f"computed={computed}, declared={declared}, expected={EXPECTED_DOOR2_CANONICAL_SHA256}"
        )
    payload.setdefault("provenance", {})["raw_file_sha256"] = raw_sha
    return payload


@dataclass(frozen=True)
class AdmissibilityVerdict:
    """Quantitative 4-inequality admissibility evaluation for a single compound."""

    drug_query: str
    canonical_drug: str
    norm_key: str
    verdict: str
    admissible_door2: bool
    quarantined_assay_discordant: bool
    inequalities: Dict[str, bool]
    failed_gates: Tuple[str, ...]
    metrics: Dict[str, Any]
    targets: Tuple[str, ...]
    confidence_cap: Optional[float]
    badges: Tuple[str, ...]
    rationale: str = ""
    artifact_sha256: str = EXPECTED_DOOR2_CANONICAL_SHA256

    def to_dict(self) -> Dict[str, Any]:
        return {
            "drug_query": self.drug_query,
            "canonical_drug": self.canonical_drug,
            "norm_key": self.norm_key,
            "verdict": self.verdict,
            "admissible_door2": self.admissible_door2,
            "quarantined_assay_discordant": self.quarantined_assay_discordant,
            "inequalities": dict(self.inequalities),
            "failed_gates": list(self.failed_gates),
            "metrics": dict(self.metrics),
            "targets": list(self.targets),
            "confidence_cap": self.confidence_cap,
            "badges": list(self.badges),
            "rationale": self.rationale,
            "artifact_sha256": self.artifact_sha256,
        }


class UniversalAdmissibilityOperator:
    """SHA-locked universal 4-inequality admissibility evaluator."""

    def __init__(self, payload: Mapping[str, Any], raw_file_sha256: str) -> None:
        self._thresholds: Dict[str, float] = {
            str(k): float(v) for k, v in dict(payload["thresholds"]).items()
        }
        self._alias_index: Dict[str, str] = {
            str(k): str(v) for k, v in dict(payload["alias_index"]).items()
        }
        self._compounds: Dict[str, Dict[str, Any]] = dict(payload["compounds"])
        self._benchmark_drugs: Dict[str, Dict[str, Any]] = dict(payload.get("drugs") or {})
        self.canonical_payload_sha256: str = str(payload["canonical_payload_sha256"])
        self.raw_file_sha256: str = raw_file_sha256
        self.summary: Dict[str, Any] = dict(payload.get("summary") or {})

    @property
    def thresholds(self) -> Dict[str, float]:
        return dict(self._thresholds)

    def summary_counts(self) -> Dict[str, Any]:
        """Return empirical admissibility summary counts from the SHA-locked artifact."""
        return dict(self.summary)

    def resolve_norm_key(self, compound_name: str) -> Optional[str]:
        tok = normalize_compound_token(compound_name)
        if not tok:
            return None
        if tok in self._alias_index:
            return self._alias_index[tok]
        if tok in self._compounds:
            return tok
        m = re.match(r"^([^(]+)\(([^)]+)\)$", str(compound_name or "").strip())
        if m:
            for part in (m.group(1), m.group(2)):
                pt = normalize_compound_token(part)
                if pt in self._alias_index:
                    return self._alias_index[pt]
                if pt in self._compounds:
                    return pt
        return None

    def evaluate_from_metrics(
        self,
        *,
        drug_query: str,
        canonical_drug: str,
        norm_key: str,
        metrics: Mapping[str, Any],
        targets: Tuple[str, ...] = (),
    ) -> AdmissibilityVerdict:
        """Evaluate the 4 universal inequalities directly from quantitative metrics."""
        thr = self._thresholds
        tpm = float(metrics.get("lead_target_ov_median_tpm") or 0.0)
        cp25 = float(metrics.get("lead_target_ov_chronos_p25") or 0.0)
        i1 = bool(
            tpm >= thr["min_target_ov_median_tpm"]
            and cp25 <= thr["max_target_ov_chronos_p25"]
        )

        gdsc_p75 = metrics.get("gdsc_exposure_ratio_p75")
        n_donors = int(metrics.get("n_ovarian_donors") or 0)
        resp_iqr = float(metrics.get("ovarian_response_iqr") or 0.0)
        if gdsc_p75 is not None:
            i2 = bool(float(gdsc_p75) >= thr["min_gdsc_exposure_ratio_p75"])
        else:
            i2 = bool(
                n_donors >= thr["min_ovarian_donors"]
                and resp_iqr >= thr["min_non_gdsc_response_iqr"]
            )

        rho_s = float(metrics.get("rho_S_sen") or 0.0)
        rho_h = float(metrics.get("rho_H_clean") or 0.0)
        rho_p = float(metrics.get("rho_P106_proliferation") or 0.0)
        assay_disc = bool(metrics.get("assay_discordant") or False)
        best_sh = max(rho_s, rho_h)
        margin = best_sh - rho_p
        i3 = bool(
            best_sh >= thr["min_hibernation_or_senescence_rho"]
            and rho_p <= thr["max_proliferation_p106_rho"]
            and margin >= thr["min_orthogonal_margin_over_p106"]
            and not assay_disc
        )

        coup_rho = float(metrics.get("target_pharmacological_coupling_rho") or 0.0)
        crispr_hib_rho = float(metrics.get("lead_target_crispr_hibernation_rho") or 0.0)
        i4 = bool(
            coup_rho >= thr["min_target_pharmacological_coupling_rho"]
            or crispr_hib_rho <= thr["max_target_crispr_hibernation_rho"]
        )

        failed: List[str] = []
        if not i1:
            failed.append("I1_TARGET_OVARIAN_PRESENCE")
        if not i2:
            failed.append("I2_PK_EXPOSURE_FEASIBILITY")
        if assay_disc:
            failed.append("I3_ASSAY_DISCORDANCE")
        elif not i3:
            failed.append("I3_ORTHOGONAL_NON_PROLIFERATIVE_SELECTIVITY")
        if not i4:
            failed.append("I4_TARGET_PHARMACOLOGICAL_COUPLING")

        if assay_disc:
            verdict = "QUARANTINE_ASSAY_DISCORDANT"
            admissible = False
            conf_cap: Optional[float] = 0.25
            badges = ("Door2-Quarantined-Assay-Discordant",)
        elif i1 and i2 and i3 and i4:
            verdict = "AUTHORIZED_DOOR2"
            admissible = True
            conf_cap = None
            badges = ("Door2-Empirically-Admissible",)
        else:
            verdict = "REJECTED_INADMISSIBLE"
            admissible = False
            conf_cap = 0.20
            badges = ("Door2-Rejected-Inadmissible",)

        ineq_map = {
            "I1_target_ovarian_presence": i1,
            "I2_pk_exposure_feasibility": i2,
            "I3_orthogonal_selectivity": i3,
            "I4_target_coupling": i4,
        }
        rationale = (
            f"UniversalAdmissibility[{verdict}]: "
            f"TPM={tpm:.2f}, Chronos_p25={cp25:.3f}, "
            f"max(rho_S,rho_H)={best_sh:+.3f}, rho_P106={rho_p:+.3f}, "
            f"coupling_rho={coup_rho:+.3f}, failed={failed or 'none'}"
        )
        return AdmissibilityVerdict(
            drug_query=str(drug_query),
            canonical_drug=str(canonical_drug),
            norm_key=str(norm_key),
            verdict=verdict,
            admissible_door2=admissible,
            quarantined_assay_discordant=assay_disc,
            inequalities=ineq_map,
            failed_gates=tuple(failed),
            metrics=dict(metrics),
            targets=tuple(targets),
            confidence_cap=conf_cap,
            badges=badges,
            rationale=rationale,
            artifact_sha256=self.canonical_payload_sha256,
        )

    def evaluate_compound(self, compound_name: str) -> AdmissibilityVerdict:
        """Evaluate any compound by name against the precomputed 1,845-compound empirical tensor."""
        nk = self.resolve_norm_key(compound_name)
        if nk is None or nk not in self._compounds:
            tok = normalize_compound_token(compound_name) or "unscreened"
            return AdmissibilityVerdict(
                drug_query=str(compound_name),
                canonical_drug=str(compound_name).strip().lower(),
                norm_key=tok,
                verdict="UNSCREENED_NO_EMPIRICAL_DATA",
                admissible_door2=False,
                quarantined_assay_discordant=False,
                inequalities={
                    "I1_target_ovarian_presence": False,
                    "I2_pk_exposure_feasibility": False,
                    "I3_orthogonal_selectivity": False,
                    "I4_target_coupling": False,
                },
                failed_gates=("UNSCREENED_COMPOUND",),
                metrics={},
                targets=(),
                confidence_cap=0.35,
                badges=("Door2-Unscreened-Compound",),
                rationale=f"UniversalAdmissibility[UNSCREENED]: '{compound_name}' absent from 1,845-compound empirical screen.",
                artifact_sha256=self.canonical_payload_sha256,
            )

        rec = self._compounds[nk]
        metrics_merged = dict(rec.get("metrics") or {})
        metrics_merged["n_ovarian_donors"] = int(rec.get("n_ovarian_donors") or 0)
        return self.evaluate_from_metrics(
            drug_query=str(compound_name),
            canonical_drug=str(rec.get("canonical_drug") or nk),
            norm_key=nk,
            metrics=metrics_merged,
            targets=tuple(str(t) for t in (rec.get("targets") or ())),
        )

    def authorized_compounds(self) -> List[str]:
        """Return sorted canonical slugs of all compounds passing all 4 inequalities."""
        out = [
            str(rec["canonical_drug"])
            for rec in self._compounds.values()
            if rec.get("verdict") == "AUTHORIZED_DOOR2"
        ]
        return sorted(out)

    def quarantined_compounds(self) -> List[str]:
        """Return sorted canonical slugs of assay-discordant quarantined compounds."""
        out = [
            str(rec["canonical_drug"])
            for rec in self._compounds.values()
            if rec.get("verdict") == "QUARANTINE_ASSAY_DISCORDANT"
        ]
        return sorted(out)

    def inadmissible_benchmark_records(self) -> List[Dict[str, Any]]:
        """Return structured Door-2 inadmissibility records evaluated purely via I1-I4 + SHA-locked audit receipts."""
        catalog_audit: Dict[str, Dict[str, Any]] = {}
        cat_path = DEFAULT_BUNDLE_PATH.parent / "therapy_fit_v4_clinical_gate_catalog_v1.json"
        if cat_path.exists():
            cat_payload = json.loads(cat_path.read_text(encoding="utf-8"))
            catalog_audit = dict(cat_payload.get("benchmark_quarantine_audit") or {})
        records: List[Dict[str, Any]] = []
        for comp_key in sorted(self._benchmark_drugs.keys()):
            if comp_key.startswith("__"):
                continue
            verdict_obj = self.evaluate_compound(comp_key)
            if verdict_obj.admissible_door2:
                continue
            pretty = comp_key.replace("_", "-")
            disp_name = pretty.upper() if "-" in pretty and len(pretty) <= 8 else pretty.capitalize()
            rec: Dict[str, Any] = {
                "drug_name": disp_name,
                "canonical_key": comp_key,
                "admissible": bool(verdict_obj.admissible_door2),
                "status": verdict_obj.verdict,
                "failed_gates": list(verdict_obj.failed_gates),
                "n_ovarian_donors": verdict_obj.metrics.get("n_ovarian_donors"),
                "rho_H_clean": verdict_obj.metrics.get("rho_H_clean"),
                "rho_S_sen": verdict_obj.metrics.get("rho_S_sen"),
                "reason": f"BLACKLISTED_DOOR_2 ({verdict_obj.verdict}): {verdict_obj.rationale}",
            }
            if comp_key in catalog_audit:
                rec.update(catalog_audit[comp_key])
            records.append(rec)
        return records


@dataclass(frozen=True)
class StatisticalAdmissibilityVerdict:
    """Quantitative 4-inequality statistical admissibility verdict (zero hardcoded slug sets)."""

    drug_query: str
    norm_key: str
    verdict: str
    statistically_admissible: bool
    rationale: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "drug_query": self.drug_query,
            "norm_key": self.norm_key,
            "verdict": self.verdict,
            "statistically_admissible": self.statistically_admissible,
            "rationale": self.rationale,
        }


class StatisticalAdmissibilityOperator:
    """Evaluates compound statistical admissibility purely via the 4-inequality empirical operator."""

    RULE_VERSION = "universal_4inequality_v1"

    def resolve_norm_key(self, drug_query: str) -> Optional[str]:
        return get_universal_admissibility_operator().resolve_norm_key(drug_query)

    def evaluate_compound(self, drug_query: str) -> StatisticalAdmissibilityVerdict:
        u = get_universal_admissibility_operator().evaluate_compound(drug_query)
        if u.admissible_door2:
            return StatisticalAdmissibilityVerdict(
                drug_query=str(drug_query),
                norm_key=u.norm_key,
                verdict="STATISTICAL_ADMISSIBLE",
                statistically_admissible=True,
                rationale=u.rationale,
            )
        if u.verdict == "UNSCREENED_NO_EMPIRICAL_DATA":
            return StatisticalAdmissibilityVerdict(
                drug_query=str(drug_query),
                norm_key=u.norm_key,
                verdict="STATISTICAL_UNSCREENED",
                statistically_admissible=False,
                rationale=u.rationale,
            )
        return StatisticalAdmissibilityVerdict(
            drug_query=str(drug_query),
            norm_key=u.norm_key,
            verdict="STATISTICAL_QUARANTINED",
            statistically_admissible=False,
            rationale=u.rationale,
        )


@lru_cache(maxsize=1)
def get_statistical_admissibility_operator() -> StatisticalAdmissibilityOperator:
    return StatisticalAdmissibilityOperator()


@lru_cache(maxsize=1)
def get_universal_admissibility_operator(
    artifact_path: Optional[str] = None,
) -> UniversalAdmissibilityOperator:
    """Load and SHA-verify door2_empirical_admissibility_v1.json once per process."""
    payload = load_door2_admissibility_bundle(artifact_path)
    raw_sha = str((payload.get("provenance") or {}).get("raw_file_sha256") or "")
    return UniversalAdmissibilityOperator(payload=payload, raw_file_sha256=raw_sha)


__all__ = [
    "AdmissibilityVerdict",
    "DEFAULT_BUNDLE_PATH",
    "EXPECTED_DOOR2_CANONICAL_SHA256",
    "StatisticalAdmissibilityOperator",
    "StatisticalAdmissibilityVerdict",
    "UniversalAdmissibilityOperator",
    "get_statistical_admissibility_operator",
    "get_universal_admissibility_operator",
    "load_door2_admissibility_bundle",
    "normalize_compound_token",
]
