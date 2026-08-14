"""n=98 estimator correction: supersession label, canonical value, gap status."""
from conftest import load_json

ITEM8_REL = '05_n98_estimator/item8_n98_estimator_correction.json'
CORRECTED_REFUSAL_REL = '05_n98_estimator/erbb2_n140_refusal_receipt.CORRECTED.json'


def test_superseded_unreproduced_estimator_block():
    c = load_json(ITEM8_REL)['correction']
    assert c['CURRENT_FROZEN_OOF_AUROC'] == 0.7442307692307693
    assert c['SUPERSEDED_UNREPRODUCED_ESTIMATOR_value'] == 0.7283
    mech = c['superseded_generating_mechanism']
    assert mech.startswith('NOT_IDENTIFIED')
    assert 'SUPERSEDED_UNREPRODUCED_ESTIMATOR' in mech
    assert 'reproducibility audit' in c['canonical_designation_note']
    assert c['gap_status'].startswith('UNEXPLAINED_WITHIN_THE_RECORDED_DESIGN')


def test_corrected_refusal_receipt_present_and_labelled():
    r = load_json(CORRECTED_REFUSAL_REL)
    assert r['holdout_metrics']['n_holdout'] == 12
    assert len(r['failed_gates']) == 5
    assert r['holdout_metrics']['all_gates_pass'] is False
