"""Final classification receipt: eleven fields, permitted claim, superseded pair."""
import pytest

from conftest import ELEVEN_EXPECTED, PERMITTED_CLAIM, load_json

RECEIPT_REL = '07_verdicts/britroc_bridge_final_classification_receipt.json'


@pytest.fixture(scope='module')
def receipt():
    return load_json(RECEIPT_REL)


def test_eleven_fields_present_with_expected_values(receipt):
    fields = receipt['FINAL_RECEIPT_ELEVEN_FIELDS']
    assert set(fields) == set(ELEVEN_EXPECTED), (
        f'field set mismatch: extra={set(fields) - set(ELEVEN_EXPECTED)} '
        f'missing={set(ELEVEN_EXPECTED) - set(fields)}')
    for k, want in ELEVEN_EXPECTED.items():
        assert fields[k] == want, f'{k}: got {fields[k]!r}, want {want!r}'


def test_no_null_anywhere_in_receipt(receipt):
    nulls = []

    def walk(node, path=''):
        if node is None:
            nulls.append(path or '<root>')
        elif isinstance(node, dict):
            for k, v in node.items():
                walk(v, f'{path}.{k}')
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f'{path}[{i}]')

    walk(receipt)
    assert not nulls, f'null values at: {nulls[:10]}'


def test_permitted_claim_byte_identical(receipt):
    assert receipt['PERMITTED_CLAIM_VERBATIM'] == PERMITTED_CLAIM
    assert receipt['permitted_claim_is_the_only_permitted_summary_claim'] is True


def test_superseded_verdicts_pair(receipt):
    sup = receipt['superseded_verdicts']
    assert receipt['n_superseded_verdicts'] == 2
    assert len(sup) == 2
    by_verdict = {s['superseded_verdict']: s for s in sup}
    assert 'IMPLEMENTATION_EQUIVALENCE_INDETERMINATE' in by_verdict
    assert 'IMPLEMENTATION_EQUIVALENCE: PASS' in by_verdict
    ie = by_verdict['IMPLEMENTATION_EQUIVALENCE: PASS']
    assert ie['artifact_sha256'] == (
        'b1bbb856a70d79b21726574d475ac59bf595547ea17ceb405b660dbe8fb0b6bf')
    assert ie['value_found_in_artifact'] == 'PASS'
    cj = by_verdict['IMPLEMENTATION_EQUIVALENCE_INDETERMINATE']
    assert cj['artifact_sha256'] == (
        '5209282ff97e0128a87dbf6503aab0012e058014cb2a307ded604ce0e9686f7c')
    for s in sup:
        assert s['status'] == 'SUPERSEDED_NON_OPERATIVE'


def test_n98_supersession_language(receipt):
    ev = receipt['field_evidence']['n98_current_estimator']
    assert ev['value'] == 0.7442307692307693
    assert ev['superseded_value'] == 0.7283
    assert ev['superseded_label'] == 'SUPERSEDED_UNREPRODUCED_ESTIMATOR'
    assert ev['superseded_generating_mechanism'] == 'NOT_IDENTIFIED'
    assert 'reproducibility audit' in ev['canonical_designation_note']


def test_prohibited_claim_check_reports_clean(receipt):
    chk = receipt['prohibited_claim_check']
    assert chk['permitted_claim_is_clean'] is True
    assert chk['hits_in_permitted_claim'] == []
    assert chk['n_checked'] == len(chk['strings_checked'])
