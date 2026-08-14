#!/usr/bin/env python3
"""Pre-delivery gate (v2). Must be the LAST generator to run.

v1 defect, recorded and fixed here: the prohibited-claim scan was text-context based.
It counted 11 "violations" that were all quotations of the prohibited strings inside
declaration blocks (the freeze files' J_prohibited_outputs list, the final receipt's
prohibited_claim_check.strings_checked list, and an explicit this_is_not_a_claim_that
negation). A whitelist of surrounding-text markers cannot separate a declaration from
an assertion reliably. v2 parses each JSON and classifies every hit by its JSON path,
so a hit is a violation unless it sits under a named declaration key.

Checks performed:
  1. Gate 2 freeze hash re-verified after every comparison output exists.
  2. Every published .sha256 sidecar verified against its target file.
  3. Structural prohibited-claim scan over every published artifact.
  4. Final receipt integrity: 11 fields present, non-null, expected values;
     permitted claim byte-identical to the directive text; global null sweep.
  5. Authoritative checksum manifest over the whole published tree.
"""
from __future__ import annotations

import ast
import datetime
import hashlib
import json
import pathlib
import re

CORR = pathlib.Path('/mnt/results/addendum_correction')
FREEZE = CORR / '02_gate2_freeze' / 'item5_gate2_rebuild_freeze.json'
FREEZE_SIDECAR = CORR / '02_gate2_freeze' / 'item5_gate2_rebuild_freeze.sha256'
FREEZE_EXPECTED = '7971713b67dc242262d591381b3e80534ea957c2d71ee87f2650505c98c6bca9'
RECEIPT = CORR / '07_verdicts' / 'britroc_bridge_final_classification_receipt.json'
GATE_OUT = CORR / 'item11_delivery_gate.json'
MANIFEST = CORR / 'CHECKSUM_MANIFEST.txt'

PROHIBITED = [
    'the bridge is rescued', 'bridge rescued', 'n=140 validated', 'n140 validated',
    'shallow wgs is definitively incapable', 'definitively incapable',
    'absolute and relative erbb2 are interchangeable',
    'pearson success overrides', 'pearson overrides',
]

# Keys whose *values are declarations of what is forbidden or explicitly not claimed*.
# A prohibited string appearing under one of these keys is a declaration, not a claim.
# Each entry below was verified to exist in the published tree; unused entries are
# reported with a zero count rather than silently assumed.
DECLARATION_KEYS = {
    'j_prohibited_outputs',            # item5 freeze v2 and v1
    'strings_checked',                 # final receipt prohibited_claim_check
    'this_is_not_a_claim_that',        # final receipt, explicit negation
    'prohibited_outputs',
    'prohibited_claims',
    'not_permitted_stronger',
    'not_permitted_weaker',
    'never_permitted',
}

# Module-level variable names in the published generator code whose values are, by
# construction, lists of forbidden strings. Same principle as DECLARATION_KEYS but for
# Python source: classification is by syntax tree position, not surrounding text.
DECLARATION_VARS = {'prohibited', 'declaration_keys', 'declaration_vars'}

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

PERMITTED_CLAIM = (
    'Pooling remains refused. Raw BAM parsing and bin counting reproduced the reference '
    'implementation exactly, but the production normalization and segmentation pipeline '
    'did not. The original bridge run therefore cannot establish that shallow-WGS assay '
    'resolution caused the holdout failure. The production implementation is '
    'non-equivalent to the declared QDNAseq/DNAcopy reference, and the biological failure '
    'mechanism remains unresolved.'
)

SKIP_SUFFIX = {'.npy', '.parquet', '.png', '.svg', '.gz', '.bam', '.bai', '.pyc'}
# Transient interpreter/test artifacts are not published content.
SKIP_DIRS = {'__pycache__', '.pytest_cache'}


def sha(p: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def walk_json(node, path, keys_seen, out):
    """Collect every string leaf (and key name) carrying a prohibited substring,
    together with the full JSON path and the set of ancestor key names."""
    if isinstance(node, dict):
        for k, v in node.items():
            kl = str(k).lower()
            for s in PROHIBITED:
                if s in kl:
                    out.append({'json_path': '.'.join(path + [str(k)]), 'string': s,
                                'where': 'KEY_NAME', 'value': str(k),
                                'ancestor_keys': sorted(keys_seen)})
            walk_json(v, path + [str(k)], keys_seen | {kl}, out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            walk_json(v, path + [f'[{i}]'], keys_seen, out)
    elif isinstance(node, str):
        low = node.lower()
        for s in PROHIBITED:
            if s in low:
                out.append({'json_path': '.'.join(path) or '<root>', 'string': s,
                            'where': 'STRING_VALUE', 'value': node[:220],
                            'ancestor_keys': sorted(keys_seen)})


def walk_py(node, ctx, out, path='module'):
    """Same classification principle as walk_json, applied to a Python syntax tree.
    A string literal is a declaration when it sits in the value of an assignment to a
    declaration variable, or in the value of a dict entry whose key is a declaration key."""
    if isinstance(node, ast.Assign):
        names = {t.id.lower() for t in node.targets if isinstance(t, ast.Name)}
        walk_py(node.value, ctx | names, out, path + '.' + '/'.join(sorted(names) or ['?']))
        return
    if isinstance(node, ast.Dict):
        for k, v in zip(node.keys, node.values):
            kctx = ctx
            klabel = '?'
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                kctx = ctx | {k.value.lower()}
                klabel = k.value
                walk_py(k, ctx, out, path)
            walk_py(v, kctx, out, f'{path}.{klabel}')
        return
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        low = node.value.lower()
        for s in PROHIBITED:
            if s in low:
                out.append({'json_path': f'{path} (line {getattr(node, "lineno", "?")})',
                            'string': s, 'where': 'PY_STRING_LITERAL',
                            'value': node.value[:220], 'ancestor_keys': sorted(ctx)})
        return
    for child in ast.iter_child_nodes(node):
        walk_py(child, ctx, out, path)


def null_sweep(node, path, out):
    if isinstance(node, dict):
        for k, v in node.items():
            null_sweep(v, path + [str(k)], out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            null_sweep(v, path + [f'[{i}]'], out)
    elif node is None:
        out.append('.'.join(path))


def main() -> None:
    # The gate report from any earlier run is removed before scanning: it necessarily
    # echoes the strings it searches for, so scanning it would be self-referential.
    stale_gate = GATE_OUT.exists()
    if stale_gate:
        GATE_OUT.unlink()

    # ---- 1. freeze hash --------------------------------------------------------
    freeze_now = sha(FREEZE)
    sidecar_hash = FREEZE_SIDECAR.read_text().strip().split()[0]
    freeze_check = {
        'file': FREEZE.name,
        'hash_published_before_any_comparison': sidecar_hash,
        'hash_re_measured_after_all_comparison_output_exists': freeze_now,
        'expected_from_the_publication_record': FREEZE_EXPECTED,
        'unchanged': bool(freeze_now == sidecar_hash == FREEZE_EXPECTED),
        'bytes': FREEZE.stat().st_size,
    }

    # ---- 2. sidecars -----------------------------------------------------------
    sidecars = sorted(set(CORR.glob('*.sha256')) | set(CORR.glob('*/*.sha256')))
    sidecar_results = []
    for sc in sidecars:
        txt = sc.read_text().strip()
        m = re.match(r'^([0-9a-f]{64})\s+\*?(.+)$', txt)
        if not m:
            sidecar_results.append({'sidecar': str(sc.relative_to(CORR)),
                                    'status': 'UNPARSEABLE', 'content': txt[:120]})
            continue
        want, name = m.group(1), m.group(2).strip()
        target = sc.parent / name
        if not target.exists():
            sidecar_results.append({'sidecar': str(sc.relative_to(CORR)),
                                    'status': 'TARGET_MISSING', 'target': name})
            continue
        got = sha(target)
        sidecar_results.append({'sidecar': str(sc.relative_to(CORR)), 'target': name,
                                'recorded': want, 'measured': got,
                                'status': 'MATCH' if got == want else 'MISMATCH'})
    n_match = sum(1 for r in sidecar_results if r['status'] == 'MATCH')
    n_bad = len(sidecar_results) - n_match

    # ---- 3. structural prohibited-claim scan -----------------------------------
    files = sorted(p for p in CORR.rglob('*')
                   if p.is_file() and not (set(p.parts) & SKIP_DIRS))
    scan_files, declarations, violations, parse_failures = [], [], [], []
    keys_that_fired: dict[str, int] = {}
    for p in files:
        if p.suffix.lower() in SKIP_SUFFIX:
            continue
        rel = str(p.relative_to(CORR))
        hits = []
        if p.suffix.lower() == '.json':
            try:
                doc = json.loads(p.read_text())
            except Exception as e:
                parse_failures.append({'file': rel, 'error': str(e)[:160]})
                doc = None
            if doc is not None:
                walk_json(doc, [], set(), hits)
                for h in hits:
                    fired = sorted(set(h['ancestor_keys']) & DECLARATION_KEYS)
                    h['declaration_keys_matched'] = fired
                    h['is_declaration'] = bool(fired)
                    for k in fired:
                        keys_that_fired[k] = keys_that_fired.get(k, 0) + 1
                    rec = dict(h, file=rel)
                    (declarations if fired else violations).append(rec)
                if hits:
                    scan_files.append({'file': rel, 'mode': 'JSON_STRUCTURAL',
                                       'n_hits': len(hits),
                                       'n_declaration': sum(1 for h in hits if h['is_declaration']),
                                       'n_violation': sum(1 for h in hits if not h['is_declaration'])})
                continue
        if p.suffix.lower() == '.py':
            try:
                tree = ast.parse(p.read_text())
            except Exception as e:
                parse_failures.append({'file': rel, 'error': str(e)[:160]})
                tree = None
            if tree is not None:
                walk_py(tree, set(), hits)
                for h in hits:
                    fired = sorted(set(h['ancestor_keys']) & (DECLARATION_KEYS | DECLARATION_VARS))
                    h['declaration_keys_matched'] = fired
                    h['is_declaration'] = bool(fired)
                    for k in fired:
                        keys_that_fired[k] = keys_that_fired.get(k, 0) + 1
                    rec = dict(h, file=rel)
                    (declarations if fired else violations).append(rec)
                if hits:
                    scan_files.append({'file': rel, 'mode': 'PY_AST_STRUCTURAL',
                                       'n_hits': len(hits),
                                       'n_declaration': sum(1 for h in hits if h['is_declaration']),
                                       'n_violation': sum(1 for h in hits if not h['is_declaration'])})
                continue
        # text mode: line-level, every hit is a violation candidate (no text whitelist)
        try:
            txt = p.read_text(errors='replace')
        except Exception:
            continue
        for ln, line in enumerate(txt.splitlines(), start=1):
            low = line.lower()
            for s in PROHIBITED:
                if s in low:
                    rec = {'file': rel, 'string': s, 'where': f'LINE_{ln}',
                           'value': line.strip()[:220], 'json_path': None,
                           'ancestor_keys': [], 'declaration_keys_matched': [],
                           'is_declaration': False}
                    hits.append(rec)
                    violations.append(rec)
        if hits:
            scan_files.append({'file': rel, 'mode': 'TEXT_LINES', 'n_hits': len(hits),
                               'n_declaration': 0, 'n_violation': len(hits)})

    # ---- 4. receipt integrity --------------------------------------------------
    rec = json.loads(RECEIPT.read_text())
    eleven = rec['FINAL_RECEIPT_ELEVEN_FIELDS']
    field_rows = []
    for k, want in ELEVEN_EXPECTED.items():
        got = eleven.get(k, '<MISSING>')
        field_rows.append({'field': k, 'expected': want, 'measured': got,
                          'present': k in eleven, 'not_null': got is not None,
                          'matches_expected': got == want})
    nulls: list[str] = []
    null_sweep(rec, [], nulls)
    receipt_check = {
        'file': RECEIPT.name,
        'sha256': sha(RECEIPT),
        'n_fields_expected': len(ELEVEN_EXPECTED),
        'n_fields_present': sum(1 for r in field_rows if r['present']),
        'n_fields_matching_expected': sum(1 for r in field_rows if r['matches_expected']),
        'n_null_fields_anywhere_in_receipt': len(nulls),
        'null_field_paths': nulls,
        'permitted_claim_byte_identical_to_directive': rec['PERMITTED_CLAIM_VERBATIM'] == PERMITTED_CLAIM,
        'permitted_claim_sha256': hashlib.sha256(PERMITTED_CLAIM.encode()).hexdigest(),
        'n_superseded_verdicts': rec.get('n_superseded_verdicts'),
        'fields': field_rows,
    }

    # ---- 5. manifest -----------------------------------------------------------
    manifest_rows = []
    for p in files:
        if p.name in {MANIFEST.name, GATE_OUT.name}:
            continue
        manifest_rows.append((sha(p), str(p.relative_to(CORR)), p.stat().st_size))
    manifest_rows.sort(key=lambda r: r[1])
    lines = [
        '# Authoritative checksum manifest for the bridge classification correction.',
        '# Generated after every other artifact was final. Several JSONs embed generated_utc,',
        '# so their checksums are publication-dependent; this manifest is the single record',
        '# that fixes them. Regenerating any artifact invalidates this file.',
        '# Excluded by construction: this manifest, and item11_delivery_gate.json which is',
        '# written after it. Both are hashed externally and reported in the delivery message.',
        f'# generated_utc {datetime.datetime.now(datetime.UTC).isoformat()}',
        f'# n_files {len(manifest_rows)}',
        '',
    ]
    lines += [f'{h}  {rel}' for h, rel, _ in manifest_rows]
    mtext = '\n'.join(lines) + '\n'
    MANIFEST.write_text(mtext)

    out = {
        'artifact': 'britroc_correction_delivery_gate_v2',
        'generated_utc': datetime.datetime.now(datetime.UTC).isoformat(),
        'v1_defect_fixed_here': (
            'v1 classified prohibited-string hits by surrounding text markers and reported '
            '11 false violations, all of them quotations inside declaration blocks. v2 '
            'classifies by JSON path: a hit is a violation unless an ancestor key is a '
            'named declaration key.'),
        'stale_gate_report_removed_before_scanning': stale_gate,
        'acceptance_criterion_1_freeze_hash_unchanged': freeze_check,
        'acceptance_criterion_6_receipt_integrity': receipt_check,
        'acceptance_criterion_8_prohibited_claim_scan': {
            'method': 'JSON_PATH_STRUCTURAL_PLUS_PY_AST_PLUS_TEXT_LINES',
            'strings_checked': PROHIBITED,
            'declaration_keys_whitelisted': sorted(DECLARATION_KEYS),
            'declaration_vars_whitelisted_in_python_source': sorted(DECLARATION_VARS),
            'declaration_keys_that_actually_fired': keys_that_fired,
            'n_files_scanned': len([p for p in files if p.suffix.lower() not in SKIP_SUFFIX]),
            'n_files_with_any_hit': len(scan_files),
            'n_hits_total': len(declarations) + len(violations),
            'n_hits_in_declaration_context': len(declarations),
            'n_real_violations': len(violations),
            'violations': violations,
            'clean': len(violations) == 0,
            'json_parse_failures': parse_failures,
            'per_file': scan_files,
            'declaration_hits': declarations,
            'self_scan_exclusion': (
                'item11_delivery_gate.json is deleted before the scan and rewritten after, '
                'because a scan report necessarily contains the strings it searches for. Its '
                'checksum is reported externally in the delivery message.'),
        },
        'sidecar_verification': {
            'n_sidecars': len(sidecar_results), 'n_match': n_match,
            'n_not_matching': n_bad, 'results': sidecar_results,
        },
        'checksum_manifest': {
            'file': MANIFEST.name, 'n_files': len(manifest_rows),
            'manifest_sha256': hashlib.sha256(mtext.encode()).hexdigest(),
        },
        'ordering_constraint': ('this gate ran last. No generator may be re-run after it '
                                'without regenerating the manifest and this report.'),
        'gate_verdict': 'PASS' if (freeze_check['unchanged'] and n_bad == 0
                                   and not violations and not parse_failures
                                   and receipt_check['n_fields_matching_expected'] == 11
                                   and receipt_check['n_null_fields_anywhere_in_receipt'] == 0
                                   and receipt_check['permitted_claim_byte_identical_to_directive'])
                        else 'FAIL',
    }
    GATE_OUT.write_bytes((json.dumps(out, indent=2) + '\n').encode())

    print('=' * 94)
    print('DELIVERY GATE v2')
    print('=' * 94)
    print(f"  freeze hash unchanged        {freeze_check['unchanged']}  {freeze_now}")
    print(f'  sidecars verified            {n_match}/{len(sidecar_results)} match, {n_bad} not matching')
    for r in sidecar_results:
        if r['status'] != 'MATCH':
            print(f"      {r['status']}  {r['sidecar']}")
    sc8 = out['acceptance_criterion_8_prohibited_claim_scan']
    print(f"  prohibited-claim scan        {sc8['n_files_scanned']} files, "
          f"{sc8['n_hits_total']} hits = {sc8['n_hits_in_declaration_context']} declarations "
          f"+ {sc8['n_real_violations']} violations")
    print(f"      declaration keys fired   {keys_that_fired}")
    for v in violations[:10]:
        print(f"      VIOLATION {v['file']} :: {v['json_path'] or v['where']} :: '{v['string']}'")
    print(f"      json parse failures      {len(parse_failures)}")
    print(f"  receipt 11 fields            {receipt_check['n_fields_matching_expected']}/11 match expected, "
          f"{receipt_check['n_fields_present']}/11 present, nulls {receipt_check['n_null_fields_anywhere_in_receipt']}")
    print(f"  permitted claim verbatim     {receipt_check['permitted_claim_byte_identical_to_directive']}")
    print(f"  receipt sha256               {receipt_check['sha256']}")
    print(f"  checksum manifest            {len(manifest_rows)} files  "
          f"{out['checksum_manifest']['manifest_sha256']}")
    print(f"  GATE VERDICT                 {out['gate_verdict']}")


if __name__ == '__main__':
    main()
