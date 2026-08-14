from scripts.validation.qualify_zeta_d10_d11_d12 import gate_margin, interval_class


def test_interval_classification_separates_attainment_from_certainty():
    gate=[0.8,1.2]
    assert interval_class(1.0,[0.9,1.1],gate)=="PASS"
    assert interval_class(0.5,[0.2,0.7],gate)=="CLEAR_FAIL"
    assert interval_class(0.6,[0.4,1.0],gate)=="INDETERMINATE"
    assert interval_class(1.0,[0.7,1.3],gate)=="INDETERMINATE"


def test_gate_margin_is_signed_toward_acceptance():
    assert gate_margin(0.55,[0.8,1.2])=={"boundary":0.8,"signed_margin":-0.25,"direction":"below_lower"}
    assert gate_margin(1.3,[0.8,1.2])["signed_margin"] < 0
    assert gate_margin(1.0,[0.8,1.2])["signed_margin"] > 0
