"""
Patient AK × Repurposing Arsenal — SPE Cross-Match
=====================================================
Runs AK's genomic profile against all 10 repurposed drugs to determine
mechanistic alignment, biomarker matches, and actionable recommendations.

Run: python3 scripts/test_ak_arsenal_crossmatch.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from api.services.therapy_fit.feasibility_gate import (
    compute_feasibility,
    build_display_card,
)

CANDIDATES_PATH = os.path.join(
    os.path.dirname(__file__),
    "..", "api", "services", "therapy_fit", "candidates", "ovarian.json"
)

# ═══════════════════════════════════════════════════════════════════
# Patient AK Profile — extracted from ayesha_11_17_25.js
# ═══════════════════════════════════════════════════════════════════
AK_PROFILE = {
    "patient_id": "AK",
    "age": 40,
    "sex": "F",
    "disease": "ovarian_cancer_hgs",
    "stage": "IVB",
    "histology": "high_grade_serous_carcinoma",
    "treatment_line": 1,
    "current_regimen": "Carboplatin + Bevacizumab (4 cycles)",

    # Somatic
    "somatic_mutations": ["TP53 p.R175H (IHC proxy)"],
    "tp53_mutant": True,

    # Germline
    "germline_status": "positive",
    "germline_mutations": [
        {"gene": "MBD4", "variant": "c.1293delA", "zygosity": "homozygous", "classification": "pathogenic"},
        {"gene": "PDGFRA", "variant": "p.S755P", "zygosity": "heterozygous", "classification": "VUS"},
    ],

    # Biomarkers
    "mmr_status": "PRESERVED",
    "msi_status": "MSS",
    "er_status": "WEAKLY_POSITIVE",
    "pr_status": "NEGATIVE",
    "her2_status": "NEGATIVE",
    "pd_l1_status": "POSITIVE",
    "pd_l1_cps": 10,
    "folr1_status": "NEGATIVE",
    "ntrk_status": "NEGATIVE",
    "hrd_score": None,  # Unknown
    "tmb": None,  # Unknown

    # Clinical
    "has_ascites": True,
    "has_carcinomatosis": True,
    "has_pleural_metastases": True,

    # Derived flags for drug matching
    "platinum_sensitive": None,  # Unknown — first line, no response assessment yet
    "brca_mutant": False,
    "hrd_positive": None,  # Unknown
    "mbd4_mutant": True,
    "aldh_high": None,  # Unknown — no IHC for ALDH
    "csc_high": None,  # Unknown
}


def load_arsenal():
    with open(CANDIDATES_PATH) as f:
        all_drugs = json.load(f)
    repurposed = []
    for d in all_drugs:
        tier = d.get("evidence_tier")
        if tier and tier not in ("", None):
            # Has evidence tier = is a repurposed drug in the arsenal
            repurposed.append(d)
    return repurposed


def score_biomarker_match(drug, profile):
    """Check if AK's biomarkers match a drug's positive/negative biomarker requirements."""
    matches = []
    mismatches = []
    unknowns = []

    positive_markers = drug.get("biomarkers_positive", [])
    negative_markers = drug.get("biomarkers_negative", [])

    for marker in positive_markers:
        m = marker.lower().replace(" ", "_")
        if "platinum_resistant" in m:
            if profile["platinum_sensitive"] is None:
                unknowns.append(f"{marker} (platinum response unknown — first line)")
            elif not profile["platinum_sensitive"]:
                matches.append(f"✅ {marker}")
            else:
                mismatches.append(f"❌ {marker} (patient is platinum sensitive)")
        elif "aldh_high" in m or "aldh" in m:
            if profile.get("aldh_high") is None:
                unknowns.append(f"{marker} (ALDH IHC not performed)")
            elif profile["aldh_high"]:
                matches.append(f"✅ {marker}")
            else:
                mismatches.append(f"❌ {marker}")
        elif "csc_high" in m:
            if profile.get("csc_high") is None:
                unknowns.append(f"{marker} (CSC markers not assessed)")
            elif profile["csc_high"]:
                matches.append(f"✅ {marker}")
            else:
                mismatches.append(f"❌ {marker}")
        elif "girdin_high" in m:
            unknowns.append(f"{marker} (not assessed)")
        elif "lysosomal_vulnerability" in m:
            unknowns.append(f"{marker} (not assessed)")
        elif "dlst_high" in m:
            unknowns.append(f"{marker} (DLST expression not assessed)")
        elif "mbd4" in m:
            if profile["mbd4_mutant"]:
                matches.append(f"✅ {marker} — AK has MBD4 homozygous pathogenic")
            else:
                mismatches.append(f"❌ {marker}")
        elif "tp53" in m:
            if profile["tp53_mutant"]:
                matches.append(f"✅ {marker} — AK has TP53 mutant (IHC)")
            else:
                mismatches.append(f"❌ {marker}")
        else:
            unknowns.append(f"{marker} (not assessed)")

    return matches, mismatches, unknowns


def analyze_drug_for_ak(drug, profile):
    """Full analysis of one drug against AK's profile."""
    name = drug.get("drug_name", drug.get("name", "unknown"))
    tier = drug.get("evidence_tier", "unknown")
    action = drug.get("kill_chain_action", "WATCH")
    mechanism = drug.get("mechanism", "")
    rationale = drug.get("rationale", "")

    # Feasibility
    feas = compute_feasibility(drug)
    verdict = feas.get("verdict", "N/A")
    gap = feas.get("gap_ratio", "N/A")

    # UI Card
    card = build_display_card(drug, feas)

    # Biomarker matching
    matches, mismatches, unknowns = score_biomarker_match(drug, profile)

    # AK-specific relevance signals
    ak_signals = []

    # MBD4 relevance check
    if "ddr" in str(drug.get("pathway_alignment", {})):
        pa = drug.get("pathway_alignment", {})
        ddr_score = pa.get("ddr", 0)
        if ddr_score > 0.3:
            ak_signals.append(f"🔬 DDR pathway alignment {ddr_score} — MBD4 is a BER (base excision repair) gene")

    # TP53 relevance
    targets = [t.lower() for t in drug.get("targets", [])]
    if "tp53" in targets or "p53" in targets:
        ak_signals.append("🧬 Targets TP53 pathway — AK has TP53 mutant")

    # CSC targeting (relevant because HGSOC is CSC-driven)
    if any(t in targets for t in ["aldh", "csc", "wnt", "ctnnb1"]):
        ak_signals.append("🔬 CSC-targeting mechanism — relevant for HGSOC")

    # Platinum sensitization (relevant if AK responds to carboplatin)
    if "platinum" in mechanism.lower() or "platinum" in rationale.lower():
        ak_signals.append("💊 Platinum sensitization potential — AK is on Carboplatin")

    # Immune checkpoint relevance (PD-L1+ CPS=10)
    if "immune" in mechanism.lower() or "io" in targets:
        ak_signals.append("🛡️ IO mechanism — AK is PD-L1+ (CPS=10)")

    return {
        "name": name,
        "tier": tier,
        "action": action,
        "verdict": verdict,
        "gap": gap,
        "card": card,
        "matches": matches,
        "mismatches": mismatches,
        "unknowns": unknowns,
        "ak_signals": ak_signals,
        "mechanism": mechanism[:120],
        "score_floor": drug.get("score_floor"),
    }


if __name__ == "__main__":
    print("=" * 75)
    print("PATIENT AK × REPURPOSING ARSENAL — SPE CROSS-MATCH")
    print("=" * 75)
    print()
    print(f"  Patient: {AK_PROFILE['patient_id']} | {AK_PROFILE['age']}F")
    print(f"  Disease: Stage {AK_PROFILE['stage']} {AK_PROFILE['histology']}")
    print(f"  Regimen: {AK_PROFILE['current_regimen']}")
    print(f"  Germline: MBD4 homozygous pathogenic (MANS) + PDGFRA VUS")
    print(f"  Somatic: TP53 p.R175H (IHC proxy)")
    print(f"  Biomarkers: PD-L1+ (CPS=10), FOLR1-, HER2-, NTRK-, MMR preserved")
    print(f"  HRD/TMB: Unknown")
    print()

    arsenal = load_arsenal()
    results = []
    for drug in arsenal:
        result = analyze_drug_for_ak(drug, AK_PROFILE)
        results.append(result)

    # Sort: actionable first (not quarantined), then by number of AK signals
    def sort_key(r):
        quarantined = r["action"] in ("QUARANTINE", "WATCH_HISTORICAL") or r["score_floor"] == 0
        return (quarantined, -len(r["ak_signals"]), -len(r["matches"]))

    results.sort(key=sort_key)

    print("-" * 75)
    for r in results:
        quarantined = r["action"] in ("QUARANTINE", "WATCH_HISTORICAL") or r["score_floor"] == 0
        tag = "⛔ QUARANTINED" if quarantined else "🔍 EVALUABLE"

        print(f"\n  {'━' * 70}")
        print(f"  {r['card']['display_badge']}  {r['name'].upper()}")
        print(f"  {tag} | {r['verdict']} ({r['gap']}×) | {r['action']}")
        print(f"  Mechanism: {r['mechanism']}")

        if r["matches"]:
            print(f"  Biomarker HITS:")
            for m in r["matches"]:
                print(f"    {m}")
        if r["unknowns"]:
            print(f"  Biomarker UNKNOWNS: {', '.join([u.split(' (')[0] for u in r['unknowns']])}")
        if r["mismatches"]:
            print(f"  Biomarker MISSES:")
            for m in r["mismatches"]:
                print(f"    {m}")

        if r["ak_signals"]:
            print(f"  AK-specific signals:")
            for s in r["ak_signals"]:
                print(f"    {s}")

        if not r["ak_signals"] and not r["matches"]:
            print(f"  ⚪ No direct biomarker or pathway match for AK")

    # Summary
    evaluable = [r for r in results if r["action"] not in ("QUARANTINE", "WATCH_HISTORICAL") and r.get("score_floor") != 0]
    quarantined = [r for r in results if r not in evaluable]

    print(f"\n{'=' * 75}")
    print(f"SUMMARY: {len(evaluable)} evaluable / {len(quarantined)} quarantined for AK")
    print(f"{'=' * 75}")
    print(f"\n  🟢 EVALUABLE ({len(evaluable)}):")
    for r in evaluable:
        signals = f" — {len(r['ak_signals'])} AK signals" if r["ak_signals"] else ""
        hits = f", {len(r['matches'])} biomarker hits" if r["matches"] else ""
        print(f"    • {r['name']}: {r['verdict']} ({r['gap']}×){signals}{hits}")

    print(f"\n  ⛔ QUARANTINED ({len(quarantined)}):")
    for r in quarantined:
        print(f"    • {r['name']}: {r['verdict']} ({r['gap']}×) [{r['action']}]")
    print()
