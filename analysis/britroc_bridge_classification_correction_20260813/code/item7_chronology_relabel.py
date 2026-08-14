#!/usr/bin/env python3
"""Item 7 - replace NO_PROTOCOL_DEVIATION_DETECTED with the weaker, accurate label and
publish EXECUTION_RECORD_COMPLETENESS = INCOMPLETE.

The 115-row ledger, the window x class cross-tab and the zero post-visibility ANALYTIC
count are RETAINED UNCHANGED. Only the inference drawn from them is weakened, and the
reasons the record is incomplete are enumerated with measurements.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import pathlib

LOCK = pathlib.Path('/mnt/results/addendum_bridge_lock')
F_JSON = LOCK / 'F_chronology' / 'F_post_freeze_diff_ledger.json'
F_ROWS = LOCK / 'F_chronology' / 'F_diff_ledger_rows.csv'
PROV = pathlib.Path('/mnt/results/addendum_correction/01_extractor_provenance'
                    '/item4_extractor_provenance.json')
TRANSCRIPT = pathlib.Path('/mnt/user-results/sessions/sess_ae8bd5ebf79b/execution_trace'
                          '/transcript.jsonl')
OUT = pathlib.Path('/mnt/results/addendum_correction/04_chronology')

OLD_LABEL = 'NO_PROTOCOL_DEVIATION_DETECTED'
NEW_LABEL = 'NO_POST_VISIBILITY_ANALYTIC_CHANGE_FOUND_IN_AVAILABLE_RECORD'


def sha(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    F = json.loads(F_JSON.read_text())
    prov = json.loads(PROV.read_text())

    now_bytes = TRANSCRIPT.stat().st_size
    now_lines = sum(1 for _ in open(TRANSCRIPT, 'rb'))
    growth = {
        'measured_record': str(TRANSCRIPT),
        'which_record_this_is': 'the append-only execution record of the audited session '
                               'sess_ae8bd5ebf79b, which is the record the F ledger was built '
                               'over. It is not the record of this correction cycle.',
        'the_correction_cycle_runs_in_a_separate_session': 'this cycle appends to a different '
                                                          'record which is outside the ledger '
                                                          'scope and is not counted as growth of '
                                                          'the audited record.',
        'measurement_series': [
            {'when': 'at F ledger extraction', 'bytes': 27965800, 'records': 29937},
            {'when': 'same session, snapshot 2', 'bytes': 27779570, 'records': 29737},
            {'when': 'same session, snapshot 3', 'bytes': 27625361, 'records': 29575},
            {'when': 'this correction cycle, measurement 4', 'bytes': 28118911,
             'records': 30107},
            {'when': 'this correction cycle, measurement 5', 'bytes': now_bytes,
             'records': now_lines},
        ],
        'note_on_series_order': 'snapshots 2 and 3 read smaller than snapshot 1 because they '
                               'were taken against a different mount view of the same '
                               'append-only file, not because the file shrank. They are '
                               'published rather than dropped.',
        'bytes_added_since_the_ledger_was_built': now_bytes - 27965800,
        'records_added_since_the_ledger_was_built': now_lines - 29937,
        'last_two_measurements_identical': bool(now_bytes == 28118911 and now_lines == 30107),
        'growth_appears_to_have_stopped': bool(now_bytes == 28118911 and now_lines == 30107),
        'what_this_supports': 'the ledger was built against a record that was still being '
                             'appended to. The tail has since stopped changing across two '
                             'consecutive measurements, but whether it is final cannot be '
                             'established from inside this session, so the ledger is complete '
                             'with respect to a snapshot, not with respect to a finished record.',
        'what_this_does_not_support': 'this is not evidence that a post-visibility analytic '
                                     'change exists. No such row was found in any snapshot '
                                     'measured.',
    }

    tac = prov.get('authorship_from_transcript', prov.get('transcript_authoring_calls', {}))
    reasons = [
        {'id': 'R1', 'reason': 'the record grew after the ledger was built',
         'measurement': f'+{now_bytes - 27965800} bytes and '
                        f'+{now_lines - 29937} records against the extraction snapshot',
         'independently_verifiable': True},
        {'id': 'R2', 'reason': 'the production extractor was never committed to version '
                              'control at any point in repository history',
         'measurement': 'git commits touching basename bridge_harvest.py = '
                        f"{prov.get('git_history', {}).get('commits_touching_basename')}",
         'independently_verifiable': True},
        {'id': 'R3', 'reason': 'the transcript payloads that authored the extractor are partly '
                              'elided, so the file cannot be reconstructed from the record even '
                              'though its final bytes were recovered from the published bundle',
         'measurement': f"{tac.get('n_truncated_payloads')} of "
                        f"{tac.get('n_calls')} payloads truncated, "
                        f"{tac.get('total_chars_elided')} characters elided",
         'independently_verifiable': True},
        {'id': 'R4', 'reason': 'every hash of the extractor was measured after execution, so '
                              'immutable execution is not established for it',
         'measurement': 'immutable_execution_established = '
                        f"{prov.get('headline', {}).get('immutable_execution_established')}",
         'independently_verifiable': True},
        {'id': 'R5', 'reason': 'the exact production invocation argv was not recorded',
         'measurement': 'shard count and BRIDGE_ONLY environment contract NOT_RECORDED. This '
                        'does not affect per-sample numerics because the per-sample code path '
                        'is shard-independent.',
         'independently_verifiable': True},
        {'id': 'R6', 'reason': 'two support artifacts named by the production run are not '
                              'recoverable',
         'measurement': 'bridge_egaf_map.json and RUNBOOK_britroc_harvest.md are absent from '
                        'the bundle, from git and from the accessible transcript payloads',
         'independently_verifiable': True},
        {'id': 'R7', 'reason': 'the per-sample output json files written by the production '
                              'harvest are not accessible from this session',
         'measurement': 'the bridge-session worker filesystems are not mounted here; only the '
                        'aggregated inventory csv survived into the bundle',
         'independently_verifiable': True},
        {'id': 'R8', 'reason': 'the script that produced the superseded 0.7283 estimator is '
                              'absent and no seed was stored with it',
         'measurement': 'the value survives only inside erbb2_focal_signal_v1.json under '
                        'out_of_fold.raw_erbb2_alone',
         'independently_verifiable': True},
        {'id': 'R9', 'reason': 'five executable files central to the bridge episode were never '
                              'in git',
         'measurement': 'bridge_harvest.py, push_bridge_results.sh, verify_remote_trees.py, '
                        'apply_manuscript_bridge_outcome.py, build_unavailable_receipt.py',
         'independently_verifiable': True},
    ]

    last_mod = tac.get('last_modification_index')
    if last_mod is None:
        last_mod = tac.get('last_modification_record_index')
    novis = tac.get('no_modification_after_first_holdout_visibility', {})
    first_vis = F['holdout_visibility']['first_holdout_measurement_record_index']
    favourable = {
        'finding': 'the last modification to the production extractor precedes the first '
                   'holdout measurement in the available record',
        'last_extractor_modification_record_index': last_mod,
        'first_holdout_measurement_record_index': first_vis,
        'bridge_episode_close_record_index': 15904,
        'holds': novis.get('holds'),
        'margin_in_records': None if last_mod is None else first_vis - last_mod,
        'strength': 'this is an absence-of-evidence result computed over an incomplete record. '
                    'It is consistent with no post-visibility change to the harness. It is not '
                    'proof of one, because the record it is computed over is incomplete for '
                    'reasons R1 to R9.',
        'new_this_cycle': True,
        'why_new': 'the F ledger scored file changes by visibility window but did not isolate '
                   'the extractor timeline, because at that time the extractor was believed '
                   'unrecoverable.',
    }

    out = {
        'artifact': 'correction_item7_chronology_relabel_v1',
        'directive_item': 7,
        'generated_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'scope': 'RELABEL_ONLY. No ledger row is added, removed, reclassified or rescored.',
        'label_change': {
            'retired_label': OLD_LABEL,
            'replacement_label': NEW_LABEL,
            'retired_label_location_in_source': 'verdict.confirmatory_run_status',
            'source_artifact': F_JSON.name,
            'source_artifact_sha256': sha(F_JSON),
            'why_the_retired_label_was_too_strong':
                'it asserts a property of the protocol. The evidence supports a property of the '
                'record: a search over the available record found no post-visibility analytic '
                'change. Those are different claims, and the record is incomplete.',
        },
        'execution_record_completeness': 'INCOMPLETE',
        'execution_record_completeness_reasons': reasons,
        'n_reasons': len(reasons),
        'transcript_growth': growth,
        'retained_unchanged_from_the_ledger': {
            'n_ledger_rows': F['ledger_summary']['n_rows'],
            'by_classification': F['ledger_summary']['by_classification'],
            'by_visibility_window': F['ledger_summary']['by_visibility_window'],
            'by_window_and_classification': F['ledger_summary']['by_window_and_classification'],
            'n_ANALYTIC_rows_after_holdout_visible':
                F['ledger_summary']['n_ANALYTIC_rows_after_holdout_visible'],
            'n_unclassified_in_episode': F['ledger_summary']['n_unclassified_in_episode'],
            'n_ledger_rows_in_episode': F['verdict']['n_ledger_rows_in_episode'],
            'n_ledger_rows_after_episode_excluded_from_verdict':
                F['verdict']['n_ledger_rows_after_episode_excluded_from_verdict'],
            'rows_csv': F_ROWS.name,
            'rows_csv_sha256': sha(F_ROWS),
            'statement': 'these counts are unchanged. The relabel weakens the inference, not '
                         'the evidence.',
        },
        'chronology_finding_retained': favourable,
        'what_the_new_label_means': {
            'label': NEW_LABEL,
            'meaning': 'every classifiable row in the bridge episode was classified, and none '
                       'of them is an ANALYTIC file change dated after the first holdout '
                       'measurement became visible in the record that is available. The record '
                       'that is available is incomplete.',
            'not_claimed': [
                'that no such change occurred',
                'that the measurement harness was frozen before execution',
                'that immutable execution was established',
                'anything about whether the bridge should have passed',
            ],
        },
        'interaction_with_the_other_verdict_fields': {
            'this_field_does_not_soften':
                'NORMALIZATION_SEGMENTATION_EQUIVALENCE and ERBB2_REFERENCE_VALUE_EQUIVALENCE '
                'fail on measured numerical evidence, not on record completeness. An incomplete '
                'execution record cannot rescue them and does not weaken them.',
            'this_field_does_not_strengthen':
                'the absence of a detected post-visibility change does not convert an '
                'implementation failure into a clean run.',
        },
    }

    p = OUT / 'item7_chronology_relabel.json'
    p.write_text(json.dumps(out, indent=2, default=str))
    h = sha(p)
    (OUT / 'item7_chronology_relabel.sha256').write_text(f'{h}  {p.name}\n')

    print('=' * 92)
    print('ITEM 7  CHRONOLOGY RELABEL')
    print('=' * 92)
    print(f'  retired      {OLD_LABEL}')
    print(f'  replacement  {NEW_LABEL}')
    print(f'  completeness INCOMPLETE with {len(reasons)} enumerated reasons R1-R{len(reasons)}')
    print(f"  ledger rows retained unchanged   "
          f"{out['retained_unchanged_from_the_ledger']['n_ledger_rows']}")
    print(f"  post-visibility ANALYTIC rows    "
          f"{out['retained_unchanged_from_the_ledger']['n_ANALYTIC_rows_after_holdout_visible']}")
    print(f"  transcript since ledger          "
          f"+{growth['bytes_added_since_the_ledger_was_built']} bytes, "
          f"+{growth['records_added_since_the_ledger_was_built']} records, "
          f"stopped={growth['growth_appears_to_have_stopped']}")
    print(f'  last extractor edit i={last_mod} < first holdout visibility i={first_vis}  '
          f"holds={favourable['holds']} margin={favourable['margin_in_records']}")
    print(f'  sha256 {h}')
    print(f'  written {p.name}')


if __name__ == '__main__':
    main()
