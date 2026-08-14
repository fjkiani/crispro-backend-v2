"""Structural prohibited-claim scan over the published tree.

Mirrors the delivery gate: a prohibited string is a violation unless it sits under a
named declaration key (JSON), in an assignment to a declaration variable (Python), or
in this test suite's own declaration list. Text files other than JSON/Python are
scanned line by line with the same declaration-key exemption.
"""
import ast
import json
import pathlib

import pytest

from conftest import ROOT

PROHIBITED = [
    'the bridge is rescued', 'bridge rescued', 'n=140 validated', 'n140 validated',
    'shallow wgs is definitively incapable', 'definitively incapable',
    'absolute and relative erbb2 are interchangeable',
    'pearson success overrides', 'pearson overrides',
]

DECLARATION_KEYS = {
    'j_prohibited_outputs', 'strings_checked', 'this_is_not_a_claim_that',
    'prohibited_outputs', 'prohibited_claims', 'not_permitted_stronger',
    'not_permitted_weaker', 'never_permitted',
}
DECLARATION_VARS = {'prohibited', 'declaration_keys', 'declaration_vars'}

SKIP_SUFFIX = {'.npy', '.parquet', '.png', '.svg', '.gz', '.bam', '.bai', '.pyc'}
# The gate report necessarily echoes the strings it searches for; the gate deletes it
# before its own scan, and it is excluded here for the same reason.
SKIP_FILES = {'item11_delivery_gate.json'}
SKIP_DIRS = {'__pycache__', '.pytest_cache'}


def _walk_json(node, keys_seen, out, path=''):
    if isinstance(node, dict):
        for k, v in node.items():
            kl = str(k).lower()
            for s in PROHIBITED:
                if s in kl:
                    out.append((path + '.' + str(k), s, sorted(keys_seen)))
            _walk_json(v, keys_seen | {kl}, out, path + '.' + str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _walk_json(v, keys_seen, out, f'{path}[{i}]')
    elif isinstance(node, str):
        low = node.lower()
        for s in PROHIBITED:
            if s in low:
                out.append((path or '<root>', s, sorted(keys_seen)))


def _walk_py(node, ctx, out, path='module'):
    if isinstance(node, ast.Assign):
        names = {t.id.lower() for t in node.targets if isinstance(t, ast.Name)}
        _walk_py(node.value, ctx | names, out, path)
        return
    if isinstance(node, ast.Dict):
        for k, v in zip(node.keys, node.values):
            kctx = ctx
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                kctx = ctx | {k.value.lower()}
            _walk_py(v, kctx, out, path)
        return
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        low = node.value.lower()
        for s in PROHIBITED:
            if s in low:
                out.append((f'{path}:line{getattr(node, "lineno", "?")}', s,
                            sorted(ctx)))
        return
    for child in ast.iter_child_nodes(node):
        _walk_py(child, ctx, out, path)


def _violations():
    viol = []
    for p in sorted(ROOT.rglob('*')):
        if (not p.is_file() or p.suffix.lower() in SKIP_SUFFIX
                or p.name in SKIP_FILES or set(p.parts) & SKIP_DIRS):
            continue
        rel = str(p.relative_to(ROOT))
        txt = p.read_text(errors='replace')
        if p.suffix.lower() == '.json':
            hits = []
            try:
                _walk_json(json.loads(txt), set(), hits)
            except json.JSONDecodeError:
                continue
            for path, s, anc in hits:
                if not (set(anc) & DECLARATION_KEYS):
                    viol.append((rel, path, s))
        elif p.suffix.lower() == '.py':
            hits = []
            _walk_py(ast.parse(txt), set(), hits)
            for path, s, anc in hits:
                if not (set(anc) & (DECLARATION_KEYS | DECLARATION_VARS)):
                    viol.append((rel, path, s))
        else:
            for i, line in enumerate(txt.splitlines(), 1):
                low = line.lower()
                for s in PROHIBITED:
                    if s in low and not (set(low.split()) & DECLARATION_KEYS):
                        viol.append((rel, f'line {i}', s))
    return viol


def test_no_prohibited_claims_anywhere():
    viol = _violations()
    assert not viol, f'prohibited-claim violations: {viol[:10]}'
