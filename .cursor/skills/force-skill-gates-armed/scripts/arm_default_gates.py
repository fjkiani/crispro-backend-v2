#!/usr/bin/env python3
"""Fail-closed skill-arming receipt for force-skill-gates-armed.

Writes SKILLS_ARMED.json proving required SKILL.md + gate scripts exist on disk
and recording their SHA-256. Exit 0 only when verdict=ARMED.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DEFAULT_SKILLS = [
    "force-skill-gates-armed",
    "anti-sandbagging-iron-cage",
    "statistical-cohort-honesty-gate",
    "delivery-claim-verifier",
]

GATE_SCRIPTS = [
    ("audit_receipt_gate.py", "anti-sandbagging-iron-cage/scripts/audit_receipt_gate.py"),
    ("check_cohort_stats.py", "statistical-cohort-honesty-gate/scripts/check_cohort_stats.py"),
    ("verify_delivery_claims.py", "delivery-claim-verifier/scripts/verify_delivery_claims.py"),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def candidate_skill_roots(
    explicit: Optional[Path],
    start: Path,
    exclusive: bool = False,
) -> List[Path]:
    roots: List[Path] = []
    if explicit is not None:
        roots.append(explicit.resolve())
        if exclusive:
            return roots
    # Walk up from CWD / start for .cursor/skills
    cur = start.resolve()
    for p in [cur, *cur.parents]:
        cand = p / ".cursor" / "skills"
        if cand.is_dir():
            roots.append(cand)
    home = Path.home() / ".cursor" / "skills"
    if home.is_dir():
        roots.append(home)
    # Multi-repo cloud workspaces: /agent/repos/<repo>/.cursor/skills
    agent_repos = Path("/agent/repos")
    if agent_repos.is_dir():
        for repo in sorted(agent_repos.iterdir()):
            cand = repo / ".cursor" / "skills"
            if cand.is_dir():
                roots.append(cand)
    # Dedup preserve order
    out: List[Path] = []
    seen = set()
    for r in roots:
        key = str(r)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def resolve_skill_md(name: str, roots: List[Path]) -> Optional[Path]:
    for root in roots:
        p = root / name / "SKILL.md"
        if p.is_file():
            return p
    return None


def resolve_gate_script(rel: str, roots: List[Path], repo_scripts: List[Path]) -> Optional[Path]:
    # Prefer skill-packaged script
    for root in roots:
        p = root / rel
        if p.is_file():
            return p
    # Fallback: repo scripts/ copies if someone mirrored them
    script_name = Path(rel).name
    for d in repo_scripts:
        p = d / script_name
        if p.is_file():
            return p
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Arm default fail-closed skill gates")
    ap.add_argument("--task", required=True, help="Short task id for the receipt")
    ap.add_argument("--out", required=True, help="Output SKILLS_ARMED.json path")
    ap.add_argument(
        "--skills-root",
        default=None,
        help="Optional explicit .cursor/skills directory",
    )
    ap.add_argument(
        "--exclusive-skills-root",
        action="store_true",
        help="Only search --skills-root (for sabotage/negative proofs)",
    )
    ap.add_argument(
        "--extra-skill",
        action="append",
        default=[],
        help="Additional skill name to require (repeatable)",
    )
    args = ap.parse_args()

    start = Path.cwd()
    explicit = Path(args.skills_root) if args.skills_root else None
    if args.exclusive_skills_root and explicit is None:
        print("--exclusive-skills-root requires --skills-root", file=sys.stderr)
        return 2
    roots = candidate_skill_roots(explicit, start, exclusive=args.exclusive_skills_root)
    repo_script_dirs = []
    if not args.exclusive_skills_root:
        repo_script_dirs = [
            start / "scripts",
            start / "scripts" / "audit",
            start / ".cursor" / "skills",
        ]

    required = list(DEFAULT_SKILLS) + list(args.extra_skill)
    skills_read: List[Dict] = []
    blockers: List[str] = []

    for name in required:
        path = resolve_skill_md(name, roots)
        if path is None:
            blockers.append(f"MISSING_SKILL_MD:{name}")
            skills_read.append({"name": name, "path": None, "sha256": None, "status": "MISSING"})
            continue
        digest = sha256_file(path)
        skills_read.append(
            {
                "name": name,
                "path": str(path),
                "sha256": digest,
                "status": "PRESENT",
            }
        )

    gate_scripts_present: List[Dict] = []
    for script_name, rel in GATE_SCRIPTS:
        path = resolve_gate_script(rel, roots, repo_script_dirs)
        if path is None:
            blockers.append(f"MISSING_GATE_SCRIPT:{script_name}")
            gate_scripts_present.append(
                {"script": script_name, "path": None, "sha256": None, "status": "MISSING"}
            )
            continue
        gate_scripts_present.append(
            {
                "script": script_name,
                "path": str(path),
                "sha256": sha256_file(path),
                "status": "PRESENT",
            }
        )

    verdict = "ARMED" if not blockers else "NOT_ARMED"
    receipt = {
        "schema_version": "skills_armed_v1",
        "task": args.task,
        "armed_at_utc": datetime.now(timezone.utc).isoformat(),
        "skills_roots_searched": [str(r) for r in roots],
        "skills_read": skills_read,
        "gate_scripts_present": gate_scripts_present,
        "verdict": verdict,
        "blockers": blockers,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(out_path), "verdict": verdict, "blockers": blockers}, indent=2))
    return 0 if verdict == "ARMED" else 1


if __name__ == "__main__":
    sys.exit(main())
