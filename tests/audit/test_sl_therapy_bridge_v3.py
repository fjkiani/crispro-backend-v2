from api.services.sl_therapy_bridge.bridge import SLTherapyBridge


def test_kras_mut_egfr_tki_disallowed():
    bridge = SLTherapyBridge()
    profile = {
        "somatic_mutations": [{"gene": "KRAS", "hgvs_p": "G12D"}],
        "tumor_context": {"cancer_type": "nsclc"},
    }
    ranked_drugs = [{"name": "erlotinib", "moa": "EGFR TKI", "efficacy_score": 0.9}]
    out = bridge.compute(sl_bundle={"recommended_drugs": []}, ranked_drugs=ranked_drugs, profile=profile)

    overlays = out.get("policy_overlays") or []
    assert len(overlays) >= 1
    egfr = overlays[0]
    assert egfr["therapy_class"] == "EGFR_TKI_CLASS"
    assert egfr["policy_decision"] == "DISALLOW"
    assert "DOWNSTREAM_DRIVER_MISMATCH" in (egfr.get("policy_flags") or [])


def test_egfr_mut_egfr_tki_allowed():
    bridge = SLTherapyBridge()
    profile = {
        "somatic_mutations": [{"gene": "EGFR", "hgvs_p": "L858R"}],
        "tumor_context": {"cancer_type": "nsclc"},
    }
    ranked_drugs = [{"name": "osimertinib", "moa": "EGFR TKI", "efficacy_score": 0.9}]
    out = bridge.compute(sl_bundle={"recommended_drugs": []}, ranked_drugs=ranked_drugs, profile=profile)

    overlays = out.get("policy_overlays") or []
    assert len(overlays) >= 1
    egfr = overlays[0]
    assert egfr["therapy_class"] == "EGFR_TKI_CLASS"
    assert egfr["policy_decision"] == "ALLOW"


def test_pten_null_mtor_pi3k_warn():
    bridge = SLTherapyBridge()
    profile = {
        "somatic_mutations": [{"gene": "PTEN", "hgvs_p": "R130*"}],
        "tumor_context": {"cancer_type": "nsclc"},
    }
    ranked_drugs = [{"name": "everolimus", "moa": "mTOR inhibitor", "efficacy_score": 0.9}]
    out = bridge.compute(sl_bundle={"recommended_drugs": []}, ranked_drugs=ranked_drugs, profile=profile)

    overlays = out.get("policy_overlays") or []
    assert len(overlays) >= 1
    mtor = overlays[0]
    assert mtor["therapy_class"] == "MTOR_PI3K_CLASS"
    assert mtor["policy_decision"] == "WARN"
    assert "FEEDBACK_LOOP_TRAP_AKT" in (mtor.get("policy_flags") or [])

