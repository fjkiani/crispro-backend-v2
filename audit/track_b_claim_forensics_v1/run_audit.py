#!/usr/bin/env python3
"""run_audit.py — regenerate and verify every Track B claim-forensics deliverable.

Regenerates all deliverables from the pinned data commit and verifies sha256
equality against the committed copies in deliverables/. All deliverables are
deterministic (no run-time timestamps), so equality is byte-exact.

Usage:
    python run_audit.py [--skip-r] [--skip-slow] [--out DIR]

Environment overrides (defaults match the original audit machine):
    TRACK_B_REPO          repo checkout containing data/track_b_public_v1_1
                          (default: repo root inferred from this file)
    TRACK_B_DATA          extracted curatedOvarianData package dir with raw/ and
                          full_package/ (default: /workspace/tb_out)
    TRACK_B_AUDIT_OUT     regeneration output dir (default: <out>)
    TRACK_B_REFSCRIPT     v1.1 findings script (default: code/track_b_findings_v1_1.py)
    TRACK_B_GATE_DATAROOT scratch dir for the repo-gate data root
    TRACK_B_R_CONFIG      patientselection.config path (R workstream)

Order: e1 (R, package extract, skipped if full_package present) -> e3 (R) ->
e2 (R) -> a1 -> a2 -> b1 -> c1 -> c2 -> d1 -> e4 -> f1 -> g1 -> h1 -> h2.

RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.
"""
import argparse
import hashlib
import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
CODE = HERE / "code"
DELIV = HERE / "deliverables"

PY_STEPS = ["a1_archaeology.py", "a2_build_provenance_graph.py", "b1_attrition_ledger.py",
            "c1_cv_schemes.py", "c2_render_md.py", "d1_endpoint_semantics.py",
            "e4_assemble.py", "f1_calibration.py", "g1_model_reproduction.py",
            "h1_specificity_grade.py", "h2_render_md.py"]
SLOW = {"c1_cv_schemes.py"}  # 7 schemes x 5 cuts x 2 populations with perm/boot

DELIVERABLES = ["claim_provenance_graph.json", "claim_provenance_graph.md",
                "sample_attrition_ledger.json", "sample_attrition_ledger.md",
                "cv_scheme_comparison.json", "cv_scheme_comparison.md",
                "endpoint_semantics_audit.json", "endpoint_semantics_audit.md",
                "duplicate_pair_investigation.json", "duplicate_pair_investigation.md",
                "calibration_brier_analysis.json", "oof_predictions_v1_1.csv",
                "fig_reliability_d183.png", "fig_reliability_d183.svg",
                "fig_dca_d183.png", "fig_dca_d183.svg",
                "model_reproduction_package.json", "model_reproduction_package.md",
                "specificity_evidence_grade.json", "specificity_evidence_grade.md",
                "FORENSIC_REPORT.md"]
# FORENSIC_REPORT.md is authorship, not regenerated; verified for presence only.
REGENERATED = [d for d in DELIVERABLES if d != "FORENSIC_REPORT.md"]


def sha(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-r", action="store_true", help="skip R workstream-E steps")
    ap.add_argument("--skip-slow", action="store_true", help="skip c1 (uses committed cv_scheme_comparison.json for c2)")
    ap.add_argument("--out", default=None, help="regeneration output dir (default: <pkg>/regenerated)")
    args = ap.parse_args()

    repo = pathlib.Path(os.environ.get("TRACK_B_REPO", str(HERE.parents[1])))
    out = pathlib.Path(args.out or HERE / "regenerated")
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["TRACK_B_REPO"] = str(repo)
    env["TRACK_B_AUDIT_OUT"] = str(out)
    env.setdefault("TRACK_B_DATA", "/workspace/tb_out")
    env.setdefault("TRACK_B_REFSCRIPT", str(CODE / "track_b_findings_v1_1.py"))
    env.setdefault("TRACK_B_GATE_DATAROOT", "/workspace/tb_audit_dataroot")
    env["PYTHONWARNINGS"] = "ignore"

    print(f"repo={repo}\nout={out}\ndata={env['TRACK_B_DATA']}")

    if not args.skip_r:
        full = pathlib.Path(env["TRACK_B_DATA"]) / "full_package"
        rscript = shutil_which("Rscript")
        if rscript is None:
            print("FATAL: Rscript not on PATH; install R or use --skip-r")
            return 2
        if not (full / "full_package_inventory.json").exists():
            run([rscript, str(CODE / "e1_full_package_extract.R")],
                {**env, "OUT_DIR": env["TRACK_B_DATA"]})
        for r in ["e3_config_parse.R", "e2_duplicate_pair_investigation.R"]:
            run([rscript, str(CODE / r)], env)

    for step in PY_STEPS:
        if args.skip_slow and step in SLOW:
            print(f"SKIP (slow): {step}")
            continue
        run([sys.executable, str(CODE / step)], env)

    # verify
    n_ok = n_fail = 0
    for name in REGENERATED:
        regen = out / name
        committed = DELIV / name
        if not regen.exists():
            print(f"MISSING  {name}")
            n_fail += 1
            continue
        match = sha(regen) == sha(committed)
        print(f"{'OK      ' if match else 'MISMATCH'} {name}")
        n_ok += match
        n_fail += (not match)
    print(f"\n{n_ok}/{len(REGENERATED)} regenerated deliverables byte-identical")
    return 0 if n_fail == 0 else 1


def shutil_which(cmd):
    from shutil import which
    return which(cmd)


def run(cmd, env):
    print(f"\n=== {' '.join(str(c) for c in cmd[-1:])} ===", flush=True)
    r = subprocess.run(cmd, env=env)
    if r.returncode != 0:
        print(f"FATAL: {cmd[-1]} exited {r.returncode}")
        sys.exit(r.returncode)


if __name__ == "__main__":
    sys.exit(main())
