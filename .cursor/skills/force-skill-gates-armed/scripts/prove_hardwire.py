#!/usr/bin/env python3
"""Prove force-skill-gates-armed is hardwired: ARMED pass + NOT_ARMED reject.

Writes docs/proofs/FORCE_SKILL_GATES_HARDWIRE_PROOF.json with both path results
and overall verdict PASS only if both arms behave correctly.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def run_arm(
    repo: Path,
    out: Path,
    task: str,
    skills_root: Path | None = None,
    exclusive: bool = False,
) -> dict:
    cmd = [
        sys.executable,
        str(repo / ".cursor/skills/force-skill-gates-armed/scripts/arm_default_gates.py"),
        "--task",
        task,
        "--out",
        str(out),
    ]
    if skills_root is not None:
        cmd.extend(["--skills-root", str(skills_root)])
    if exclusive:
        cmd.append("--exclusive-skills-root")
    proc = subprocess.run(cmd, cwd=str(repo), capture_output=True, text=True)
    payload = {
        "exit_code": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
        "out_exists": out.is_file(),
    }
    if out.is_file():
        receipt = json.loads(out.read_text(encoding="utf-8"))
        payload["verdict"] = receipt.get("verdict")
        payload["blockers"] = receipt.get("blockers", [])
        payload["receipt_sha256"] = sha256_file(out)
    return payload


def assert_hardwire_surfaces(repo: Path) -> list[dict]:
    checks = []
    surfaces = [
        ("AGENTS.md", repo / "AGENTS.md", "FORCE SKILL GATES"),
        (
            "FORCE_SKILL_GATES_DEFAULT.mdc",
            repo / ".cursor/rules/doctrine/FORCE_SKILL_GATES_DEFAULT.mdc",
            "alwaysApply: true",
        ),
        (
            "force-skill-gates-armed/SKILL.md",
            repo / ".cursor/skills/force-skill-gates-armed/SKILL.md",
            "force-skill-gates-armed",
        ),
        (
            "arm_default_gates.py",
            repo / ".cursor/skills/force-skill-gates-armed/scripts/arm_default_gates.py",
            "skills_armed_v1",
        ),
        (
            "ci_skill_gates.yml",
            repo / ".github/workflows/skill_gates.yml",
            "arm_default_gates.py",
        ),
        (
            ".cursorrules",
            repo / ".cursorrules",
            "AGENT HARDWIRE: FORCE SKILL GATES",
        ),
    ]
    for name, path, needle in surfaces:
        ok = path.is_file() and needle in path.read_text(encoding="utf-8", errors="ignore")
        checks.append(
            {
                "surface": name,
                "path": str(path),
                "required_needle": needle,
                "present": path.is_file(),
                "needle_found": ok,
                "status": "PASS" if ok else "FAIL",
            }
        )
    return checks


def main() -> int:
    repo = Path(__file__).resolve().parents[4]
    # parents: scripts -> force-skill-gates-armed -> skills -> .cursor -> repo
    if not (repo / ".cursor/skills/force-skill-gates-armed").is_dir():
        # fallback: CWD
        repo = Path.cwd()

    proofs = repo / "docs" / "proofs"
    proofs.mkdir(parents=True, exist_ok=True)

    # --- PATH A: healthy arm must ARMED / exit 0 ---
    armed_out = proofs / "SKILLS_ARMED.json"
    path_a = run_arm(repo, armed_out, "hardwire-proof-armed")
    path_a["expected"] = {"exit_code": 0, "verdict": "ARMED"}
    path_a["pass"] = path_a.get("exit_code") == 0 and path_a.get("verdict") == "ARMED"

    # --- PATH B: broken skill pack must NOT_ARMED / exit 1 ---
    with tempfile.TemporaryDirectory(prefix="skills-broken-") as tmp:
        tmp_root = Path(tmp) / "skills"
        src = repo / ".cursor" / "skills"
        shutil.copytree(src, tmp_root)
        # Sabotage: remove delivery verifier skill md
        victim = tmp_root / "delivery-claim-verifier" / "SKILL.md"
        if victim.is_file():
            victim.unlink()
        broken_out = proofs / "SKILLS_ARMED_SABOTAGE.json"
        path_b = run_arm(
            repo,
            broken_out,
            "hardwire-proof-sabotage",
            skills_root=tmp_root,
            exclusive=True,
        )
        path_b["expected"] = {
            "exit_code": 1,
            "verdict": "NOT_ARMED",
            "blocker": "MISSING_SKILL_MD:delivery-claim-verifier",
        }
        path_b["sabotage"] = (
            "exclusive: deleted delivery-claim-verifier/SKILL.md in isolated "
            "skills root (--skills-root + --exclusive-skills-root)"
        )
        blockers = path_b.get("blockers") or []
        has_blocker = "MISSING_SKILL_MD:delivery-claim-verifier" in blockers
        path_b["pass"] = (
            path_b.get("exit_code") == 1
            and path_b.get("verdict") == "NOT_ARMED"
            and has_blocker
        )
        path_b["blocker_matched"] = has_blocker

    surfaces = assert_hardwire_surfaces(repo)
    surfaces_pass = all(s["status"] == "PASS" for s in surfaces)

    overall = "PASS" if path_a["pass"] and path_b["pass"] and surfaces_pass else "FAIL"
    proof = {
        "schema_version": "force_skill_gates_hardwire_proof_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "repo": str(repo),
        "path_a_armed": path_a,
        "path_b_not_armed": path_b,
        "hardwire_surfaces": surfaces,
        "overall_verdict": overall,
    }
    out = proofs / "FORCE_SKILL_GATES_HARDWIRE_PROOF.json"
    out.write_text(json.dumps(proof, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    md = proofs / "FORCE_SKILL_GATES_HARDWIRE_PROOF.md"
    md.write_text(
        "\n".join(
            [
                "# Force Skill Gates Hardwire Proof",
                "",
                f"- overall_verdict: **{overall}**",
                f"- path_a (healthy arm): pass={path_a['pass']} exit={path_a.get('exit_code')} verdict={path_a.get('verdict')}",
                f"- path_b (exclusive sabotage): pass={path_b['pass']} exit={path_b.get('exit_code')} verdict={path_b.get('verdict')} blocker=MISSING_SKILL_MD:delivery-claim-verifier",
                f"- hardwire_surfaces: {sum(1 for s in surfaces if s['status']=='PASS')}/{len(surfaces)} PASS",
                f"- proof_json: `{out}`",
                f"- proof_sha256: `{sha256_file(out)}`",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(json.dumps({"out": str(out), "overall_verdict": overall, "sha256": sha256_file(out)}, indent=2))
    return 0 if overall == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
