"""Every published .sha256 sidecar must verify against its target file."""
import pathlib

import pytest

from conftest import ROOT, sha256_file

SIDECARS = sorted(
    str(p.relative_to(ROOT))
    for p in list(ROOT.glob('*.sha256')) + list(ROOT.glob('*/*.sha256'))
)


def test_ten_sidecars_published():
    assert len(SIDECARS) == 10, f'expected 10 sidecars, found {len(SIDECARS)}: {SIDECARS}'


@pytest.mark.parametrize('rel', SIDECARS)
def test_sidecar_matches_target(rel):
    sc = ROOT / rel
    parts = sc.read_text().split()
    recorded = parts[0]
    target_name = parts[1] if len(parts) > 1 else None
    assert target_name, f'{rel}: sidecar does not name its target'
    target = sc.parent / target_name
    assert target.exists(), f'{rel}: target {target_name} missing'
    actual = sha256_file(target)
    assert recorded == actual, f'{rel}: recorded {recorded} != actual {actual}'
