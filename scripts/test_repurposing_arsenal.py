"""
Repurposing Arsenal — Full Verification Suite
==============================================
Tests all 10 repurposed drugs across the feasibility gate, evidence tiers,
and quarantine logic.

Run: python3 scripts/test_repurposing_arsenal.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.therapy_fit.feasibility_gate import compute_feasibility

CANDIDATES_PATH = os.path.join(
    os.path.dirname(__file__),
    "..", "api", "services", "therapy_fit", "candidates", "ovarian.json"
)

# Expected results per drug
EXPECTED = {
    "ivermectin": {
        "tier": "insufficient",
        "feasibility": "FAIL_EXPOSURE_MISMATCH",
        "action": "QUARANTINE",
        "score_floor": 0,
    },
    "metformin": {
        "tier": "phase2_human",
        "feasibility": "PASS",
        "action": "WATCH",
        "score_floor": None,
    },
    "mebendazole": {
        "tier": "phase1_adjacent_strong_preclinical",
        "feasibility": "CONDITIONAL_PASS",  # 6.7× gap (IC50 locked to PMC11763501 OVCAR3 0.1µM)
        "action": "WATCH",
        "score_floor": None,
    },
    "itraconazole": {
        "tier": "phase1_safety_only",
        "feasibility": "FAIL_EXPOSURE_MISMATCH",  # 150× gap — structural fail
        "action": "WATCH_HISTORICAL",  # P0 fix: failed Phase I (0 ORR) + 150× gap = archived
        "score_floor": 0,
    },
    "niclosamide": {
        "tier": "preclinical_formulation_in_progress",
        "feasibility": "FAIL_EXPOSURE_MISMATCH",
        "action": "WATCH",
        "score_floor": None,
    },
    "simvastatin": {
        "tier": "epidemiologic_signal_only",
        "feasibility": "FAIL_EXPOSURE_MISMATCH",
        "action": "QUARANTINE",
        "score_floor": 0,
    },
    "disulfiram": {
        "tier": "preclinical_mechanistic",
        "feasibility": "CONDITIONAL_PASS",
        "action": "WATCH",
        "score_floor": None,
    },
    "hydroxychloroquine": {
        "tier": "preclinical_mechanistic",
        "feasibility": "CONDITIONAL_PASS",
        "action": "WATCH",
        "score_floor": None,
    },
    "salinomycin": {
        "tier": "preclinical_mechanistic",
        "feasibility": "INSUFFICIENT_DATA",
        "action": "QUARANTINE",
        "score_floor": 0,
    },
    "artesunate": {
        "tier": "preclinical_mechanistic",
        "feasibility": "CONDITIONAL_PASS",
        "action": "WATCH",
        "score_floor": None,
    },
}


def load_panel():
    with open(CANDIDATES_PATH) as f:
        return json.load(f)


def test_all_drugs():
    panel = load_panel()
    drug_map = {c["drug_name"]: c for c in panel}

    passed = 0
    failed = 0
    total = len(EXPECTED)

    for drug_name, expected in EXPECTED.items():
        candidate = drug_map.get(drug_name)
        errors = []

        if candidate is None:
            print(f"  ❌ {drug_name}: NOT FOUND IN PANEL")
            failed += 1
            continue

        # 1. Evidence tier
        if candidate["evidence_tier"] != expected["tier"]:
            errors.append(f"evidence_tier: got '{candidate['evidence_tier']}', expected '{expected['tier']}'")

        # 2. Feasibility gate computation
        result = compute_feasibility(candidate)
        if result["verdict"] != expected["feasibility"]:
            errors.append(f"feasibility: got '{result['verdict']}', expected '{expected['feasibility']}'")

        # 3. Kill chain action
        if candidate.get("kill_chain_action") != expected["action"]:
            errors.append(f"kill_chain_action: got '{candidate.get('kill_chain_action')}', expected '{expected['action']}'")

        # 4. Score floor
        if candidate.get("score_floor") != expected["score_floor"]:
            errors.append(f"score_floor: got '{candidate.get('score_floor')}', expected '{expected['score_floor']}'")

        # 5. Evidence manifest exists
        manifest = candidate.get("evidence_manifest", {})
        if not manifest:
            errors.append("evidence_manifest: MISSING")

        # 6. Label status
        if candidate.get("label_status") != "UNKNOWN":
            errors.append(f"label_status: got '{candidate.get('label_status')}', expected 'UNKNOWN'")

        if errors:
            print(f"  ❌ {drug_name}:")
            for e in errors:
                print(f"     → {e}")
            failed += 1
        else:
            gap_str = ""
            if result.get("gap_ratio") is not None:
                gap_str = f" (gap: {result['gap_ratio']}×)"
            print(f"  ✅ {drug_name}: {expected['tier']} | {result['verdict']}{gap_str} | {expected['action']}")
            passed += 1

    return passed, failed, total


def test_panel_stats():
    panel = load_panel()
    repurposed = [c for c in panel if c["drug_name"] in EXPECTED]

    tiers = {}
    for c in repurposed:
        t = c["evidence_tier"]
        tiers[t] = tiers.get(t, 0) + 1

    actions = {}
    for c in repurposed:
        a = c.get("kill_chain_action", "UNKNOWN")
        actions[a] = actions.get(a, 0) + 1

    print(f"\n  Panel total: {len(panel)} drugs ({len(repurposed)} repurposed)")
    print(f"  Evidence tiers: {json.dumps(tiers, indent=None)}")
    print(f"  Kill chain: {json.dumps(actions, indent=None)}")

    # Count PMIDs and NCTs
    total_pmids = sum(len(c.get("evidence_manifest", {}).get("pubmed_ids", [])) for c in repurposed)
    total_ncts = sum(len(c.get("evidence_manifest", {}).get("trial_registry_ids", [])) for c in repurposed)
    print(f"  Evidence receipts: {total_pmids} PMIDs, {total_ncts} NCT IDs")


if __name__ == "__main__":
    print("=" * 65)
    print("REPURPOSING ARSENAL — FULL VERIFICATION SUITE")
    print("=" * 65)
    print()

    passed, failed, total = test_all_drugs()
    test_panel_stats()

    print()
    print("=" * 65)
    if failed == 0:
        print(f"ALL {total} DRUGS VERIFIED ✅ — Arsenal loaded. 💀🔱")
    else:
        print(f"⚠️  {failed}/{total} FAILED — Fix before deploying.")
    print("=" * 65)
