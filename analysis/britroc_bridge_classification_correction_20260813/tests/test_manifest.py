"""The checksum manifest must be complete, accurate, and cover the whole tree."""
import pathlib

from conftest import ROOT, MANIFEST_EXCLUDED, sha256_file


def _manifest_rows():
    rows = []
    for line in (ROOT / 'CHECKSUM_MANIFEST.txt').read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        h, rel = line.split(None, 1)
        rows.append((h, rel.strip()))
    return rows


def test_manifest_exists():
    assert (ROOT / 'CHECKSUM_MANIFEST.txt').exists()


def test_manifest_hashes_match_files():
    rows = _manifest_rows()
    assert rows, 'manifest has no file rows'
    for h, rel in rows:
        p = ROOT / rel
        assert p.exists(), f'manifest lists missing file {rel}'
        assert sha256_file(p) == h, f'manifest hash mismatch for {rel}'


SKIP_DIRS = {'__pycache__', '.pytest_cache'}


def test_manifest_covers_every_published_file():
    listed = {rel for _, rel in _manifest_rows()}
    actual = set()
    for p in ROOT.rglob('*'):
        if p.is_file() and not (set(p.parts) & SKIP_DIRS):
            rel = str(p.relative_to(ROOT))
            if rel not in MANIFEST_EXCLUDED:
                actual.add(rel)
    missing = actual - listed
    extra = listed - actual
    assert not missing, f'files absent from manifest: {sorted(missing)}'
    assert not extra, f'manifest lists files not in tree: {sorted(extra)}'


def test_manifest_has_no_duplicate_rows():
    rows = _manifest_rows()
    rels = [rel for _, rel in rows]
    assert len(rels) == len(set(rels)), 'duplicate paths in manifest'
