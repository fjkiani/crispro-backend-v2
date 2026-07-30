"""
Armor-targeting wiring tests (v2) — RUO invariant, no-efficacy-leak,
archetype classification, MoA population (W1), therapy_class inference (W5),
and the HR-proficient platinum/PARP down-weight policy overlay.
"""
from api.services.sl_therapy_bridge.armor_targeting import (
    classify_archetype,
    axis_targets_for_archetype,
    load_evidence_pack,
    moa_for_therapy_class,
    HR_PROFICIENT_CCNE1_ARMOR,
    HRD_PLATINUM_TRACTABLE,
    INDETERMINATE,
    MAX_ARMOR_DRUG_TIER,
)
from api.services.sl_therapy_bridge.bridge import SLTherapyBridge
from api.services.sl_therapy_bridge.policy_engine import (
    SL_THERAPY_MAP,
    _infer_therapy_class,
    SLPolicyEngine,
)

ARMOR_DRUG_CLASSES = {
    "ATR_INHIBITOR", "WEE1_INHIBITOR", "CHK1_INHIBITOR",
    "CDK2_INHIBITOR", "PKMYT1_INHIBITOR",
}
# Forbidden EFFICACY-CLAIM phrasings about the armor DRUG's predicted effect.
# NB: the word "resistant" legitimately describes the *tumor state* (the proven
# association) in mechanism rationales, so it is intentionally NOT banned as a
# bare substring — we forbid drug-efficacy claim phrasings instead.
EFFICACY_CLAIM_PHRASES = {
    "will work", "response rate", "orr ", "predicted responder",
    "predicted to respond", "efficacy score", "is effective", "drug-sensitive",
    "patient will respond", "guaranteed", "proven to shrink",
}


# ── Evidence pack contract ──────────────────────────────────────────────────
def test_evidence_pack_loads_and_is_ruo():
    pack = load_evidence_pack()
    assert pack["ruo"] is True
    assert pack["evidence_pack_version"]
    assert "HR_PROFICIENT_CCNE1_ARMOR" in pack["archetypes"]
    assert len(pack["axis_drug_sl_map"]) == 5


# ── Archetype classification ────────────────────────────────────────────────
def test_ccne1_amp_classifies_as_armor():
    a = classify_archetype({"ccne1_amp": True})
    assert a["archetype"] == HR_PROFICIENT_CCNE1_ARMOR
    assert "atr_replication_stress" in a["up_weight_axes"]
    assert "platinum_dna_crosslink" in a["down_weight_axes"]
    assert a["ruo"] is True


def test_brca1_classifies_as_platinum_tractable():
    a = classify_archetype({"somatic_mutations": [{"gene": "BRCA1"}]})
    assert a["archetype"] == HRD_PLATINUM_TRACTABLE
    assert "platinum_dna_crosslink" in a["up_weight_axes"]


def test_empty_profile_is_indeterminate():
    a = classify_archetype({})
    assert a["archetype"] == INDETERMINATE
    assert a["up_weight_axes"] == []


# ── No efficacy leak (the core honesty guardrail) ───────────────────────────
def test_armor_drug_targets_never_exceed_hypothesis():
    targets = axis_targets_for_archetype(HR_PROFICIENT_CCNE1_ARMOR)
    assert len(targets) == 5
    for t in targets:
        assert t["actionability_tier"] == MAX_ARMOR_DRUG_TIER == "HYPOTHESIS"
        assert t["efficacy_claim"] is False
        assert t["label_scope"] == "MECHANISM_HYPOTHESIS_ONLY"
        assert t["ruo"] is True


def test_armor_axis_map_entries_all_hypothesis():
    for entry in SL_THERAPY_MAP["CCNE1_AMP"]:
        assert entry["actionability"] == "HYPOTHESIS"


def test_armor_targets_carry_no_efficacy_claim_language():
    """No drug-efficacy CLAIM phrasing on armor targets. (Biology words like
    'platinum-resistant' describing the tumor state are allowed and expected.)"""
    for t in axis_targets_for_archetype(HR_PROFICIENT_CCNE1_ARMOR):
        blob = " ".join(str(t.get(k, "")) for k in ("moa", "rationale", "label_scope")).lower()
        for phrase in EFFICACY_CLAIM_PHRASES:
            assert phrase not in blob, f"'{phrase}' leaked into armor target {t['therapy_class']}"
        # And the structured claim scope must be mechanism/hypothesis, never efficacy.
        assert t["efficacy_claim"] is False
        assert t["label_scope"] == "MECHANISM_HYPOTHESIS_ONLY"


# ── W1 fix: MoA populated ────────────────────────────────────────────────────
def test_moa_populated_for_all_therapy_classes():
    for tc in ARMOR_DRUG_CLASSES | {"PARP_INHIBITOR", "PLATINUM"}:
        assert moa_for_therapy_class(tc), f"MoA missing for {tc}"


def test_bridge_populates_moa_not_none():
    bridge = SLTherapyBridge()
    profile = {"alterations": ["CCNE1_AMP"],
               "somatic_mutations": [{"gene": "CCNE1"}]}  # detect via map token path
    # feed CCNE1 as a vulnerability gene via SL bundle essentiality
    sl_bundle = {"essentiality_scores": [{"gene": "CCNE1_AMP"}]}
    out = bridge.compute(sl_bundle=sl_bundle, ranked_drugs=[], profile=profile)
    sl_drugs = out["sl_indicated_drugs"]
    # At least the CCNE1_AMP axis drugs should be present with populated moa
    ccne1_drugs = [d for d in sl_drugs if d["therapy_class"] in ARMOR_DRUG_CLASSES]
    assert ccne1_drugs, "no armor axis drugs surfaced"
    for d in ccne1_drugs:
        assert d["moa"] is not None and len(d["moa"]) > 10


# ── W5 fix: therapy_class inference ─────────────────────────────────────────
def test_infer_therapy_class_covers_armor_classes():
    assert _infer_therapy_class("ceralasertib") == "ATR_INHIBITOR"
    assert _infer_therapy_class("adavosertib") == "WEE1_INHIBITOR"
    assert _infer_therapy_class("prexasertib") == "CHK1_INHIBITOR"
    assert _infer_therapy_class("dinaciclib") == "CDK2_INHIBITOR"
    assert _infer_therapy_class("lunresertib") == "PKMYT1_INHIBITOR"
    assert _infer_therapy_class("carboplatin") == "PLATINUM"


# ── Policy overlay: platinum/PARP in HR-proficient armor -> WARN ─────────────
def test_platinum_downweighted_in_hr_proficient_armor():
    eng = SLPolicyEngine()
    profile = {"ccne1_amp": True}  # HR-proficient armor
    ov = eng.evaluate(drug_name="carboplatin", profile=profile)
    assert ov.therapy_class == "PLATINUM"
    assert ov.policy_decision == "WARN"
    assert "HR_PROFICIENT_ARMOR_DOWNWEIGHT" in ov.policy_flags


def test_parp_downweighted_in_hr_proficient_armor():
    eng = SLPolicyEngine()
    profile = {"ccne1_amp": True}
    ov = eng.evaluate(drug_name="olaparib", profile=profile)
    assert ov.therapy_class == "PARP_INHIBITOR"
    assert ov.policy_decision == "WARN"
    assert "HR_PROFICIENT_ARMOR_DOWNWEIGHT" in ov.policy_flags


def test_platinum_allowed_in_hrd_tractable():
    """Regression guard: HR-deficient (BRCA1) keeps platinum at ALLOW."""
    eng = SLPolicyEngine()
    profile = {"somatic_mutations": [{"gene": "BRCA1"}]}  # HRD tractable
    ov = eng.evaluate(drug_name="carboplatin", profile=profile)
    assert ov.policy_decision == "ALLOW"


def test_non_oc_profile_unchanged_regression():
    """A non-armor profile must not trigger the armor overlay (regression guard)."""
    eng = SLPolicyEngine()
    profile = {"somatic_mutations": [{"gene": "TP53"}]}  # no CCNE1, no HRD signal
    ov = eng.evaluate(drug_name="carboplatin", profile=profile)
    assert ov.policy_decision == "ALLOW"
    assert "HR_PROFICIENT_ARMOR_DOWNWEIGHT" not in ov.policy_flags


def test_atr_inhibitor_allowed_in_armor():
    """ATR inhibitor (the up-weighted axis) is not down-weighted."""
    eng = SLPolicyEngine()
    profile = {"ccne1_amp": True}
    ov = eng.evaluate(drug_name="ceralasertib", profile=profile)
    assert ov.therapy_class == "ATR_INHIBITOR"
    assert ov.policy_decision == "ALLOW"


# ── Existing traps still fire (regression) ──────────────────────────────────
def test_kras_egfr_trap_still_disallows():
    eng = SLPolicyEngine()
    ov = eng.evaluate(drug_name="erlotinib", profile={"somatic_mutations": [{"gene": "KRAS"}]})
    assert ov.policy_decision == "DISALLOW"


# ── Registry consistency (resistance_prophet <-> armor contract) ─────────────
def test_ccne1_registry_carries_armor_linkage_at_honest_tiers():
    """OV_HIGH_RISK_GENES['CCNE1'] must carry the diagnosis-stage association at
    an earned tier, the armor archetype, and the drug axes strictly at HYPOTHESIS.
    This locks v2/v3 registry consistency and the proven/hypothesis boundary."""
    from api.services.resistance_prophet.constants import OV_HIGH_RISK_GENES
    c = OV_HIGH_RISK_GENES["CCNE1"]
    # association earns a real tier...
    assert c["evidence_tier"] == "COHORT_VALIDATED_RUO"
    assert c["association_provenance"]["tier_scope"] == "association_prognostic_only"
    assert c["association_provenance"]["effect"]["value"] == 4.347
    assert c["association_provenance"]["cohort"] == "BriTROC-1"
    # ...but the drug axes stay HYPOTHESIS, and match the archetype token.
    assert c["armor_archetype"] == HR_PROFICIENT_CCNE1_ARMOR
    assert c["armor_axis_tier"] == MAX_ARMOR_DRUG_TIER == "HYPOTHESIS"
    axis_ids = {a["axis"] for a in axis_targets_for_archetype(HR_PROFICIENT_CCNE1_ARMOR)}
    assert set(c["armor_axis_targets"]) == axis_ids


def test_ccne1_registry_association_is_not_an_efficacy_claim():
    from api.services.resistance_prophet.constants import OV_HIGH_RISK_GENES
    prov = OV_HIGH_RISK_GENES["CCNE1"]["association_provenance"]
    blob = " ".join(str(v).lower() for v in prov.values())
    for phrase in EFFICACY_CLAIM_PHRASES:
        assert phrase not in blob, f"registry association leaked efficacy phrasing: {phrase!r}"
