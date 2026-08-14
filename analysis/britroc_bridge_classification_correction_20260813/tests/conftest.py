"""Shared fixtures and helpers for the correction-package test suite.

These tests are the repository test suite for the bridge classification correction
package. They are distinct from the VALIDATION_ASSERTIONS (72 Gate-2 comparisons,
22 denominator identities, 89 ledger lines), which are analytical measurements over
artifacts, not executable repository tests.
"""
import hashlib
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent

PERMITTED_CLAIM = (
    'Pooling remains refused. Raw BAM parsing and bin counting reproduced the reference '
    'implementation exactly, but the production normalization and segmentation pipeline '
    'did not. The original bridge run therefore cannot establish that shallow-WGS assay '
    'resolution caused the holdout failure. The production implementation is '
    'non-equivalent to the declared QDNAseq/DNAcopy reference, and the biological failure '
    'mechanism remains unresolved.'
)

ELEVEN_EXPECTED = {
    'pooling_decision': 'FAIL_POOLING_REFUSED',
    'bam_reader_equivalence': 'PASS',
    'raw_bin_equivalence': 'PASS',
    'normalization_equivalence': 'FAIL',
    'segmentation_equivalence': 'FAIL',
    'erbb2_target_equivalence': 'FAIL',
    'production_code_provenance': 'INCOMPLETE',
    'execution_record_completeness': 'INCOMPLETE',
    'biological_failure_mechanism': 'INDETERMINATE',
    'n98_current_estimator': 0.7442307692307693,
    'denominator_verifiability': 'VERIFIED',
}

FREEZE_EXPECTED = '7971713b67dc242262d591381b3e80534ea957c2d71ee87f2650505c98c6bca9'
RECOVERED_SCRIPT_EXPECTED = ('12658a0c5fdb9c0fa89f632c293f3d25953fa7a2891b55dabc25c42ad438304c')

# Files excluded from the checksum manifest by construction (see the gate script).
MANIFEST_EXCLUDED = {'CHECKSUM_MANIFEST.txt', 'item11_delivery_gate.json'}


def sha256_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def load_json(rel: str):
    return json.loads((ROOT / rel).read_text())


@pytest.fixture(scope='session')
def root() -> pathlib.Path:
    return ROOT
