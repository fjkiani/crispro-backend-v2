"""Gate 2 rebuild freeze: the frozen criteria file must not have moved."""
from conftest import FREEZE_EXPECTED, ROOT, sha256_file

FREEZE_REL = '02_gate2_freeze/item5_gate2_rebuild_freeze.json'


def test_freeze_hash_unchanged():
    assert sha256_file(ROOT / FREEZE_REL) == FREEZE_EXPECTED


def test_freeze_sidecar_agrees():
    recorded = (ROOT / '02_gate2_freeze/item5_gate2_rebuild_freeze.sha256')
    assert recorded.read_text().split()[0] == FREEZE_EXPECTED
