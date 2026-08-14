#!/usr/bin/env python3
"""Item 9 - rebuild denominator provenance from the 265-subject membership table.

Publishes hashed subject identifiers with a mutually exclusive stratum partition, the six
populations named in the directive as derived sets with set digests, and machine-checked
proofs of every arithmetic identity. Nothing is asserted; every identity is recomputed and
carries its measured operands. Any identity that does not reproduce is marked
UNVERIFIABLE rather than adjusted.
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import pathlib
import secrets

import pandas as pd

BUNDLE = pathlib.Path('/mnt/user-results/sessions/sess_ae8bd5ebf79b'
                      '/britroc_subject_level_20260812')
TABLE = BUNDLE / 'tables' / 'britroc_denominator_flow_subject_level.csv'
RECON = BUNDLE / 'receipts' / 'britroc_denominator_flow_reconciliation.json'
OUT = pathlib.Path('/mnt/results/addendum_correction/06_denominators')

KEY_PATH = pathlib.Path('/workspace/addendum/correction/hmac_key.LOCAL_ONLY.DO_NOT_COMMIT')
KEY_ID = 'britroc-denominator-hmac-2026-08-13-v1'

HASH_CONSTRUCTION = ('HMAC-SHA256 keyed with a 256-bit random key, over the ASCII decimal '
                     'representation of the integer BriTROC subject_id, hex-encoded, '
                     'truncated to the first 16 hex characters (64 bits). Keyed because the '
                     'subject ids are small sequential integers, so an unsalted hash is '
                     'dictionary-reversible; the earlier unsalted construction is deprecated '
                     'for exactly that reason. The key is generated once, held outside both '
                     'repositories, and never committed; the published key identifier and key '
                     'fingerprint let the key holder prove which key was used without '
                     'revealing it. An auditor holding the key and the subject-id list can '
                     're-derive every pseudonym and re-run every set identity.')


def sha_file(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def load_or_create_key() -> tuple[bytes, bool]:
    """Key custody: generated once, stored only in a session-local file that is never
    committed to either repository and never published. Returns (key, created_now)."""
    if KEY_PATH.exists():
        return bytes.fromhex(KEY_PATH.read_text().strip()), False
    key = secrets.token_bytes(32)
    KEY_PATH.write_text(key.hex() + '\n')
    KEY_PATH.chmod(0o600)
    return key, True


def key_fingerprint(key: bytes) -> str:
    """SHA-256 of the key. Safe to publish for a 256-bit random key; lets the key holder
    prove custody without revealing the key."""
    return hashlib.sha256(key).hexdigest()


def hid_full(subject_id: int, key: bytes) -> str:
    return hmac.new(key, str(int(subject_id)).encode('ascii'),
                    hashlib.sha256).hexdigest()


def hid(subject_id: int, key: bytes) -> str:
    return hid_full(subject_id, key)[:16]


def setdigest(ids, key: bytes) -> str:
    """Order-independent digest of a subject set: sha256 over sorted full HMAC hex digests."""
    full = sorted(hid_full(i, key) for i in ids)
    return hashlib.sha256('\n'.join(full).encode('ascii')).hexdigest()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    key, key_created_now = load_or_create_key()
    d = pd.read_csv(TABLE)
    recon = json.loads(RECON.read_bytes())

    n_universe = len(d)
    ids = d['subject_id'].astype(int)
    dup = int(n_universe - ids.nunique())

    # ---- hashed identifiers, collision-checked -------------------------------------
    d['subject_hash'] = [hid(i, key) for i in ids]
    hash_collisions = int(n_universe - d['subject_hash'].nunique())

    # ---- mutually exclusive partition: the five strata ------------------------------
    strata = sorted(d['stratum'].unique())
    part_flags = {}
    for s in strata:
        col = 'in_' + s
        d[col] = (d['stratum'] == s)
        part_flags[s] = col
    flagsum = d[list(part_flags.values())].sum(axis=1)
    partition_ok = bool((flagsum == 1).all())

    # ---- the six populations the directive names -----------------------------------
    paired = d['paired_in_ega_metadata'].astype(bool)
    measured = d['measured_absolute_erbb2_record'].astype(bool)
    n98 = d['in_n98_absolute_erbb2_cohort'].astype(bool)
    prop42 = d['proposed_addition_for_refused_n140'].astype(bool)
    harvested = d['harvested_this_cycle'].astype(bool)
    ploidy_pub = d['published_ploidy_and_purity_available'].astype(bool)

    s1 = d['stratum'] == 'S1_paired_with_measured_absolute_erbb2'
    s2a = d['stratum'] == 'S2a_unpaired_with_measured_absolute_erbb2'
    s3 = d['stratum'] == 'S3_paired_no_absolute_erbb2_harvested_this_cycle'
    s4b = d['stratum'] == 'S4b_paired_no_absolute_erbb2_no_published_ploidy'
    s5 = d['stratum'] == 'S5_unpaired_no_absolute_erbb2'

    existing_cn = paired & measured                 # the 79
    lacking_cn = paired & ~measured                 # the 103
    ploidy_unavail = paired & ~measured & ~ploidy_pub   # the 61, definition tested below

    pops = {
        'P1_paired_in_ega_metadata_182': paired,
        'P2_paired_with_existing_absolute_cn_79': existing_cn,
        'P3_paired_lacking_absolute_cn_103': lacking_cn,
        'P4_n98_absolute_anchor_cohort_98': n98,
        'P5_proposed_addition_for_refused_n140_42': prop42,
        'P6_paired_lacking_cn_and_ploidy_unavailable_61': ploidy_unavail,
    }
    pop_records = {}
    for name, mask in pops.items():
        sub = ids[mask.values]
        pop_records[name] = {
            'n': int(mask.sum()),
            'set_digest_sha256': setdigest(sub, key),
            'hashed_members': sorted(hid(i, key) for i in sub),
        }

    # ---- overlap / containment matrix across the six populations -------------------
    names = list(pops)
    matrix = {}
    for a in names:
        for b in names:
            if a >= b:
                continue
            ma, mb = pops[a].values, pops[b].values
            inter = int((ma & mb).sum())
            matrix[f'{a} & {b}'] = {
                'intersection': inter,
                'a_minus_b': int((ma & ~mb).sum()),
                'b_minus_a': int((mb & ~ma).sum()),
                'union': int((ma | mb).sum()),
                'a_subset_of_b': bool(inter == ma.sum()),
                'b_subset_of_a': bool(inter == mb.sum()),
                'disjoint': bool(inter == 0),
            }

    # ---- machine-checked identities ------------------------------------------------
    def ident(key, lhs, rhs, note=''):
        return {'identity': key, 'lhs': lhs, 'rhs': rhs, 'holds': bool(lhs == rhs),
                'note': note}

    checks = [
        ident('universe = S1 + S2a + S3 + S4b + S5',
              n_universe,
              int(s1.sum()) + int(s2a.sum()) + int(s3.sum()) + int(s4b.sum()) + int(s5.sum()),
              'the five strata are the mutually exclusive partition'),
        ident('exactly one stratum flag true for every subject', int((flagsum == 1).sum()),
              n_universe),
        ident('182 paired = 79 with existing absolute CN + 103 lacking',
              int(paired.sum()), int(existing_cn.sum()) + int(lacking_cn.sum())),
        ident('79 with existing CN = 79', int(existing_cn.sum()), 79),
        ident('103 lacking CN = 103', int(lacking_cn.sum()), 103),
        ident('79 with existing CN == stratum S1', int((existing_cn & s1).sum()),
              int(s1.sum()), 'set equality tested both directions below'),
        ident('S1 is exactly paired AND measured', int(s1.sum()), int(existing_cn.sum())),
        ident('103 lacking CN = 42 proposed + 61 ploidy unavailable',
              int(lacking_cn.sum()), int(s3.sum()) + int(s4b.sum())),
        ident('61 = paired AND not measured AND no published ploidy',
              int(ploidy_unavail.sum()), int(s4b.sum()),
              'tests that the 61 is the conditional subset, not the count of all subjects '
              'lacking published ploidy'),
        ident('98 + 42 = 140', int(n98.sum()) + int(prop42.sum()), 140),
        ident('98 and 42 are disjoint', int((n98 & prop42).sum()), 0),
        ident('union of 98 and 42 = 140', int((n98 | prop42).sum()), 140),
        ident('n98 cohort flag == measured absolute ERBB2 record',
              int((n98 == measured).sum()), n_universe,
              'the anchor cohort and the measured-record flag select the same subjects'),
        ident('the 79 are a subset of the 98', int((existing_cn & n98).sum()),
              int(existing_cn.sum()),
              'the 79-to-98 relationship: the 79 are exactly the paired members of the 98'),
        ident('98 minus 79 = 19 unpaired', int((n98 & ~paired).sum()), int(s2a.sum())),
        ident('79 = paired AND in n98', int((paired & n98).sum()), 79),
        ident('42 proposed are all paired', int((prop42 & paired).sum()), int(prop42.sum())),
        ident('42 proposed have no measured absolute ERBB2',
              int((prop42 & measured).sum()), 0),
        ident('42 proposed == harvested this cycle', int((prop42 == harvested).sum()),
              n_universe),
        ident('42 proposed == stratum S3', int((prop42 == s3).sum()), n_universe),
        ident('no duplicate subject ids', dup, 0),
        ident('no truncated-hash collisions', hash_collisions, 0),
    ]
    all_hold = all(c['holds'] for c in checks)

    # ---- the distinction the directive count invites a reader to get wrong ---------
    ploidy_distinction = {
        'published_ploidy_and_purity_available_true': int(ploidy_pub.sum()),
        'universe_minus_that': int(n_universe - ploidy_pub.sum()),
        'the_directive_61': int(ploidy_unavail.sum()),
        'why_they_differ': 'the 61 is not the number of subjects without a published ploidy '
                           'fit. That number is '
                           f'{int(n_universe - ploidy_pub.sum())}. The 61 is the conditional '
                           'subset that is paired in EGA metadata AND has no measured absolute '
                           'ERBB2 AND has no published ploidy fit. Quoting 61 as a '
                           'ploidy-availability denominator would be wrong.',
        'verified_all_61_carry_the_matching_exclusion_reason': bool(
            set(d.loc[s4b.values, 'exclusion_reason'].unique())
            == {'PLOIDY_UNAVAILABLE_NO_PUBLISHED_FIT'}),
    }

    # ---- per-subject published table ------------------------------------------------
    keep = ['subject_hash', 'stratum'] + list(part_flags.values()) + [
        'paired_in_ega_metadata', 'measured_absolute_erbb2_record',
        'in_n98_absolute_erbb2_cohort', 'proposed_addition_for_refused_n140',
        'harvested_this_cycle', 'published_ploidy_and_purity_available',
        'has_diagnosis_specimen', 'has_relapse_specimen', 'n_ega_files',
        'exclusion_reason']
    pub = d[keep].copy()
    pub['P2_paired_with_existing_absolute_cn'] = existing_cn.values
    pub['P3_paired_lacking_absolute_cn'] = lacking_cn.values
    pub['P6_paired_lacking_cn_ploidy_unavailable'] = ploidy_unavail.values
    pub = pub.sort_values('subject_hash').reset_index(drop=True)
    tpath = OUT / 'item9_subject_membership_hmac_265.csv'
    pub.to_csv(tpath, index=False)

    # ---- raw identifier absence scans over the published correction tree -----------
    # The raw subject ids are small sequential integers (1..276). A whole-token scan for
    # their decimal strings is NON-INFORMATIVE: the same strings occur naturally as
    # constants, counts and indices in source code and JSON, so a match cannot
    # distinguish a leaked identifier from an ordinary number. The binding,
    # false-positive-free scans are therefore:
    #   A. the DEPRECATED UNSALTED SHA-256 digests (the actual reversible identifiers
    #      previously published) must be absent from every published file;
    #   B. the published membership table must contain only 16-hex HMAC pseudonyms;
    #   C. no published DATA file may carry a subject_id column/key holding raw values.
    import re as _re
    corr_root = pathlib.Path('/mnt/results/addendum_correction')
    raw_tokens = {str(int(i)) for i in ids}
    deprecated_digests = {
        hashlib.sha256(t.encode('ascii')).hexdigest(): t for t in raw_tokens}
    deprecated_prefixes = {v[:16]: k for k, v in
                           ((t, hashlib.sha256(t.encode('ascii')).hexdigest())
                            for t in raw_tokens)}

    text_files = []
    for p in sorted(corr_root.rglob('*')):
        if not p.is_file() or p.suffix.lower() in {'.png', '.svg', '.npy', '.gz'}:
            continue
        try:
            p.read_text(errors='replace')
        except Exception:
            continue
        text_files.append(p)

    # Scan A: deprecated unsalted digests (full 64-hex and the published 16-hex prefix)
    scan_a_hits = []
    for p in text_files:
        txt = p.read_text(errors='replace')
        for full, t in deprecated_digests.items():
            if full in txt:
                scan_a_hits.append({'file': str(p.relative_to(corr_root)),
                                    'kind': 'full_digest', 'id_len': len(t)})
        for pref, t in deprecated_prefixes.items():
            if _re.search(r'(?<![0-9a-f])' + pref + r'(?![0-9a-f])', txt):
                scan_a_hits.append({'file': str(p.relative_to(corr_root)),
                                    'kind': 'digest_prefix_16', 'id_len': len(t)})

    # Scan B: membership table format - every pseudonym is a unique 16-hex HMAC token
    hmac_re = _re.compile(r'^[0-9a-f]{16}$')
    pseuds = pub['subject_hash'].astype(str)
    scan_b = {
        'n_rows': int(len(pseuds)),
        'n_unique': int(pseuds.nunique()),
        'all_match_16_hex_hmac': bool(pseuds.str.match(hmac_re).all()),
        'any_integer_valued_pseudonym': bool(pseuds.str.fullmatch(r'[0-9]+').any()),
    }

    # Scan C: subject_id column/key carrying raw values in published DATA files
    scan_c_hits = []
    for p in text_files:
        rel = str(p.relative_to(corr_root))
        if p.suffix.lower() == '.csv':
            header = p.read_text(errors='replace').splitlines()[0]
            cols = [c.strip().strip('"') for c in header.split(',')]
            if 'subject_id' in cols:
                scan_c_hits.append({'file': rel, 'kind': 'csv_subject_id_column'})
        elif p.suffix.lower() == '.json':
            def _walk(o, path=''):
                if isinstance(o, dict):
                    for k, v in o.items():
                        if k == 'subject_id' and isinstance(v, (int, float)):
                            scan_c_hits.append({'file': rel,
                                                'kind': 'json_subject_id_value',
                                                'path': path})
                        _walk(v, f'{path}.{k}')
                elif isinstance(o, list):
                    for i, v in enumerate(o):
                        _walk(v, f'{path}[{i}]')
            try:
                _walk(json.loads(p.read_text(errors='replace')))
            except Exception:
                pass

    raw_scan = {
        'n_files_scanned': len(text_files),
        'n_raw_subject_ids_sought': len(raw_tokens),
        'scan_a_deprecated_unsalted_digests': {
            'n_digests_sought': len(deprecated_digests),
            'hits': scan_a_hits,
            'deprecated_digests_absent': len(scan_a_hits) == 0,
        },
        'scan_b_membership_table_format': scan_b,
        'scan_c_subject_id_values_in_data_files': {
            'hits': scan_c_hits,
            'subject_id_values_absent': len(scan_c_hits) == 0,
        },
        'raw_decimal_token_scan_informative': False,
        'raw_decimal_token_scan_note': 'not performed as a pass/fail check: the raw '
            'subject ids are small sequential integers (1..276) whose decimal strings '
            'occur naturally as constants, counts and indices, so a whole-token match '
            'cannot distinguish a leaked identifier from an ordinary number.',
        'raw_subject_identifiers_absent': (len(scan_a_hits) == 0
                                           and len(scan_c_hits) == 0
                                           and scan_b['all_match_16_hex_hmac']
                                           and not scan_b['any_integer_valued_pseudonym']),
        'note': 'absence is asserted on the basis of scans A and C and the membership '
                'format check B. The membership table itself contains only 16-hex '
                'keyed-HMAC pseudonyms.',
    }

    out = {
        'artifact': 'britroc_item9_denominator_provenance_hashed',
        'directive_item': 9,
        'generated_utc': datetime.datetime.now(datetime.UTC).isoformat(),
        'source_table': {
            'file': TABLE.name,
            'sha256': sha_file(TABLE),
            'bytes': TABLE.stat().st_size,
            'rows': n_universe,
        },
        'source_reconciliation_receipt': {
            'file': RECON.name,
            'sha256': sha_file(RECON),
        },
        'pseudonymization': {
            'method': 'HMAC-SHA256',
            'key_id': KEY_ID,
            'key_bits': 256,
            'key_fingerprint_sha256': key_fingerprint(key),
            'key_created_this_run': key_created_now,
            'key_custody': 'the key exists only in a session-local file named '
                           'hmac_key.LOCAL_ONLY.DO_NOT_COMMIT, mode 600. It is not committed '
                           'to either repository and is not published. It must be transferred '
                           'to the user secret store; if it is lost the pseudonyms cannot be '
                           're-derived, which does not affect any identity proof already '
                           'published because those are recomputed and recorded here.',
            'message_construction': 'ASCII decimal representation of the integer subject_id',
            'output_truncation': 'first 16 hex characters (64 bits) of the HMAC digest',
            'supersedes': 'unsalted SHA-256 of the ASCII decimal subject_id, truncated to 16 '
                          'hex characters. That construction is dictionary-reversible because '
                          'the ids are small sequential integers; it is deprecated and the '
                          'earlier table is removed.',
        },
        'hash_construction': HASH_CONSTRUCTION,
        'hash_collision_check': {'n_subjects': n_universe,
                                 'n_distinct_truncated_hashes': int(d['subject_hash'].nunique()),
                                 'collisions': hash_collisions},
        'universe': {
            'n_subjects': n_universe,
            'definition': 'subjects appearing in EGA sample metadata with at least one '
                          'authorised file',
            'set_digest_sha256': setdigest(ids, key),
        },
        'mutually_exclusive_partition': {
            'flags': part_flags,
            'counts': {s: int((d['stratum'] == s).sum()) for s in strata},
            'exactly_one_true_per_subject': partition_ok,
            'n_subjects_with_exactly_one': int((flagsum == 1).sum()),
            'why_the_partition_is_the_strata_and_not_the_six_populations':
                'the six populations the directive names are not mutually exclusive with one '
                'another by construction: the 79 sit inside both the 182 and the 98, and the '
                '103 contain the 42 and the 61. The mutually exclusive object is the five-way '
                'stratum partition, so the flags are published on that and the six populations '
                'are published as derived sets with an explicit overlap matrix.',
        },
        'populations': pop_records,
        'overlap_and_containment_matrix': matrix,
        'identity_checks': checks,
        'n_identity_checks': len(checks),
        'n_identity_checks_holding': sum(1 for c in checks if c['holds']),
        'all_identities_hold': all_hold,
        'denominator_verifiability': 'VERIFIED' if all_hold else 'UNVERIFIABLE',
        'ploidy_count_distinction': ploidy_distinction,
        'carried_forward_constraints': [
            {'constraint': 'reporting n=182 as an analysable cohort is prohibited',
             'reason': '182 counts paired subjects in EGA metadata only. No absolute-CN cohort '
                       'of that size exists.',
             'source': 'britroc_denominator_flow_reconciliation.json numbers_in_circulation'},
            {'constraint': 'subjects_needing_cn = 84 is a unit error',
             'reason': 'the primary-source derivation gives 103 paired subjects lacking absolute '
                       'ERBB2. 84 is the row count of subject_timepoint_84.csv, a '
                       'subject-timepoint table, which is 42 paired subjects times 2 timepoints. '
                       'It is not a subject count.',
             'measured_here': {'paired_lacking_absolute_cn_subjects': int(lacking_cn.sum()),
                               'proposed_42_times_2_timepoints': int(prop42.sum()) * 2}},
            {'constraint': 'n=140 remains refused',
             'reason': 'the relative-to-absolute bridge failed 5 of 9 prespecified holdout '
                       'gates. The 98+42=140 arithmetic being provable is a statement about '
                       'set membership, not a licence to analyse the pooled cohort.',
             'pooling_decision': 'FAIL_POOLING_REFUSED'},
        ],
        'what_this_establishes': 'every denominator in circulation is reproducible from one '
                                'subject-level table by set arithmetic, with the sets themselves '
                                'published as digests so an auditor can confirm identity without '
                                'the identifiers.',
        'what_this_does_not_establish': [
            'that the 42 proposed additions can be pooled with the 98; they cannot, the bridge '
            'failed',
            'that shallow-WGS relative ERBB2 is interchangeable with measured absolute copy '
            'number',
            'anything about the biological failure mechanism',
        ],
        'raw_identifier_absence_scan': raw_scan,
        'outputs': {'membership_table': tpath.name,
                    'membership_table_sha256': sha_file(tpath),
                    'membership_table_rows': len(pub)},
    }
    payload = (json.dumps(out, indent=2) + '\n').encode()
    jpath = OUT / 'item9_denominator_provenance.json'
    jpath.write_bytes(payload)
    (OUT / 'item9_denominator_provenance.sha256').write_text(
        f'{hashlib.sha256(payload).hexdigest()}  {jpath.name}\n')

    print('=' * 92)
    print('ITEM 9  DENOMINATOR PROVENANCE')
    print('=' * 92)
    print(f'  universe {n_universe} subjects   duplicate ids {dup}   hash collisions '
          f'{hash_collisions}')
    print(f'  partition exactly-one-true={partition_ok}  '
          + '  '.join(f"{s.split('_')[0]}={int((d['stratum'] == s).sum())}" for s in strata))
    for k, v in pop_records.items():
        print(f"    {k:50s} n={v['n']:4d}  digest {v['set_digest_sha256'][:16]}")
    print(f'  identity checks {sum(1 for c in checks if c["holds"])}/{len(checks)} hold')
    for c in checks:
        if not c['holds']:
            print(f"    FAILED  {c['identity']}  lhs={c['lhs']} rhs={c['rhs']}")
    print(f"  denominator_verifiability = {out['denominator_verifiability']}")
    print(f"  ploidy distinction: 61 conditional vs "
          f"{ploidy_distinction['universe_minus_that']} unconditional")
    print(f'  written {jpath.name}, {tpath.name}')


if __name__ == '__main__':
    main()
