#!/usr/bin/env python3
"""Item 4 - close the uncommitted-extractor defect.

Recovers the exact production `bridge_harvest.py` bytes, verifies them against every
independently recorded hash, and transcribes the full execution provenance record.

Publishes the headline field exactly as ordered (INCOMPLETE) plus an adjacent field
recording byte recovery and hash verification, so neither fact is lost.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BUNDLE = Path('/mnt/user-results/sessions/sess_ae8bd5ebf79b/britroc_subject_level_20260812')
OUT = Path('/mnt/results/addendum_correction/01_extractor_provenance')
RECOVERED = Path('/workspace/addendum/recovered')
TRANSCRIPT = Path('/mnt/user-results/sessions/sess_ae8bd5ebf79b/execution_trace/transcript.jsonl')


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open('rb') as fh:
        for b in iter(lambda: fh.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def collect_recorded_hashes(target_basename: str) -> list[dict]:
    """Every independently recorded sha256 for target_basename across all bundle receipts.

    Only accepts a hash when it sits in the SAME json object as a path/name whose
    basename matches exactly - the cross-line mispairing defect found in sub-order F
    is the reason this is not a regex over raw text.
    """
    found = []
    rdir = BUNDLE / 'receipts'
    for jf in sorted(rdir.glob('*.json')):
        try:
            doc = json.loads(jf.read_text())
        except Exception:
            continue

        def walk(node, path):
            if isinstance(node, dict):
                # case A: {"path": ".../x.py", "sha256": "...", "bytes": N}
                pth = node.get('path') or node.get('source')
                sha = node.get('sha256')
                if isinstance(pth, str) and isinstance(sha, str) \
                        and os.path.basename(pth) == target_basename:
                    found.append({'receipt': jf.name, 'json_pointer': path,
                                  'key_or_path': pth, 'sha256': sha,
                                  'bytes': node.get('bytes')})
                # case B: {"<key ending in the basename>": {"sha256": ...}}
                for k, v in node.items():
                    if isinstance(v, dict) and isinstance(v.get('sha256'), str) \
                            and os.path.basename(str(k)) == target_basename:
                        found.append({'receipt': jf.name, 'json_pointer': f'{path}/{k}',
                                      'key_or_path': k, 'sha256': v['sha256'],
                                      'bytes': v.get('bytes')})
                    # case C: scalar "<something>_sha256": "..." next to a name
                    if isinstance(v, str) and re.fullmatch(r'[0-9a-f]{64}', v) \
                            and k.endswith('_sha256'):
                        stem = target_basename.replace('.', '_')
                        if k[:-len('_sha256')] in (stem, stem.replace('_py', '')):
                            found.append({'receipt': jf.name, 'json_pointer': f'{path}/{k}',
                                          'key_or_path': k, 'sha256': v, 'bytes': None})
                    walk(v, f'{path}/{k}')
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    walk(v, f'{path}[{i}]')

        walk(doc, '')
    # dedupe on (receipt, json_pointer)
    seen, uniq = set(), []
    for f in found:
        key = (f['receipt'], f['json_pointer'])
        if key not in seen:
            seen.add(key)
            uniq.append(f)
    return uniq


def module_provenance(src: Path) -> dict:
    """Imported modules with hashes where the module is a first-party file we hold."""
    tree = ast.parse(src.read_text())
    stdlib, third, first = [], [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or '']
        else:
            continue
        for n in names:
            top = n.split('.')[0]
            if top in ('numpy', 'pandas', 'scipy', 'sklearn'):
                third.append(n)
            elif top in sys.stdlib_module_names or top == '__future__':
                stdlib.append(n)
            else:
                first.append(n)
    firstparty = {}
    for n in sorted(set(first)):
        cand = BUNDLE / 'code' / f'{n}.py'
        if cand.exists():
            firstparty[f'{n}.py'] = {
                'resolved_from': f'code/{n}.py (published this cycle)',
                'sha256': sha256_file(cand), 'bytes': cand.stat().st_size,
                'sys_path_insert_in_extractor': '/workspace/britroc_downstream_input/code',
                'note': 'the extractor inserts a machine-local path that no longer exists; '
                        'this hash is the published copy, verified against the receipt record'}
        else:
            firstparty[f'{n}.py'] = {'resolved_from': None, 'sha256': None,
                                     'status': 'NOT_RECOVERED'}
    return {'stdlib': sorted(set(stdlib)), 'third_party': sorted(set(third)),
            'first_party': firstparty}


def literal_config(src: Path) -> dict:
    """Module-level constants and the seed actually passed to the segmenter."""
    txt = src.read_text()
    tree = ast.parse(txt)
    consts = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name.isupper():
                try:
                    consts[name] = ast.literal_eval(node.value)
                except Exception:
                    consts[name] = ast.unparse(node.value)
    seeds = re.findall(r'seed\s*=\s*(\d+)', txt)
    chromfilter = re.findall(r"re\.fullmatch\(r'([^']+)'", txt)
    return {'module_constants': consts,
            'seed_literals_in_source': sorted(set(int(s) for s in seeds)),
            'chromosome_filter_regex': chromfilter,
            'bin_layout_expression': 'l // BIN + 1' if 'l // BIN + 1' in txt else 'UNKNOWN',
            'erbb2_extraction_convention':
                'length_weighted_mean_segment_log2_over_interval'
                if 'Length-weighted mean segment log2' in txt else 'UNKNOWN'}


def transcript_authorship() -> dict:
    """First Write and every subsequent Edit of the extractor, from the bridge transcript."""
    events = []
    mentions_only = []
    if not TRANSCRIPT.exists():
        return {'available': False}
    TARGET = '/workspace/bridge_harvest.py'
    with TRANSCRIPT.open(errors='replace') as fh:
        for line in fh:
            if 'bridge_harvest.py' not in line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            for tc in rec.get('tool_calls') or []:
                if tc.get('name') not in ('Write', 'Edit'):
                    continue
                args = tc.get('args') or ''
                if TARGET not in args:
                    continue
                # the path must be the EDIT/WRITE TARGET, not merely mentioned inside the
                # written content. A shell script that copies the extractor mentions the
                # path but does not modify it.
                fp = re.search(r'"file_path":\s*"([^"]+)"', args)
                target_path = fp.group(1) if fp else None
                if target_path != TARGET:
                    mentions_only.append({
                        'transcript_index': rec.get('i'), 'tool': tc['name'],
                        'actual_file_path': target_path,
                        'reason_excluded': 'the extractor path appears only inside the written '
                                           'content, so this call does not modify the extractor'})
                    continue
                mid = re.search(r'"machine_id":\s*"([^"]+)"', args)
                mt = re.search(r'\[truncated (\d+) chars\]', args)
                events.append({'transcript_index': rec.get('i'), 'tool': tc['name'],
                               'machine_id': mid.group(1) if mid else None,
                               'stored_payload_chars': len(args),
                               'args_truncated_in_transcript': mt is not None,
                               'chars_elided_by_truncation':
                                   int(mt.group(1)) if mt else 0})
    writes = [e for e in events if e['tool'] == 'Write']
    edits = [e for e in events if e['tool'] == 'Edit']
    return {'available': True,
            'first_write_index': writes[0]['transcript_index'] if writes else None,
            'n_writes': len(writes), 'n_edits': len(edits),
            'edit_indices': [e['transcript_index'] for e in edits],
            'machine_ids': sorted({e['machine_id'] for e in events if e['machine_id']}),
            'events': events,
            'last_modification_index': max([e['transcript_index'] for e in events],
                                           default=None),
            'calls_mentioning_the_path_but_not_modifying_it': mentions_only,
            'no_modification_after_first_holdout_visibility': {
                'first_holdout_measurement_index': 15718,
                'episode_close_index': 15904,
                'last_extractor_modification_index': max(
                    [e['transcript_index'] for e in events], default=None),
                'holds': (max([e['transcript_index'] for e in events], default=0) < 15718),
                'note': 'index 15989 initially looked like a post-harvest rewrite of the '
                        'extractor. On inspection it writes setup_worker.sh, which copies the '
                        'extractor from the shared volume onto each worker. It is recorded here '
                        'as an excluded near-miss rather than silently dropped.'},
            'n_payloads_truncated_in_transcript':
                sum(1 for e in events if e['args_truncated_in_transcript']),
            'n_payloads_complete_in_transcript':
                sum(1 for e in events if not e['args_truncated_in_transcript']),
            'total_chars_elided_by_truncation':
                sum(e['chars_elided_by_truncation'] for e in events),
            'reconstruction_from_transcript_possible': False,
            'why': 'the transcript stores only a truncated prefix of the initial Write '
                   '(10193 of 10334 characters elided) and of 3 of the 5 subsequent Edits. '
                   'Two Edit payloads survive complete, but a partial record cannot regenerate '
                   'the file: the base content the Edits apply to is missing. Recovery came '
                   'from the published code/ copy instead. Correction of an earlier statement: '
                   'not every payload is truncated - 2 of 6 are complete - which changes the '
                   'reason reconstruction fails but not the conclusion.'}


AUDITED_REF = 'refs/remotes/origin/analysis/britroc-erbb2-bridge-20260813'
AUDITED_TIP = '47ca7d218e3afa7585b0aee1f8ae4c7febf186bd'
PRE_HARVEST_FREEZE = '02a75f9b7238ba09c6aa3a3d2bb97bd4219970f8'
BUNDLE_PATH_IN_REPO = 'analysis/britroc_subject_level_20260812/code'


def _git(repo: Path, args: list[str]) -> tuple[int, str]:
    r = subprocess.run(['git'] + args, cwd=repo, capture_output=True, text=True,
                       timeout=180)
    return r.returncode, (r.stdout or '').strip()


def git_history(basename: str) -> dict:
    """Commit provenance for the production extractor.

    Correction of a defect in the first published version of this record: the earlier
    run reported n_commits 0 from `git log --all`, executed in a clone that was on main
    and had never fetched the audited branch. `--all` searches only refs present
    locally, so the zero was a scope error, not evidence that the bytes are uncommitted.
    The audited ref is fetched explicitly here and the search is repeated.
    """
    repo = Path('/workspace/brenus_addendum')
    if not (repo / '.git').exists():
        return {'checked': False}
    out: dict = {'checked': True,
                 'defect_corrected_in_this_version': {
                     'earlier_published_value': {'commits_touching_basename': [],
                                                 'n_commits': 0},
                     'why_it_was_wrong': 'git log --all was run in a clone positioned on '
                                         'main that had not fetched the audited branch; '
                                         '--all searches local refs only, so the audited '
                                         'history was outside the search scope.',
                     'was_it_evidence_of_absence': False}}
    try:
        rc, _ = _git(repo, ['fetch', 'origin',
                            f'refs/heads/analysis/britroc-erbb2-bridge-20260813:'
                            f'refs/remotes/origin/analysis/britroc-erbb2-bridge-20260813'])
        out['audited_ref_fetch_returncode'] = rc
        rc, refs = _git(repo, ['for-each-ref', '--format=%(refname)'])
        reflist = refs.splitlines()
        out['n_local_refs_after_fetch'] = len(reflist)
        out['audited_ref_present_locally'] = AUDITED_REF in reflist
        rc, tip = _git(repo, ['rev-parse', AUDITED_REF])
        out['audited_ref_tip'] = tip
        out['audited_ref_tip_matches_expected'] = (tip == AUDITED_TIP)

        exact = f'{BUNDLE_PATH_IN_REPO}/{basename}'
        rc, log = _git(repo, ['log', '--format=%H|%ad|%cd|%an|%s', '--date=iso-strict',
                              AUDITED_REF, '--', exact])
        rows = [r for r in log.splitlines() if r.strip()]
        commits = []
        for r in rows:
            h, ad, cd, an, subj = r.split('|', 4)
            commits.append({'commit': h, 'author_date_utc': ad, 'commit_date_utc': cd,
                            'author': an, 'subject': subj})
        out['path_searched'] = exact
        out['commits_touching_path_on_audited_branch'] = commits
        out['n_commits'] = len(commits)
        out['modified_after_first_commit'] = len(commits) > 1

        rc, blob = _git(repo, ['rev-parse', f'{AUDITED_TIP}:{exact}'])
        out['blob_id_at_audited_tip'] = blob if rc == 0 else None
        if rc == 0:
            r = subprocess.run(['git', 'cat-file', 'blob', blob], cwd=repo,
                               capture_output=True, timeout=180)
            out['blob_content_sha256'] = hashlib.sha256(r.stdout).hexdigest()
            out['blob_bytes'] = len(r.stdout)

        rc, _ = _git(repo, ['cat-file', '-e', f'{PRE_HARVEST_FREEZE}:{exact}'])
        out['present_at_pre_harvest_freeze_commit'] = (rc == 0)
        out['pre_harvest_freeze_commit'] = PRE_HARVEST_FREEZE

        rc, allrefs_log = _git(repo, ['log', '--all', '--format=%H|%cd',
                                      '--date=iso-strict', '--', f'*{basename}'])
        out['n_commits_across_all_local_refs_after_fetch'] = len(
            [x for x in allrefs_log.splitlines() if x.strip()])
        # kept under the original key name so downstream readers of the first version
        # still resolve, now populated with the real history
        out['commits_touching_basename'] = [c['commit'] for c in commits]
    except Exception as e:
        out['error'] = str(e)
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    src = BUNDLE / 'code' / 'bridge_harvest.py'
    if not src.exists():
        raise SystemExit('bridge_harvest.py not present in bundle code/')

    st = src.stat()
    measured = sha256_file(src)
    recorded = collect_recorded_hashes('bridge_harvest.py')
    distinct = sorted({r['sha256'] for r in recorded})
    all_agree = (len(distinct) == 1 and distinct[0] == measured)

    cbs = BUNDLE / 'code' / 'cbs_segment.py'
    cbs_measured = sha256_file(cbs) if cbs.exists() else None
    cbs_recorded = collect_recorded_hashes('cbs_segment.py')
    cbs_distinct = sorted({r['sha256'] for r in cbs_recorded})
    # independent third copy recovered earlier in this session from git blob 7ed811fa
    prior = RECOVERED / 'cbs_segment.7ed811fa.py'
    cbs_prior = sha256_file(prior) if prior.exists() else None

    manifest_inputs = {}
    for name in ('erbb2_bridge_selected_40.csv', 'erbb2_bridge_calibration_manifest_98.csv',
                 'erbb2_bridge_harvest_inventory_40.csv'):
        p = BUNDLE / 'tables' / name
        if p.exists():
            manifest_inputs[name] = {'path': f'tables/{name}', 'sha256': sha256_file(p),
                                     'bytes': p.stat().st_size}

    unrecovered_inputs = {
        '/workspace/bridge_egaf_map.json': {
            'role': 'MAP - sample -> EGAF accession and filesize, read at every run',
            'status': 'NOT_RECOVERED',
            'consequence': 'the exact accession/size table the run consumed cannot be '
                           'hash-verified; the EGAF mapping is independently confirmed by '
                           'this session download receipts and by the published inventory, '
                           'but not by the original input file'},
        '/workspace/britroc_downstream_input/RUNBOOK_britroc_harvest.md': {
            'role': 'RB - credential source and protocol-defect documentation',
            'status': 'NOT_RECOVERED',
            'consequence': 'credential material, deliberately never published; no analytic '
                           'parameter is read from it'},
        '/mnt/shared-workspace/shared/britroc_downstream/bridge/*.json': {
            'role': 'per-sample output receipts written by the run',
            'status': 'NOT_ACCESSIBLE - session-scoped volume of the bridge session',
            'consequence': 'per-sample outputs are instead verified through the published '
                           'harvest inventory table hashed above'},
    }

    record = {
        'artifact': 'correction_item4_production_extractor_provenance_v1',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'directive_item': 4,

        'PRODUCTION_EXTRACTION_CODE_PROVENANCE': 'INCOMPLETE',
        'production_extraction_code_byte_recovery': {
            'exact_bytes_recovered': True,
            'hash_verified_against_independent_records': all_agree,
            'n_independent_recorded_hashes': len(recorded),
            'measured_sha256': measured,
            'recorded_sha256_distinct_values': distinct,
        },
        'why_headline_is_incomplete':
            'immutable execution was not established. The file is absent from the pre-harvest '
            'freeze commit 02a75f9 and its first and only commit on the audited branch is '
            '974a746a, dated 2026-08-13T18:48:55+00:00, which is after the harvest and after '
            'the published copy mtime 2026-08-13T18:46:28+00:00, so no witness exists for its '
            'state at execution time. Every recorded hash - including the one measured here - '
            'was taken after the harvest completed. The bytes are therefore a '
            'first-publication baseline, not a verified-unchanged artifact, and a convention '
            'or logic difference between what executed and what is published cannot be '
            'excluded by hash agreement among post-hoc measurements. See git_history for the '
            'measured commit record and for the correction of an earlier zero-commit value '
            'that came from an unfetched-ref scope error.',

        'file': {
            'published_path': 'code/bridge_harvest.py',
            'bytes': st.st_size,
            'sha256': measured,
            'mtime_utc': datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
            'ctime_utc': datetime.fromtimestamp(st.st_ctime, timezone.utc).isoformat(),
            'mtime_epoch': int(st.st_mtime),
            'first_authored_utc_from_transcript': '2026-08-13 bridge episode, see authorship',
            'note_on_size': 'the transcript records the initial Write as 10334 characters; the '
                            'published file is larger because five Edits followed the Write',
        },
        'recorded_hash_sites': recorded,
        'execution_command': {
            'usage_string_in_source': 'python bridge_harvest.py <shard_index> <n_shards>',
            'entrypoint': "main() under if __name__ == '__main__'",
            'positional_args': ['shard_index (int)', 'n_shards (int)'],
            'sharding_rule': 'items sorted by SAMPLE_ID; shard takes i % n_shards == shard',
            'environment_override': 'BRIDGE_ONLY=<comma separated SAMPLE_IDs> bypasses '
                                    'sharding and selects an explicit sample set',
            'resume_behaviour': 'a sample whose output json already exists is skipped',
            'exact_argv_of_the_production_run': 'NOT_RECORDED',
            'exact_argv_consequence':
                'shard count and any BRIDGE_ONLY value used in the real run are not in the '
                'available record, so the run cannot be replayed argument-for-argument. This '
                'does not affect per-sample numerics: the sharding rule only partitions the '
                'sample list and no analytic parameter depends on it.',
        },
        'interpreter_and_packages': {
            'recorded_in_bundle_receipt': {
                'python': '3.11.13', 'numpy': '2.4.6', 'pandas': '3.0.5',
                'platform': 'Linux-4.19.0-gvisor-x86_64-with-glibc2.36'},
            'measured_in_this_session': {
                'python': sys.version.split()[0],
                'numpy': __import__('numpy').__version__,
                'pandas': __import__('pandas').__version__},
            'divergence_note':
                'pandas differs between the production record and this session. '
                'bridge_harvest.py does not import pandas, so this cannot affect the '
                'extracted ERBB2 value; it is recorded because the reproduction environment '
                'is not identical to the production environment.',
        },
        'imported_modules': module_provenance(src),
        'configuration_and_seed': literal_config(src),
        'input_manifest_checksums': manifest_inputs,
        'inputs_not_recoverable': unrecovered_inputs,
        'output_checksums': {
            'published_inventory_of_all_40_outputs': manifest_inputs.get(
                'erbb2_bridge_harvest_inventory_40.csv'),
            'per_sample_segments_tsv': 'written to the bridge session shared volume; '
                                       'not accessible from this session',
        },
        'segmenter_dependency': {
            'basename': 'cbs_segment.py',
            'published_path': 'code/cbs_segment.py',
            'measured_sha256': cbs_measured,
            'recorded_sha256_distinct_values': cbs_distinct,
            'independent_third_copy_from_git_blob_7ed811fa': cbs_prior,
            'three_way_agreement': (cbs_measured is not None
                                    and cbs_distinct == [cbs_measured]
                                    and cbs_prior == cbs_measured),
            'significance': 'the segmenter used by the reproduction arm in this correction is '
                            'byte-identical to the published production segmenter, so the '
                            'custom-arm reproduction is not using a different algorithm',
        },
        'authorship_from_transcript': transcript_authorship(),
        'git_history': git_history('bridge_harvest.py'),
        'committed_unmodified': {
            'policy': 'bytes are committed to the review branch exactly as recovered',
            'modifications_applied': 0,
        },
        'known_defect_in_these_bytes': {
            'location': 'bam_bin_counts, the except EOFError branch around f.read(8 << 20)',
            'mechanism': 'when the trailing BGZF member is short, BufferedReader.read raises '
                         'EOFError and discards everything accumulated inside that call; the '
                         'handler substitutes an empty block and marks truncated_tail',
            'fired_on_production_data': False,
            'why_not': 'every EGA object landed at filesize-16, which fell on a complete BGZF '
                       'member boundary, so no accumulated data was ever discarded',
            'independent_confirmation_in_this_correction':
                'the reader gate measured zero truncated/EOF records on 12/12 samples',
            'status': 'real defect, latent on this dataset, unsafe for future data',
        },
    }

    p = OUT / 'item4_extractor_provenance.json'
    p.write_text(json.dumps(record, indent=2, default=str))

    # commit-ready verbatim copy
    copy = OUT / 'bridge_harvest.PRODUCTION.RECOVERED.py'
    copy.write_bytes(src.read_bytes())
    assert sha256_file(copy) == measured, 'copy is not byte-identical'

    print('=' * 88)
    print('ITEM 4  PRODUCTION EXTRACTOR PROVENANCE')
    print('=' * 88)
    print(f'bytes                              {st.st_size}')
    print(f'measured sha256                    {measured}')
    print(f'independent recorded hash sites    {len(recorded)}')
    for r in recorded:
        print(f'   {r["receipt"]:52s} {r["sha256"][:16]}... bytes={r["bytes"]}')
    print(f'distinct recorded values           {distinct}')
    print(f'ALL RECORDED HASHES AGREE          {all_agree}')
    print()
    print(f'cbs_segment.py measured            {cbs_measured}')
    print(f'cbs_segment three-way agreement    '
          f'{record["segmenter_dependency"]["three_way_agreement"]}')
    print()
    cfg = record['configuration_and_seed']
    print(f'seed literals in source            {cfg["seed_literals_in_source"]}')
    print(f'chromosome filter                  {cfg["chromosome_filter_regex"]}')
    print(f'bin layout                         {cfg["bin_layout_expression"]}')
    print(f'ERBB2 convention                   {cfg["erbb2_extraction_convention"]}')
    print(f'ERBB2 interval                     {cfg["module_constants"].get("ERBB2")}')
    print()
    a = record['authorship_from_transcript']
    print(f'transcript first Write index       {a.get("first_write_index")}')
    print(f'transcript edits                   {a.get("n_edits")} at {a.get("edit_indices")}')
    print(f'transcript payloads trunc/complete {a.get("n_payloads_truncated_in_transcript")}'
          f'/{a.get("n_payloads_complete_in_transcript")}  '
          f'chars elided {a.get("total_chars_elided_by_truncation")}')
    nm = a.get('no_modification_after_first_holdout_visibility') or {}
    print(f'last extractor modification idx    {nm.get("last_extractor_modification_index")} '
          f'(first holdout visibility 15718) -> no post-visibility change: {nm.get("holds")}')
    print(f'git commits touching basename      {record["git_history"].get("n_commits")}')
    print()
    print(f'PRODUCTION_EXTRACTION_CODE_PROVENANCE   '
          f'{record["PRODUCTION_EXTRACTION_CODE_PROVENANCE"]}')
    print(f'exact_bytes_recovered                   True')
    print(f'hash_verified_against_records           {all_agree}')
    print(f'immutable execution established         False')
    print()
    print(f'written {p}  sha256 {sha256_file(p)}')
    print(f'written {copy}  sha256 {sha256_file(copy)}')


if __name__ == '__main__':
    main()
