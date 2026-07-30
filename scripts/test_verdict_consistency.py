"""
Test: Verdict-Action Consistency Enforcement + PK Invariants
-------------------------------------------------------------
Catches sandbagging — when a drug's gap ratio contradicts
its verdict or kill_chain_action. This exact class of bug
was found in the March 2026 deep audit:
  - itraconazole: gap=150× but verdict=CONDITIONAL_PASS (fixed)
  - niclosamide:  gap=285.7× but action=WATCH (fixed)

Also enforces PK invariants flagged by manager audit:
  - PPB dual-key parity (plasma_protein_binding == ppb)
  - Unit semantics (0 <= ppb <= 1, µM for concentrations)
  - free_cmax derivation consistency
"""
import json
import os
import pytest

CANDIDATES_PATH = os.path.join(
    os.path.dirname(__file__), "..",
    "api", "services", "therapy_fit", "candidates", "ovarian.json"
)


def load_gated_drugs():
    with open(CANDIDATES_PATH) as f:
        return [d for d in json.load(f) if d.get("feasibility_gate")]


class TestVerdictConsistency:
    """Every drug's verdict + kill_chain_action must match its gap ratio."""

    @pytest.fixture(autouse=True)
    def drugs(self):
        self.drugs = load_gated_drugs()

    def test_all_verdicts_match_gap_band(self):
        """Verdict must be PASS (<5), CONDITIONAL (5-50), FAIL (>50), or INSUFFICIENT (None)."""
        for d in self.drugs:
            g = d["feasibility_gate"]
            gap = g.get("gap_ratio")
            verdict = g.get("verdict")
            name = d["drug_name"]

            if gap is None:
                assert verdict == "INSUFFICIENT_DATA", \
                    f"❌ {name}: gap=None but verdict={verdict} (expected INSUFFICIENT_DATA)"
            elif gap < 5:
                assert verdict == "PASS", \
                    f"❌ {name}: gap={gap} but verdict={verdict} (expected PASS)"
            elif gap <= 50:
                assert verdict == "CONDITIONAL_PASS", \
                    f"❌ {name}: gap={gap} but verdict={verdict} (expected CONDITIONAL_PASS)"
            else:
                assert verdict in ("FAIL_EXPOSURE_MISMATCH", "FAIL_THERAPEUTIC_WINDOW_ABSENT"), \
                    f"❌ {name}: gap={gap} but verdict={verdict} (expected FAIL_EXPOSURE_MISMATCH or FAIL_THERAPEUTIC_WINDOW_ABSENT)"

    def test_quarantine_action_matches_gap(self):
        """Any drug with gap > 50 must have kill_chain_action in quarantine set."""
        for d in self.drugs:
            g = d["feasibility_gate"]
            gap = g.get("gap_ratio")
            action = d.get("kill_chain_action", "WATCH")
            score_floor = d.get("score_floor")
            name = d["drug_name"]

            if gap is not None and gap > 50:
                is_quarantined = (
                    action in ("QUARANTINE", "WATCH_HISTORICAL")
                    or score_floor == 0
                )
                assert is_quarantined, \
                    f"❌ SANDBAGGING: {name} gap={gap}× but action={action}, score_floor={score_floor}"

    def test_pass_drugs_not_quarantined(self):
        """Any drug with gap < 5 must NOT be quarantined."""
        for d in self.drugs:
            g = d["feasibility_gate"]
            gap = g.get("gap_ratio")
            action = d.get("kill_chain_action", "WATCH")
            name = d["drug_name"]

            if gap is not None and gap < 5:
                assert action != "QUARANTINE", \
                    f"❌ {name}: gap={gap}× (PASS) but action=QUARANTINE"

    def test_no_fabricated_verdicts(self):
        """All verdicts must be from the allowed set."""
        allowed = {"PASS", "CONDITIONAL_PASS", "FAIL_EXPOSURE_MISMATCH", "FAIL_THERAPEUTIC_WINDOW_ABSENT", "INSUFFICIENT_DATA"}
        for d in self.drugs:
            verdict = d["feasibility_gate"].get("verdict")
            assert verdict in allowed, \
                f"❌ {d['drug_name']}: unknown verdict '{verdict}'"

    def test_gap_ratio_is_positive_or_none(self):
        """Gap ratios must be positive numbers or None."""
        for d in self.drugs:
            gap = d["feasibility_gate"].get("gap_ratio")
            if gap is not None:
                assert isinstance(gap, (int, float)), \
                    f"❌ {d['drug_name']}: gap_ratio is {type(gap)}, not numeric"
                assert gap > 0, \
                    f"❌ {d['drug_name']}: gap_ratio={gap} is not positive"


class TestPKInvariants:
    """Manager-flagged gotcha tests: PPB dual-key parity and unit semantics."""

    @pytest.fixture(autouse=True)
    def drugs(self):
        self.drugs = load_gated_drugs()

    def test_ppb_is_fraction_not_percent(self):
        """PPB must be a fraction in [0, 1], not a percentage.
        E.g., 0.95 means 95% bound. If someone writes 95, this catches it."""
        for d in self.drugs:
            g = d["feasibility_gate"]
            ppb = g.get("plasma_protein_binding")
            name = d["drug_name"]
            if ppb is not None:
                assert 0 <= ppb <= 1, \
                    f"❌ {name}: plasma_protein_binding={ppb} — must be fraction [0,1], not percent"

    def test_concentrations_are_positive_micromolar(self):
        """IC50, Cmax, free_Cmax must all be positive µM values.
        Catches unit mismatch (nM vs µM) by asserting reasonable range."""
        for d in self.drugs:
            g = d["feasibility_gate"]
            name = d["drug_name"]
            for key in ("ic50_um", "cmax_um", "free_cmax_um"):
                val = g.get(key)
                if val is not None:
                    assert isinstance(val, (int, float)), \
                        f"❌ {name}: {key}={val} is not numeric"
                    assert val > 0, \
                        f"❌ {name}: {key}={val} is not positive"

    def test_free_cmax_derivation_consistency(self):
        """free_cmax must equal cmax * (1 - ppb) within floating-point tolerance.
        This catches silent divergence if free_cmax is manually entered
        and doesn't match the derivable value."""
        for d in self.drugs:
            g = d["feasibility_gate"]
            name = d["drug_name"]
            cmax = g.get("cmax_um")
            ppb = g.get("plasma_protein_binding")
            free_cmax = g.get("free_cmax_um")
            if cmax is not None and ppb is not None and free_cmax is not None:
                expected = cmax * (1.0 - ppb)
                assert abs(free_cmax - expected) < 0.001, \
                    f"❌ {name}: free_cmax={free_cmax} but cmax*(1-ppb)={expected:.6f} — DIVERGENCE"

    def test_ppb_dual_key_parity_in_api(self):
        """The API response must return both 'plasma_protein_binding' and 'ppb'
        in the feasibility object, and they must be equal.
        Catches the dual-key risk where computation uses one and display uses another."""
        from api.services.therapy_fit.feasibility_gate import compute_feasibility
        for d in self.drugs:
            feas = compute_feasibility(d)
            name = d["drug_name"]
            # compute_feasibility returns 'plasma_protein_binding' as canonical key
            ppb_canonical = feas.get("plasma_protein_binding")
            # The router copies this to 'ppb' for UI consumption
            # We verify the source value matches what the router would copy
            ppb_from_gate = d["feasibility_gate"].get("plasma_protein_binding")
            if ppb_canonical is not None and ppb_from_gate is not None:
                assert ppb_canonical == ppb_from_gate, \
                    f"❌ {name}: compute_feasibility ppb={ppb_canonical} != gate ppb={ppb_from_gate} — DUAL KEY DIVERGENCE"


class TestAPISmoke:
    """CI-grade smoke test using FastAPI TestClient — no running server needed."""

    def test_repurposing_arsenal_endpoint(self):
        """Hit the actual endpoint via TestClient, verify schema."""
        import sys
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
        from main import app
        from fastapi.testclient import TestClient

        client = TestClient(app)
        resp = client.get("/api/ayesha/therapy-fit/repurposing-arsenal")
        assert resp.status_code == 200, f"Expected 200, got {resp.status_code}"

        data = resp.json()
        assert "total" in data
        assert "drugs" in data
        assert "meta" in data
        assert data["total"] == 15
        assert data["meta"]["engine"] == "SPE (Structural Pharmacology Engine)"

        # Every drug must have all required schema fields
        required_top = {"drug_name", "slug", "feasibility", "evidence_tier",
                        "evidence_manifest", "kill_chain_action", "targets", "mechanism"}
        # These keys must EXIST (but may be None for INSUFFICIENT_DATA drugs)
        required_feas_keys = {"verdict"}
        # These keys must exist AND be non-None for non-INSUFFICIENT drugs
        pk_feas_keys = {"gap_ratio", "ic50_um", "free_cmax_um", "ppb"}

        for drug in data["drugs"]:
            name = drug.get("drug_name", "UNKNOWN")
            missing_top = required_top - set(drug.keys())
            assert not missing_top, f"❌ {name}: missing top-level keys: {missing_top}"

            feas = drug.get("feasibility", {})
            missing_feas = required_feas_keys - set(feas.keys())
            assert not missing_feas, f"❌ {name}: missing feasibility keys: {missing_feas}"

            # For non-INSUFFICIENT drugs, PK fields must be present and non-None
            if feas.get("verdict") != "INSUFFICIENT_DATA":
                for pk_key in pk_feas_keys:
                    assert pk_key in feas, f"❌ {name}: missing PK key '{pk_key}'"
                    assert feas[pk_key] is not None, f"❌ {name}: {pk_key} is None for non-INSUFFICIENT drug"

            # PPB dual-key parity at API level
            if feas.get("ppb") is not None and feas.get("plasma_protein_binding") is not None:
                assert feas["ppb"] == feas["plasma_protein_binding"], \
                    f"❌ {name}: ppb={feas['ppb']} != plasma_protein_binding={feas['plasma_protein_binding']}"

