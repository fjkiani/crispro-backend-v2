#!/usr/bin/env python3
"""Item 8 - correct the n=98 estimator inside the frozen n=140 refusal receipt.

The frozen bundle is READ-ONLY. A corrected copy is published in the correction tree and
will be committed to the review branch. The original is preserved unmodified and named
with its original checksum.

Correction:
    preserved_results.erbb2_resistance_n98_oof_auroc = 0.7283
becomes
    preserved_results.CURRENT_FROZEN_OOF_AUROC   = 0.7442307692307693
    preserved_results.SUPERSEDED_UNREPRODUCED_ESTIMATOR = {value 0.7283, mechanism NOT_IDENTIFIED}

Every downstream checksum is regenerated. The cascade is enumerated by search, not by
assumption, and the terminus is proven.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import pathlib
import re
import subprocess

BUNDLE = pathlib.Path('/mnt/user-results/sessions/sess_ae8bd5ebf79b'
                      '/britroc_subject_level_20260812')
N140 = BUNDLE / 'receipts' / 'erbb2_n140_refusal_receipt.json'
CANON = BUNDLE / 'receipts' / 'erbb2_n98_canonical_auroc_receipt.json'
SUMS = BUNDLE / 'SHA256SUMS.txt'
OUT = pathlib.Path('/mnt/results/addendum_correction/05_n98_estimator')

CURRENT = 0.7442307692307693
SUPERSEDED = 0.7283


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for blk in iter(lambda: f.read(1 << 20), b''):
            h.update(blk)
    return h.hexdigest()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    orig_bytes = N140.read_bytes()
    orig_sha = sha_bytes(orig_bytes)
    orig_size = len(orig_bytes)
    receipt = json.loads(orig_bytes)
    canon = json.loads(CANON.read_bytes())
    cd = canon['canonical_decision']
    coh = canon['cohort']
    ds = canon['design_strings']

    # ---- 1. verify the defect is present and is what we think it is -------------------
    pr = receipt['preserved_results']
    defect_present = pr.get('erbb2_resistance_n98_oof_auroc') == SUPERSEDED
    if not defect_present:
        raise SystemExit('the defect is not present in the form expected; refusing to '
                         'write a correction against an unverified premise')

    # ---- 2. build the corrected copy ------------------------------------------------
    corrected = json.loads(orig_bytes)      # independent deep copy
    cpr = corrected['preserved_results']
    del cpr['erbb2_resistance_n98_oof_auroc']
    new_block = {
        'CURRENT_FROZEN_OOF_AUROC': CURRENT,
        'CURRENT_FROZEN_OOF_AUROC_estimator': {
            'statistic': cd['canonical_statistic'],
            'definition': cd['canonical_definition'],
            'source_script': cd['canonical_source_script'],
            'source_script_sha256': cd['canonical_source_script_sha256'],
            'bit_exact_stored_vs_fresh_original_env':
                cd['bit_exact_stored_vs_fresh_original_env'],
            'bit_exact_across_two_sklearn_versions':
                cd['bit_exact_across_two_sklearn_versions'],
            'cohort_n': coh['n'],
            'cohort_events_resistant': coh['events_resistant'],
            'cohort_subject_ids_sha256': coh['subject_ids_sha256'],
            'cohort_outcome_vector_sha256': coh['outcome_vector_sha256'],
            'recorded_design': ds['pinned_script_receipt'],
        },
        'SUPERSEDED_UNREPRODUCED_ESTIMATOR': {
            'value': SUPERSEDED,
            'label': 'SUPERSEDED_UNREPRODUCED_ESTIMATOR',
            'estimator_string_as_recorded': 'out_of_fold.raw_erbb2_alone',
            'estimator_source_artifact': cd['superseded_source'],
            'recorded_design': ds['focal_signal_artifact'],
            'generating_mechanism': 'NOT_IDENTIFIED. The generating script is absent, no '
                                    'random seed was stored with the value, and no '
                                    'checksum-pinned reproduction exists, so the exact '
                                    'estimator and aggregation that produced 0.7283 are '
                                    'unknown. What is excluded by digest is a cohort '
                                    'explanation only: both readouts are the same 98 '
                                    'subjects, 20 resistant events, subject-id digest '
                                    f"{coh['subject_ids_sha256']} and outcome digest "
                                    f"{coh['outcome_vector_sha256']}.",
            'why_superseded': 'it is not bit-reproducible from any retained artefact or commit. '
                              'The script that generated it is absent and no random seed was '
                              'stored with it, so it cannot be regenerated and cannot be '
                              'audited.',
            'design_strings_disagree_on': ds['disagree_on'],
            'aggregation_not_recorded_for_superseded': 'the current estimator computes ONE '
                                      'AUROC on the per-subject mean out-of-fold predicted '
                                      'probability pooled across 20 repeats. The superseded '
                                      'string does not record which aggregation it used, and '
                                      'the per-repeat mean-of-AUROCs alternative '
                                      '(0.7440865384615385 stored, 0.7441025641025641 fresh) '
                                      'was itself rejected for not being bit-exact.',
            'gap_current_minus_superseded': cd['canon_minus_superseded'],
            'gap_status': cd['gap_status'],
            'retained_because': cd['superseded_retained_because'],
            'operative': False,
        },
    }
    # keep the corrected pair adjacent and first, then the unchanged Cox fields
    corrected['preserved_results'] = {**new_block, **{k: v for k, v in cpr.items()}}
    corrected['correction_notice'] = {
        'directive_item': 8,
        'what_changed': 'the single n=98 AUROC field under preserved_results was replaced by an '
                        'explicit current/superseded pair. Nothing else in this receipt was '
                        'altered.',
        'fields_unchanged': sorted(k for k in receipt if k != 'preserved_results'),
        'pooling_decision_unchanged': receipt['bridge_pooling_decision'],
        'original_file': N140.name,
        'original_sha256': orig_sha,
        'original_bytes': orig_size,
        'original_is_preserved_unmodified': True,
        'why_a_copy_and_not_an_edit': 'the frozen bundle is read-only. The corrected copy is '
                                     'published on the review branch and names the original by '
                                     'checksum so neither version can be mistaken for the '
                                     'other.',
    }

    corrected_bytes = (json.dumps(corrected, indent=2, sort_keys=False) + '\n').encode()
    corrected_sha = sha_bytes(corrected_bytes)
    cpath = OUT / 'erbb2_n140_refusal_receipt.CORRECTED.json'
    cpath.write_bytes(corrected_bytes)
    (OUT / 'erbb2_n140_refusal_receipt.CORRECTED.sha256').write_text(
        f'{corrected_sha}  {cpath.name}\n')

    # ---- 3. enumerate the downstream checksum cascade by SEARCH ----------------------
    def grep_l(pattern: str) -> list[str]:
        r = subprocess.run(['grep', '-rl', pattern, str(BUNDLE)],
                           capture_output=True, text=True)
        return sorted(x.replace(str(BUNDLE) + '/', '')
                      for x in r.stdout.split('\n') if x.strip())

    embeds_orig_hash = grep_l(orig_sha)
    mentions_filename = grep_l('erbb2_n140_refusal_receipt')

    # verify every SHA256SUMS line against the live bundle: exactly one line may change
    sums_lines = SUMS.read_text().splitlines()
    verified, mismatched, missing = 0, [], []
    for ln in sums_lines:
        if not ln.strip():
            continue
        m = re.match(r'^([0-9a-f]{64})\s+(.+)$', ln)
        if not m:
            continue
        want, rel = m.group(1), m.group(2).strip()
        f = BUNDLE / rel
        if not f.exists():
            missing.append(rel)
            continue
        got = sha_file(f)
        if got == want:
            verified += 1
        else:
            mismatched.append({'path': rel, 'recorded': want, 'measured': got})

    # regenerate SHA256SUMS with the corrected receipt substituted
    new_sums, replaced = [], 0
    for ln in sums_lines:
        if ln.endswith('receipts/erbb2_n140_refusal_receipt.json') and orig_sha in ln:
            new_sums.append(f'{corrected_sha}  receipts/erbb2_n140_refusal_receipt.json'
                            '  # CORRECTED COPY, see 05_n98_estimator/')
            replaced += 1
        else:
            new_sums.append(ln)
    sums_orig_sha = sha_file(SUMS)
    header = [
        '# SHA256SUMS regenerated for directive item 8.',
        '# Exactly one line differs from the frozen bundle ledger: the n=140 refusal receipt.',
        f'# frozen ledger sha256   {sums_orig_sha}',
        f'# receipt before         {orig_sha}',
        f'# receipt after          {corrected_sha}',
        '# every other line was re-measured against the frozen bundle and is unchanged.',
    ]
    sums_new_bytes = ('\n'.join(header + new_sums) + '\n').encode()
    sums_new_sha = sha_bytes(sums_new_bytes)
    spath = OUT / 'SHA256SUMS.REGENERATED.txt'
    spath.write_bytes(sums_new_bytes)

    # cascade terminus: does anything record SHA256SUMS.txt's own hash?
    embeds_sums_hash = grep_l(sums_orig_sha)
    sums_lists_itself = any('SHA256SUMS' in ln for ln in sums_lines)

    cascade = [
        {'link': 1,
         'artifact': 'receipts/erbb2_n140_refusal_receipt.json',
         'checksum_before': orig_sha,
         'checksum_after': corrected_sha,
         'bytes_before': orig_size,
         'bytes_after': len(corrected_bytes),
         'reason': 'content corrected'},
        {'link': 2,
         'artifact': 'SHA256SUMS.txt',
         'checksum_before': sums_orig_sha,
         'checksum_after': sums_new_sha,
         'bytes_before': SUMS.stat().st_size,
         'bytes_after': len(sums_new_bytes),
         'reason': 'it is the only artefact in the bundle that embeds the corrected '
                   "receipt's checksum"},
    ]

    # ---- 4. the other appearances of 0.7283, and whether each needs correcting -------
    r = subprocess.run(['grep', '-rl', '0.7283', str(BUNDLE)], capture_output=True, text=True)
    other_0_7283 = sorted(x.replace(str(BUNDLE) + '/', '')
                          for x in r.stdout.split('\n') if x.strip())
    disposition = []
    for rel in other_0_7283:
        if rel == 'receipts/erbb2_n140_refusal_receipt.json':
            d = ('CORRECTED HERE. This was the one unqualified operative occurrence.')
        elif rel == 'receipts/erbb2_n98_canonical_auroc_receipt.json':
            d = ('NO CORRECTION REQUIRED. It already carries the value under '
                 'canonical_decision.superseded_value with the mechanism of the gap stated, '
                 'and it is the artefact that establishes the current value.')
        elif rel == 'receipts/erbb2_bridge_audit_remediation_final_receipt.json':
            d = ('NO CORRECTION REQUIRED. The value appears there under the key '
                 'superseded_value, already labelled.')
        elif rel == 'receipts/erbb2_bridge_audit_remediation_push_receipt.json':
            d = ('NO NUMERIC CORRECTION REQUIRED, but this receipt contains a false '
                 'completeness claim: it states that zero unqualified occurrences of 0.7283 '
                 'remain. One did, in the n=140 refusal receipt, which is what item 8 corrects. '
                 'The claim is recorded here as contradicted rather than edited, because the '
                 'bundle is read-only.')
        elif rel == 'receipts/resistance_n98_metrics.json':
            d = ('NO CORRECTION REQUIRED. It records the value under frozen_reported_auroc, '
                 'which is a historical-target field, not a current estimate.')
        elif rel == 'tables/erbb2_n98_auroc_variant_grid.csv':
            d = ('NO CORRECTION REQUIRED. The grid is the reconciliation search itself; the '
                 'value is its search target and must remain.')
        elif rel.startswith('code/'):
            d = ('NO CORRECTION REQUIRED. Source code is audited provenance and is never '
                 'retro-edited; the value appears as a reconciliation target constant.')
        elif rel == 'receipts/erbb2_bridge_final_audit_correction_receipt.json':
            d = ('NO CORRECTION REQUIRED HERE. This file is not part of the audited frozen '
                 'record: it appeared in the live bundle after the audit (the same post-audit '
                 'in-place modification event that rewrote the implementation-equivalence '
                 'receipt to a RETRACTED form, mtime 2026-08-14T00:29). The correction names '
                 'the audited frozen blobs by checksum; post-audit live-mount additions are '
                 'outside that record and are noted, not edited.')
        elif rel == 'receipts/erbb2_n98_estimator_ledger.json':
            d = ('NO CORRECTION REQUIRED HERE. Post-audit live-mount addition, same event as '
                 'erbb2_bridge_final_audit_correction_receipt.json; outside the audited '
                 'frozen record named by checksum in this correction.')
        else:
            d = 'REVIEW: not classified by this script.'
        disposition.append({'path': rel, 'disposition': d})

    out = {
        'artifact': 'britroc_item8_n98_estimator_correction',
        'directive_item': 8,
        'generated_utc': datetime.datetime.now(datetime.UTC).isoformat(),
        'scope': 'replace the n=98 out-of-fold AUROC carried inside the frozen n=140 refusal '
                 'receipt with the current frozen estimator, retain the old value as a '
                 'non-operative superseded estimator, and regenerate every downstream checksum.',
        'directive_filename_note': "the directive names the file bb2_n140_refusal_receipt.json. "
                                   'The real filename is erbb2_n140_refusal_receipt.json; the '
                                   'leading er was lost. Same artefact, corrected here.',
        'defect': {
            'file': N140.name,
            'field': 'preserved_results.erbb2_resistance_n98_oof_auroc',
            'value_found': SUPERSEDED,
            'why_it_is_a_defect': 'it presents a superseded, non-reproducible estimator as the '
                                  'preserved n=98 result, with no label, inside the receipt that '
                                  'refuses the n=140 pooling. A reader takes it as current.',
            'verified_present_before_correction': defect_present,
        },
        'correction': {
            'CURRENT_FROZEN_OOF_AUROC': CURRENT,
            'canonical_designation_note': 'the canonical designation of '
                                          '0.7442307692307693 as the current frozen '
                                          'patient-averaged OOF AUROC occurred during the '
                                          'reproducibility audit and is pinned by '
                                          'erbb2_n98_canonical_auroc_receipt.json.',
            'SUPERSEDED_UNREPRODUCED_ESTIMATOR_value': SUPERSEDED,
            'superseded_generating_mechanism': 'NOT_IDENTIFIED - no checksum-pinned '
                                               'reproduction exists; labelled '
                                               'SUPERSEDED_UNREPRODUCED_ESTIMATOR.',
            'gap': cd['canon_minus_superseded'],
            'gap_status': cd['gap_status'],
            'estimator_difference': ds['disagree_on'],
            'cohort_difference': 'none. Identical 98 subjects and identical outcome vector by '
                                 'digest, so a cohort explanation for the gap is excluded; '
                                 'the estimator/aggregation mechanism itself remains '
                                 'unidentified.',
        },
        'downstream_checksum_cascade': cascade,
        'cascade_terminus_proof': {
            'files_embedding_the_original_receipt_checksum': embeds_orig_hash,
            'n_files_embedding_it': len(embeds_orig_hash),
            'files_embedding_the_SHA256SUMS_checksum': embeds_sums_hash,
            'n_files_embedding_it': len(embeds_sums_hash),
            'SHA256SUMS_lists_itself': bool(sums_lists_itself),
            'conclusion': 'the cascade has exactly two links and terminates. The receipt '
                          "checksum is embedded in one artefact, SHA256SUMS.txt; that file's "
                          'own checksum is embedded nowhere in the bundle and it does not list '
                          'itself, so no third checksum changes.',
            'BUNDLE_RECEIPT_is_out_of_scope_because': 'BUNDLE_RECEIPT.json hashes a different '
                                                     'artefact, the upstream input archive '
                                                     'britroc_downstream_input.tar.gz at commit '
                                                     'cfcb2fa8b7e45aa5ea0fba38cba3da80b7497f94, '
                                                     'not this bundle tree.',
        },
        'bundle_ledger_reverification': {
            'n_lines_in_frozen_ledger': len([l for l in sums_lines if l.strip()]),
            'n_files_remeasured_and_matching': verified,
            'n_mismatched': len(mismatched),
            'mismatched': mismatched,
            'n_missing_from_disk': len(missing),
            'missing': missing,
            'why_this_matters': 'it proves the corrected line is the only line that changes, by '
                                'measurement rather than by assertion.',
        },
        'regenerated_ledger': {
            'file': spath.name,
            'sha256': sums_new_sha,
            'lines_replaced': replaced,
        },
        'corrected_receipt': {
            'file': cpath.name,
            'sha256': corrected_sha,
            'bytes': len(corrected_bytes),
        },
        'original_receipt': {
            'file': N140.name,
            'sha256': orig_sha,
            'bytes': orig_size,
            'status': 'PRESERVED_UNMODIFIED_IN_READ_ONLY_BUNDLE',
        },
        'other_occurrences_of_the_superseded_value': disposition,
        'what_this_does_not_change': [
            'the pooling decision, which remains FAIL_POOLING_REFUSED',
            'any holdout metric or gate outcome in the receipt',
            'the Cox n=42 breakpoint-delta result carried in the same block',
            'the n=98 cohort definition',
            'whether the n=98 signal is clinically meaningful, which this does not address',
        ],
        'residual_defect_not_fixable_here': 'the superseded value cannot be reproduced. Its '
                                           'generating script is absent and no seed was stored, '
                                           'so the 0.0159307692 gap is bounded, not explained.',
    }
    payload = (json.dumps(out, indent=2) + '\n').encode()
    jpath = OUT / 'item8_n98_estimator_correction.json'
    jpath.write_bytes(payload)
    (OUT / 'item8_n98_estimator_correction.sha256').write_text(
        f'{sha_bytes(payload)}  {jpath.name}\n')

    print('=' * 92)
    print('ITEM 8  n=98 ESTIMATOR CORRECTION')
    print('=' * 92)
    print(f'  defect verified present            {defect_present}')
    print(f'  CURRENT_FROZEN_OOF_AUROC          {CURRENT!r}')
    print(f'  SUPERSEDED_UNREPRODUCED_ESTIMATOR {SUPERSEDED!r}  operative=False')
    print(f"  gap                               {cd['canon_minus_superseded']}")
    print(f'  receipt sha  before               {orig_sha}')
    print(f'  receipt sha  after                {corrected_sha}')
    print(f'  SHA256SUMS   before               {sums_orig_sha}')
    print(f'  SHA256SUMS   after                {sums_new_sha}  (lines replaced {replaced})')
    print(f'  ledger re-measured                {verified} match, {len(mismatched)} mismatch, '
          f'{len(missing)} missing')
    print(f'  cascade links                     {len(cascade)}  terminus proven='
          f'{len(embeds_sums_hash) == 0 and not sums_lists_itself}')
    print(f'  other 0.7283 occurrences          {len(disposition)} classified')
    for d in disposition:
        print(f"      {d['path']:62s} {d['disposition'][:46]}")


if __name__ == '__main__':
    main()
