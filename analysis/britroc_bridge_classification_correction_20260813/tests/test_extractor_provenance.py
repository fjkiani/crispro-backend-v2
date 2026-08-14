"""Extractor provenance: recovered production script hash and INCOMPLETE headline."""
from conftest import RECOVERED_SCRIPT_EXPECTED, ROOT, load_json, sha256_file

SCRIPT_REL = '01_extractor_provenance/bridge_harvest.PRODUCTION.RECOVERED.py'
ITEM4_REL = '01_extractor_provenance/item4_extractor_provenance.json'


def test_recovered_script_hash():
    assert sha256_file(ROOT / SCRIPT_REL) == RECOVERED_SCRIPT_EXPECTED


def test_provenance_headline_incomplete():
    d = load_json(ITEM4_REL)
    assert d['PRODUCTION_EXTRACTION_CODE_PROVENANCE'] == 'INCOMPLETE'
    gh = d['git_history']
    commits = gh['commits_touching_path_on_audited_branch']
    assert [c['commit'] for c in commits] == [
        '974a746a28e22bf490dc0b42aba7b16bb4c292e5']
    assert gh['audited_ref_tip'] == '47ca7d218e3afa7585b0aee1f8ae4c7febf186bd'
