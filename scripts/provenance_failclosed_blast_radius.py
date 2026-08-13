"""Blast-radius receipt for closing the absent-provenance fail-open.

Read-only. Opens committed fixtures, never writes to them, never mutates any
context. The only file written is the receipt JSON named by --out.

Why two phases
--------------
Three of the six ordered counts describe behaviour BEFORE the gate change and
three describe the delta introduced BY it. A single run after the change could
not honestly produce the "currently receiving" column, and a hand-written
restatement of the old rule would be an assertion about code rather than a
measurement of it. So:

    --phase before   run at the pre-change commit; records the observed
                     pre-change classification for every context, plus the
                     sha256 of every fixture read.
    --phase after    run at the post-change commit; reloads the pinned
                     `before` block, re-verifies the fixture checksums, runs
                     the live gate again, and computes the deltas.

The receipt therefore carries both commits and cannot be regenerated to say
something different without changing one of the recorded SHAs.

Usage
-----
    python scripts/provenance_failclosed_blast_radius.py --phase before \
        --out biomarker_enriched_cohorts/receipts/provenance_failclosed_blast_radius.json
    python scripts/provenance_failclosed_blast_radius.py --phase after \
        --out biomarker_enriched_cohorts/receipts/provenance_failclosed_blast_radius.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import OrderedDict

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from api.services.efficacy_orchestrator.io_pathway_gates import (  # noqa: E402
    apply_io_boost,
)

# Every committed fixture that carries at least one patient-level or
# case-level context with a `tmb` field, with the exact extraction path used.
# Enumerated by `git grep -l '"tmb"\s*:' -- '*.json'` (29 hits) minus the
# receipts, reports and result dumps, which describe contexts rather than
# being them.
FIXTURES = [
    ("biomarker_enriched_cohorts/data/"
     "coadread_tcga_pan_can_atlas_2018_enriched_v1.json", ("cohort", "patients")),
    ("biomarker_enriched_cohorts/data/"
     "ucec_tcga_pan_can_atlas_2018_enriched_v1.json", ("cohort", "patients")),
    ("biomarker_enriched_cohorts/data/"
     "ucec_tcga_pan_can_atlas_2018_enriched_v1_missingness.json",
     ("cohort", "patients")),
    ("biomarker_enriched_cohorts/data/tcga_ov_enriched_v2.json",
     ("cohort", "patients")),
    ("biomarker_enriched_cohorts/data/tcga_ov_outcomes_v1_enriched.json",
     ("patients",)),
    ("scripts/validation/sporadic_gates_publication/receipts/"
     "source_publication/e2e_tumor_context.json", ("tumor_context",)),
    ("scripts/validation/sporadic_gates_publication/receipts/"
     "source_publication/quick_intake_15cancers.json", ("rows",)),
    ("scripts/validation/sporadic_gates_publication/data/"
     "scenario_suite_25_20251231_080940.json", ("cases", "[]", "input",
                                                "tumor_context")),
]

_PROVENANCE_KEYS = ("assay_provenance", "assay_name", "assay_product",
                    "specimen_class", "metadata_is_guardant")


def _sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _git(*args):
    try:
        return subprocess.check_output(("git",) + args, cwd=_REPO_ROOT,
                                       stderr=subprocess.DEVNULL
                                       ).decode().strip()
    except Exception:
        return None


_GATE_REL = "api/services/efficacy_orchestrator/io_pathway_gates.py"


def _gate_identity():
    """Pin WHICH version of the gate produced this column.

    The commit alone is not enough: the before phase runs against the committed
    gate and the after phase against the modified one, and while the change is
    uncommitted both would report the same HEAD. The digest of the gate source
    distinguishes them unconditionally.
    """
    return {
        "path": _GATE_REL,
        "sha256": _sha256(os.path.join(_REPO_ROOT, _GATE_REL)),
        "git_blob": _git("rev-parse", "HEAD:%s" % _GATE_REL),
        "modified_vs_head": bool(
            _git("status", "--porcelain", "--", _GATE_REL)),
    }


def _walk(node, path):
    """Yield context dicts at the declared path. '[]' descends a list."""
    if not path:
        if isinstance(node, dict):
            yield node
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, dict):
                    yield item
        return
    head, rest = path[0], path[1:]
    if head == "[]":
        if isinstance(node, list):
            for item in node:
                yield from _walk(item, rest)
        return
    if isinstance(node, dict) and head in node:
        yield from _walk(node[head], rest)


def _contexts(path, walk_path):
    with open(path) as fh:
        doc = json.load(fh)
    node = doc
    for key in walk_path:
        if key == "[]":
            break
        if not isinstance(node, dict) or key not in node:
            return []
        node = node[key]
    if walk_path[-1] == "[]" or "[]" in walk_path:
        return list(_walk(doc, walk_path))
    if isinstance(node, list):
        return [c for c in node if isinstance(c, dict)]
    if isinstance(node, dict):
        return [node]
    return []


def _has_provenance_field(ctx):
    return any(ctx.get(k) is not None for k in _PROVENANCE_KEYS)


def _complete_and_eligible(ctx):
    prov = ctx.get("assay_provenance")
    if not isinstance(prov, dict):
        return False
    return (prov.get("eligible_for_pooled_tmb") is True
            and prov.get("requires_adjudication") is False)


def _classify(ctx):
    """Run the LIVE gate. No restatement of any rule lives in this script."""
    boost, rationale = apply_io_boost(dict(ctx))
    return {
        "boost": round(float(boost), 6),
        "source": rationale.get("io_boost_source"),
        "tmb_status": rationale.get("tmb_signal_status"),
        "withheld_reason": rationale.get("tmb_withheld_reason"),
        "msi": rationale.get("independent_msi_status"),
    }


def scan():
    per_fixture = OrderedDict()
    rows = []
    for rel, walk_path in FIXTURES:
        abspath = os.path.join(_REPO_ROOT, rel)
        if not os.path.exists(abspath):
            raise SystemExit("fixture missing (read-only receipt cannot be "
                             "produced): %s" % rel)
        ctxs = _contexts(abspath, walk_path)
        n_total = len(ctxs)
        n_tmb = 0
        n_prov_any = 0
        n_prov_complete = 0
        for idx, ctx in enumerate(ctxs):
            if ctx.get("tmb") is None:
                continue
            n_tmb += 1
            if _has_provenance_field(ctx):
                n_prov_any += 1
            if _complete_and_eligible(ctx):
                n_prov_complete += 1
            # Keyed on the POSITIONAL index, not on an id field. Two of the
            # eight fixtures carry no id at all, and three scenario cases share
            # tmb=5.0, so an id/value key silently collapses distinct rows and
            # corrupts the before/after match.
            rows.append({"fixture": rel,
                         "idx": idx,
                         "id": ctx.get("patient_id") or ctx.get("case_id"),
                         "tmb": ctx.get("tmb"),
                         "msi_status": ctx.get("msi_status"),
                         "has_any_provenance_field": _has_provenance_field(ctx),
                         "complete_and_eligible": _complete_and_eligible(ctx),
                         "observed": _classify(ctx)})
        per_fixture[rel] = {
            "sha256": _sha256(abspath),
            "extraction_path": ".".join(walk_path),
            "contexts_parsed": n_total,
            "contexts_with_tmb": n_tmb,
            "contexts_with_any_provenance_field": n_prov_any,
            "contexts_with_complete_provenance": n_prov_complete,
        }
    return per_fixture, rows


def phase_before(out_path):
    per_fixture, rows = scan()
    receipt = OrderedDict()
    receipt["receipt"] = "provenance_failclosed_blast_radius"
    receipt["count_predicates"] = {
        "contexts_with_tmb": "ctx['tmb'] is not None",
        "has_any_provenance_field":
            "any(ctx[k] is not None for k in %r)" % (_PROVENANCE_KEYS,),
        "contexts_with_complete_provenance":
            "isinstance(ctx['assay_provenance'], dict) and "
            "assay_provenance['eligible_for_pooled_tmb'] is True and "
            "assay_provenance['requires_adjudication'] is False",
        "contexts_missing_provenance":
            "contexts_with_tmb minus has_any_provenance_field",
        "receiving_tmb_boost":
            "live apply_io_boost() rationale['io_boost_source'] == 'TMB'",
        "recovered_by_independent_msi_h":
            "lost the TMB source AND rationale['io_boost_source'] == 'MSI_H'",
    }
    receipt["phase_before"] = {
        "generated_at_commit": _git("rev-parse", "HEAD"),
        "generated_at_tree": _git("rev-parse", "HEAD^{tree}"),
        "gate": _gate_identity(),
        "fixtures": per_fixture,
        "contexts_with_tmb": sum(f["contexts_with_tmb"]
                                 for f in per_fixture.values()),
        "contexts_with_complete_provenance":
            sum(f["contexts_with_complete_provenance"]
                for f in per_fixture.values()),
        "contexts_missing_provenance":
            sum(f["contexts_with_tmb"] - f["contexts_with_any_provenance_field"]
                for f in per_fixture.values()),
        "contexts_currently_receiving_tmb_boost":
            sum(1 for r in rows if r["observed"]["source"] == "TMB"),
        "per_context": rows,
    }
    with open(out_path, "w") as fh:
        json.dump(receipt, fh, indent=2, sort_keys=False)
    _print_before(receipt["phase_before"])
    return receipt


def phase_after(out_path):
    if not os.path.exists(out_path):
        raise SystemExit("run --phase before first: %s" % out_path)
    with open(out_path) as fh:
        receipt = json.load(fh, object_pairs_hook=OrderedDict)
    before = receipt["phase_before"]

    per_fixture, rows = scan()

    # The `before` column is only meaningful if the bytes are identical.
    for rel, meta in before["fixtures"].items():
        now = per_fixture[rel]["sha256"]
        if now != meta["sha256"]:
            raise SystemExit("fixture changed since the before phase: %s\n"
                             "  before %s\n  now    %s" % (rel, meta["sha256"],
                                                           now))

    # Self-policing: a delta column is only meaningful if the gate actually
    # changed. Identical gate source means the two phases measured the same
    # code and any reported delta would be an artefact.
    now_gate = _gate_identity()
    if before.get("gate", {}).get("sha256") == now_gate["sha256"]:
        raise SystemExit(
            "gate source is unchanged since the before phase (sha256 %s); "
            "refusing to report a blast radius for a no-op"
            % now_gate["sha256"])

    prior = {(r["fixture"], r["idx"]): r["observed"]
             for r in before["per_context"]}
    if len(prior) != len(before["per_context"]):
        raise SystemExit("before-phase rows are not uniquely keyed; refusing "
                         "to compute a delta against a collided baseline")
    lost, recovered, still_tmb = [], [], 0
    for r in rows:
        key = (r["fixture"], r["idx"])
        was = prior.get(key)
        if was is None:
            raise SystemExit("context present after but absent before: %s"
                             % (key,))
        now = r["observed"]
        if now["source"] == "TMB":
            still_tmb += 1
        if was["source"] == "TMB" and now["source"] != "TMB":
            lost.append(r)
            if now["source"] == "MSI_H":
                recovered.append(r)

    reasons = {}
    for r in lost:
        reasons[r["observed"]["withheld_reason"]] = \
            reasons.get(r["observed"]["withheld_reason"], 0) + 1

    receipt["phase_after"] = {
        "generated_at_commit": _git("rev-parse", "HEAD"),
        "generated_at_tree": _git("rev-parse", "HEAD^{tree}"),
        "gate": _gate_identity(),
        "contexts_still_receiving_tmb_boost": still_tmb,
        "contexts_that_will_lose_tmb_boost": len(lost),
        "contexts_recovered_by_independent_msi_h": len(recovered),
        "withheld_reason_breakdown": reasons,
    }
    receipt["blast_radius"] = OrderedDict([
        ("contexts_with_tmb", before["contexts_with_tmb"]),
        ("contexts_with_complete_provenance",
         before["contexts_with_complete_provenance"]),
        ("contexts_missing_provenance", before["contexts_missing_provenance"]),
        ("contexts_currently_receiving_tmb_boost",
         before["contexts_currently_receiving_tmb_boost"]),
        ("contexts_that_will_lose_tmb_boost", len(lost)),
        ("contexts_recovered_by_independent_msi_h", len(recovered)),
    ])
    receipt["required_upstream_backfill"] = (
        "%d contexts carry a TMB value with no assay provenance. Each needs an "
        "assay_name or structured assay_product/assay_specimen_text before its "
        "TMB can contribute to an IO boost again. This receipt is the work "
        "list; the gate is not weakened to accommodate its size."
        % before["contexts_missing_provenance"])
    with open(out_path, "w") as fh:
        json.dump(receipt, fh, indent=2, sort_keys=False)
    _print_after(receipt)
    return receipt


def _print_before(b):
    print("=" * 78)
    print("BLAST RADIUS -- phase BEFORE at %s" % b["generated_at_commit"])
    print("=" * 78)
    print("%-72s %6s %6s %6s" % ("fixture", "n_ctx", "n_tmb", "n_prov"))
    for rel, f in b["fixtures"].items():
        print("%-72s %6d %6d %6d" % (rel[-72:], f["contexts_parsed"],
                                     f["contexts_with_tmb"],
                                     f["contexts_with_any_provenance_field"]))
    print("-" * 78)
    print("contexts_with_tmb                      %6d" % b["contexts_with_tmb"])
    print("contexts_with_complete_provenance      %6d"
          % b["contexts_with_complete_provenance"])
    print("contexts_missing_provenance            %6d"
          % b["contexts_missing_provenance"])
    print("contexts_currently_receiving_tmb_boost %6d"
          % b["contexts_currently_receiving_tmb_boost"])


def _print_after(receipt):
    br = receipt["blast_radius"]
    print("=" * 78)
    print("BLAST RADIUS -- phase AFTER at %s"
          % receipt["phase_after"]["generated_at_commit"])
    print("=" * 78)
    for k, v in br.items():
        print("%-42s %6d" % (k, v))
    print("-" * 78)
    print("withheld reason breakdown among the lost:")
    for k, v in sorted(receipt["phase_after"]["withheld_reason_breakdown"]
                       .items(), key=lambda kv: -kv[1]):
        print("  %-40s %6d" % (k, v))
    print("still receiving a TMB boost after the change: %d"
          % receipt["phase_after"]["contexts_still_receiving_tmb_boost"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True, choices=("before", "after"))
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = args.out if os.path.isabs(args.out) \
        else os.path.join(_REPO_ROOT, args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if args.phase == "before":
        phase_before(out)
    else:
        phase_after(out)
    print("\nreceipt: %s" % os.path.relpath(out, _REPO_ROOT))
    print("sha256 : %s" % _sha256(out))


if __name__ == "__main__":
    main()
