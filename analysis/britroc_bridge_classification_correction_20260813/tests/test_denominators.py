"""Denominator provenance: HMAC membership table, populations, identity tally."""
import csv
import re

import pytest

from conftest import ROOT, load_json

DEN_REL = '06_denominators/item9_denominator_provenance.json'
CSV_REL = '06_denominators/item9_subject_membership_hmac_265.csv'

POP_TO_COLUMN = {
    'P1_paired_in_ega_metadata_182': 'paired_in_ega_metadata',
    'P2_paired_with_existing_absolute_cn_79': 'P2_paired_with_existing_absolute_cn',
    'P3_paired_lacking_absolute_cn_103': 'P3_paired_lacking_absolute_cn',
    'P4_n98_absolute_anchor_cohort_98': 'in_n98_absolute_erbb2_cohort',
    'P5_proposed_addition_for_refused_n140_42': 'proposed_addition_for_refused_n140',
    'P6_paired_lacking_cn_and_ploidy_unavailable_61': 'P6_paired_lacking_cn_ploidy_unavailable',
}

STRATUM_COUNTS = {
    'S1_paired_with_measured_absolute_erbb2': 79,
    'S2a_unpaired_with_measured_absolute_erbb2': 19,
    'S3_paired_no_absolute_erbb2_harvested_this_cycle': 42,
    'S4b_paired_no_absolute_erbb2_no_published_ploidy': 61,
    'S5_unpaired_no_absolute_erbb2': 64,
}

HMAC16 = re.compile(r'^[0-9a-f]{16}$')


@pytest.fixture(scope='module')
def den():
    return load_json(DEN_REL)


@pytest.fixture(scope='module')
def rows():
    with open(ROOT / CSV_REL, newline='') as f:
        return list(csv.DictReader(f))


def test_membership_table_format(rows):
    assert len(rows) == 265
    pseuds = [r['subject_hash'] for r in rows]
    assert len(set(pseuds)) == 265, 'pseudonym collision'
    assert all(HMAC16.match(p) for p in pseuds), 'non 16-hex pseudonym present'
    assert not any(p.isdigit() for p in pseuds), 'integer-valued pseudonym present'


def test_stratum_counts_and_partition(den, rows):
    flags = den['mutually_exclusive_partition']['flags']
    for stratum, want in STRATUM_COUNTS.items():
        col = flags[stratum]
        got = sum(1 for r in rows if r[col] == 'True')
        assert got == want, f'{stratum}: got {got}, want {want}'
    cols = list(flags.values())
    assert all(sum(1 for c in cols if r[c] == 'True') == 1 for r in rows), \
        'partition is not exactly-one-true for every subject'


@pytest.mark.parametrize('pop,col', sorted(POP_TO_COLUMN.items()))
def test_population_membership_reconciles(den, rows, pop, col):
    members_csv = {r['subject_hash'] for r in rows if r[col] == 'True'}
    block = den['populations'][pop]
    assert block['n'] == len(members_csv)
    assert set(block['hashed_members']) == members_csv
    assert re.fullmatch(r'[0-9a-f]{64}', block['set_digest_sha256'])


def test_identity_checks_reported(den):
    assert den['n_identity_checks'] == 22
    assert den['n_identity_checks_holding'] == 22
    assert den['all_identities_hold'] is True
    assert all(c['holds'] for c in den['identity_checks'])
    assert den['denominator_verifiability'] == 'VERIFIED'


def test_pseudonymization_block(den):
    p = den['pseudonymization']
    assert p['method'] == 'HMAC-SHA256'
    assert p['key_id'] == 'britroc-denominator-hmac-2026-08-13-v1'
    assert p['key_bits'] == 256
    assert re.fullmatch(r'[0-9a-f]{64}', p['key_fingerprint_sha256'])
    assert 'key' in p['key_custody'].lower()


def test_raw_identifier_absence_scans(den):
    scan = den['raw_identifier_absence_scan']
    assert scan['scan_a_deprecated_unsalted_digests']['deprecated_digests_absent'] is True
    assert scan['scan_a_deprecated_unsalted_digests']['hits'] == []
    assert scan['scan_c_subject_id_values_in_data_files']['subject_id_values_absent'] is True
    assert scan['scan_c_subject_id_values_in_data_files']['hits'] == []
    assert scan['scan_b_membership_table_format']['all_match_16_hex_hmac'] is True
    assert scan['raw_subject_identifiers_absent'] is True
