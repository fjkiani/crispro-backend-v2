"""Executable evidence gates, artifact reproducibility, and the deferred audit script.

Three things are asserted here:

1. **Gates are enforceable, not decorative.** All six exist with the right states, and
   none of them can switch off a shadow integration - a gate constrains what may be
   *claimed*, never whether telemetry is computed.
2. **Committed artifacts are reproducible.** ``build_artifacts.py --check`` and
   ``build_correction_notice.py --check`` must exit 0, so a hand-edited artifact is a CI
   failure rather than a silent divergence from its source receipts.
3. **The deferred audit is genuinely runnable and currently refuses.**
   ``selection_audit_track_b.py`` exits 3 (BLOCKED_SOURCE_COHORTS_UNAVAILABLE) today and
   will produce a real verdict the moment the five cohorts are restored.

RESEARCH USE ONLY.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

from api.services.resistance_prophet.research import gates as gates_mod
from api.services.resistance_prophet.research import track_b_v3
from api.services.resistance_prophet.research.gates import GateState

RESEARCH_DIR = pathlib.Path(__file__).resolve().parents[1]
REPO_ROOT = pathlib.Path(__file__).resolve().parents[5]
ARTIFACT_DIR = RESEARCH_DIR / "artifacts"
MANIFEST = RESEARCH_DIR / "manifests" / "track_b_cohorts.json"

EXPECTED_GATES = {
    "TRACK_B_REPRODUCTION_BLOCKED_SOURCE_COHORTS_UNAVAILABLE": (GateState.BLOCKED, "track_b_v3"),
    "TRACK_B_SELECTION_AUDIT_PENDING": (GateState.PENDING, "track_b_v3"),
    "TRACK_B_CALIBRATION_FAILED": (GateState.FAILED, "track_b_v3"),
    "S3_BAM_SCORING_NOT_IMPLEMENTED": (GateState.NOT_IMPLEMENTED, "s3"),
    "S3_EXTERNAL_VALIDATION_PENDING": (GateState.PENDING, "s3"),
    "S3_TRACK_B_INCREMENTAL_VALIDATION_BLOCKED_NO_OVERLAP_COHORT": (GateState.BLOCKED, "combined"),
}


def _run(script: str, *args: str):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    return subprocess.run(
        [sys.executable, str(RESEARCH_DIR / script), *args],
        capture_output=True, text=True, env=env, cwd=str(REPO_ROOT), timeout=300,
    )


# ======================================================================================
# Gate registry
# ======================================================================================

def test_all_six_mandated_gates_exist():
    assert set(gates_mod.GATES_BY_ID) == set(EXPECTED_GATES)
    assert len(gates_mod.GATES) == 6


@pytest.mark.parametrize("gate_id,expected", sorted(EXPECTED_GATES.items()))
def test_gate_state_and_scope(gate_id, expected):
    g = gates_mod.GATES_BY_ID[gate_id]
    assert (g.state, g.scope) == expected


@pytest.mark.parametrize("gate_id", sorted(EXPECTED_GATES))
def test_every_gate_says_what_it_blocks_and_how_to_unblock(gate_id):
    g = gates_mod.GATES_BY_ID[gate_id]
    assert g.blocks_claim.strip()
    assert g.unblock_requires.strip()


@pytest.mark.parametrize("gate_id", sorted(EXPECTED_GATES))
def test_no_gate_disables_the_shadow_integration(gate_id):
    assert gates_mod.GATES_BY_ID[gate_id].disables_shadow is False


def test_shadow_disabling_invariant_holds():
    gates_mod.assert_gates_do_not_disable_shadow()
    assert gates_mod.gate_report()["any_disables_shadow"] is False


def test_gate_report_shape_and_scope_filter():
    full = gates_mod.gate_report()
    assert full["schema_version"] == "resistance_prophet.research.gates.v1"
    assert full["n_gates"] == 6 == len(full["gates"])
    assert {g["gate_id"] for g in full["gates"]} == set(EXPECTED_GATES)

    assert gates_mod.gate_report("track_b_v3")["n_gates"] == 3
    assert gates_mod.gate_report("s3")["n_gates"] == 2
    assert gates_mod.gate_report("combined")["n_gates"] == 1
    assert gates_mod.gate_report("nonexistent")["n_gates"] == 0


def test_gate_report_is_json_serializable():
    json.dumps(gates_mod.gate_report())


def test_gates_are_immutable():
    g = gates_mod.GATES[0]
    with pytest.raises(Exception):
        g.state = GateState.PASSED  # type: ignore[misc]


def test_the_shadow_invariant_is_actually_checked_not_just_true_today():
    """Mutation: a gate that claims to disable shadow must be caught."""
    from dataclasses import replace

    original = list(gates_mod.GATES)
    gates_mod.GATES = original + [
        replace(original[0], gate_id="ROGUE_GATE", disables_shadow=True)
    ]
    try:
        with pytest.raises(AssertionError, match="must not disable shadow"):
            gates_mod.assert_gates_do_not_disable_shadow()
        assert gates_mod.gate_report()["any_disables_shadow"] is True
    finally:
        gates_mod.GATES = original
    gates_mod.assert_gates_do_not_disable_shadow()


def test_no_gate_is_marked_passed():
    """Every gate here encodes missing evidence. A PASSED gate would be a claim."""
    assert all(g.state != GateState.PASSED for g in gates_mod.GATES)


# ======================================================================================
# Artifact reproducibility
# ======================================================================================

def test_committed_artifacts_match_their_source_receipts():
    r = _run("build_artifacts.py", "--check")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "DRIFT" not in r.stdout
    assert r.stdout.count("OK") == 2


def test_correction_notice_matches_its_sources_and_records_four_sites():
    r = _run("build_correction_notice.py", "--check")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "DRIFT" not in r.stdout
    assert "sites=4" in r.stdout


def test_builders_require_an_explicit_mode():
    """No accidental writes: --write and --check are mutually exclusive and required."""
    for script in ("build_artifacts.py", "build_correction_notice.py"):
        assert _run(script).returncode != 0, script
        assert _run(script, "--write", "--check").returncode != 0, script


def test_artifact_payload_checksums_are_pinned():
    tb = json.loads((ARTIFACT_DIR / "track_b_v3_evidence.json").read_text())
    assert tb["payload_sha256"] == (
        "0f5b878e1eb55e0157df4fa14d79d0318334cf48a1b51e97fdf73f2e95b14226"
    )
    s3 = json.loads((ARTIFACT_DIR / "s3_resistance_frozen.json").read_text())
    assert s3["payload_sha256"] == (
        "86644dfa209132ec39c0c4fbfdcbfd4289a91b8faaaee404e9ab2ec29cb3ff65"
    )


def test_correction_notice_records_every_claim_site_with_provenance():
    doc = json.loads((ARTIFACT_DIR / "track_b_calibration_correction_notice.json").read_text())
    payload = doc["payload"]
    assert payload["n_claim_sites"] == 4
    assert payload["superseded_claim"] == "CALIBRATED_RUO"
    assert payload["corrected_evidence_grade"] == (
        "DISCRIMINATION_VALIDATED_RUO__CALIBRATION_FAILED"
    )
    sites = payload["claim_sites"]
    assert len(sites) == 4
    for site in sites:
        assert site["path"]
        assert len(site["file_sha256"]) == 64
        assert site["line"] > 0
        assert site["excerpt"]
        assert site["action_required"]
        assert site["editable_in_this_repo"] is False, (
            "sealed publication artifacts must not be edited in place"
        )
    # Two receipts and two figures, each mirrored across the two publication trees.
    assert sum(1 for site in sites if site["path"].endswith(".json")) == 2
    assert sum(1 for site in sites if site["path"].endswith(".svg")) == 2
    assert {site["repo"] for site in sites} == {"crispro_ms", "crispro_inspect"}
    # The receipt hit is inside the Track B block, not Track A or the v2 comparator.
    receipts = [site for site in sites if site["kind"] == "receipt_json"]
    assert len(receipts) == 2
    for site in receipts:
        assert site["enclosing_block"] == "track_B_parsimonious_resistance_classifier"


def test_correction_notice_preserves_the_measured_evidence_verbatim():
    doc = json.loads((ARTIFACT_DIR / "track_b_calibration_correction_notice.json").read_text())
    ev = doc["payload"]["preserved_measured_evidence"]
    assert ev["oof_auc"] == 0.6438038705480565
    assert ev["oof_auc_ci95"] == [0.5577603325504418, 0.7206930708061199]
    assert ev["permutation_p"] == 0.004975124378109453
    assert ev["brier"] == 0.22715163413648767
    assert ev["n_events"] == 52
    assert ev["n_total_inferred"] == 518
    assert ev["prevalence"] == 0.10038610038610038
    assert ev["brier_prevalence_only"] == 0.09030873123537216
    assert ev["brier_ratio_model_over_baseline"] == 2.515278766838846
    assert ev["feature_selection_audit"] == "PENDING_SOURCE_COHORTS"


def test_correction_notice_names_the_in_repo_enforcement_path():
    """A superseding note is only credible if code enforces it here."""
    doc = json.loads((ARTIFACT_DIR / "track_b_calibration_correction_notice.json").read_text())
    enforcement = json.dumps(doc["payload"]["in_repo_enforcement"])
    assert "evidence.py" in enforcement or "assign_evidence_grade" in enforcement


def test_artifact_loader_rejects_a_tampered_committed_artifact(tmp_path):
    """The pinned checksums above are load-time enforced, not documentation."""
    doc = json.loads((ARTIFACT_DIR / "track_b_v3_evidence.json").read_text())
    doc["payload"]["published_evidence"]["oof_auc"] = 0.99
    p = tmp_path / "tampered.json"
    p.write_text(json.dumps(doc))
    with pytest.raises(track_b_v3.ArtifactError, match="checksum"):
        track_b_v3.load_artifact(p)


# ======================================================================================
# Deferred selection audit
# ======================================================================================

def test_selection_audit_is_committed_and_executable():
    script = RESEARCH_DIR / "selection_audit_track_b.py"
    assert script.exists()
    assert "AUDIT_VERSION" in script.read_text()


def test_selection_audit_refuses_today_with_the_blocked_exit_code():
    r = _run("selection_audit_track_b.py")
    assert r.returncode == 3, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["status"] == "BLOCKED_SOURCE_COHORTS_UNAVAILABLE"
    assert out["exit_code"] == 3
    assert out["gate_id"] == "TRACK_B_REPRODUCTION_BLOCKED_SOURCE_COHORTS_UNAVAILABLE"
    assert len(out["missing_cohorts"]) == 5
    assert all(c["reason"] == "no_data_root_supplied" for c in out["missing_cohorts"])
    assert out["resolved_cohorts"] == []
    # No number of any kind is produced on the blocked path.
    for forbidden in ("auroc", "optimism", "verdict"):
        assert forbidden not in out, forbidden


def test_selection_audit_reports_missing_files_when_a_root_is_supplied(tmp_path):
    r = _run("selection_audit_track_b.py", "--data-root", str(tmp_path))
    assert r.returncode == 3, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["status"] == "BLOCKED_SOURCE_COHORTS_UNAVAILABLE"
    assert all(c["reason"] == "file_not_found" for c in out["missing_cohorts"])


def test_selection_audit_thresholds_are_not_overridable_from_the_command_line():
    """A refusal threshold you can pass on the CLI is not a threshold."""
    src = (RESEARCH_DIR / "selection_audit_track_b.py").read_text()
    assert "MAX_TOLERATED_OPTIMISM = 0.02" in src
    assert "MIN_FOLDS_SELECTING_CONTRACT_SET = 4" in src
    assert "N_SELECTED_FEATURES = 5" in src
    for banned in ("--max-optimism", "--tolerance", "--min-folds", "--n-features"):
        assert banned not in src, banned


def test_selection_audit_default_is_refusal():
    src = (RESEARCH_DIR / "selection_audit_track_b.py").read_text()
    assert "PROMOTION_REFUSED" in src
    assert "select_within_fold" in src or "select-within-fold" in src


# ======================================================================================
# Cohort manifest
# ======================================================================================

def test_manifest_declares_all_five_unavailable_cohorts():
    m = json.loads(MANIFEST.read_text())
    assert m["manifest_version"] == "track_b_source_cohorts.v1"
    assert m["availability"] == "UNAVAILABLE"
    assert m["gate_id"] == "TRACK_B_REPRODUCTION_BLOCKED_SOURCE_COHORTS_UNAVAILABLE"
    accessions = {c["accession"] for c in m["cohorts"]}
    assert accessions == {"GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891"}
    for c in m["cohorts"]:
        assert c["present"] is False
        assert c["sha256"] is None
        assert c["expected_paths"]["expression_matrix"].startswith("data/track_b/")
        assert c["expected_paths"]["labels"].startswith("data/track_b/")


def test_manifest_expected_totals_match_the_track_b_receipt():
    m = json.loads(MANIFEST.read_text())
    t = m["expected_totals"]
    assert t["n_cohorts"] == 5
    assert t["n_events"] == 52
    assert t["n_total"] == 518
    # The 518 denominator is an inference from the v2 comparator, and must say so.
    assert "infer" in json.dumps(t["n_total_provenance"]).lower()


def test_manifest_pins_the_contract_feature_set_and_the_v2_candidate_pool():
    m = json.loads(MANIFEST.read_text())
    fc = m["feature_contract"]
    assert tuple(fc["feature_order"]) == track_b_v3.FEATURE_ORDER
    assert len(fc["candidate_pool_v2_14"]) == 14
    assert set(track_b_v3.FEATURE_ORDER).issubset(set(fc["candidate_pool_v2_14"]))
    # The audit must re-derive selection, not be handed the answer.
    assert "must NOT be seeded" in fc["note"]
    assert "UNRESOLVED" in fc["candidate_pool_provenance"]


def test_manifest_audit_requirements_encode_the_refusal_rule():
    m = json.loads(MANIFEST.read_text())
    a = m["audit_requirements"]
    assert a["must_compare"] == ["select_then_cv", "select_within_fold"]
    assert a["refusal_is_default"] is True
    rule = a["promotion_refusal_rule"]
    assert "0.02" in rule
    assert "4 of 5 folds" in rule
    assert "0.5" in rule
    assert "optimism = auroc(select_then_cv) - auroc(select_within_fold)" == (
        a["optimism_definition"]
    )
    assert "leave-one-cohort-out" in a["cv_scheme"]


def test_gate_and_manifest_agree_on_the_blocking_reason():
    m = json.loads(MANIFEST.read_text())
    assert m["gate_id"] in gates_mod.GATES_BY_ID
    gate = gates_mod.GATES_BY_ID[m["gate_id"]]
    assert "track_b_cohorts.json" in gate.unblock_requires
    assert "selection_audit_track_b.py" in gate.unblock_requires
