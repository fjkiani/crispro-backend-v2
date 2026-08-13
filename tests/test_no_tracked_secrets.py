"""Fail the build if a credential file or a virtualenv is tracked by git.

This is the regression half of the credential incident: untracking
``.env.supabase_test`` and the 1112 ``.venv/`` entries fixes the repository
once, but nothing stops the next ``git add -A`` from putting them straight
back.  The ``.gitignore`` rules that were supposed to prevent this
(``.env``, ``.env.*``, ``.venv/``) had been in the file the whole time and
were completely inert, because **gitignore is only consulted for untracked
paths** - once a file is in the index git keeps updating it forever and
never re-reads the ignore rules.  A test is therefore the only mechanism
that actually holds.

The test asserts on ``git ls-files`` (the index), not on the filesystem: a
developer keeping a local ``.env`` is fine and expected, committing one is
not.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

# Paths that must never be tracked. Each entry is (predicate, human reason).
FORBIDDEN = {
    "dotenv_credential_file": lambda p: Path(p).name.startswith(".env")
    and not Path(p).name.endswith((".example", ".template", ".sample")),
    "virtualenv_directory": lambda p: p.startswith(".venv/")
    or p.startswith("venv/")
    or "/site-packages/" in p,
    "private_key_material": lambda p: Path(p).suffix in {".pem", ".p12", ".pfx", ".key"}
    # certifi ships a public CA bundle, not private key material.
    and "certifi" not in p,
}


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.splitlines()


@pytest.fixture(scope="module")
def tracked() -> list[str]:
    return tracked_files()


@pytest.mark.parametrize("category", sorted(FORBIDDEN))
def test_no_forbidden_paths_are_tracked(category: str, tracked: list[str]) -> None:
    predicate = FORBIDDEN[category]
    offenders = sorted(p for p in tracked if predicate(p))
    assert not offenders, (
        f"{len(offenders)} path(s) in category {category!r} are tracked by git.\n"
        f"First 10: {offenders[:10]}\n"
        "Untrack them with `git rm --cached <path>` and confirm .gitignore "
        "covers them. Note that adding a .gitignore rule alone does NOT "
        "untrack an already-tracked file."
    )


def test_gitignore_covers_the_untracked_credential_files() -> None:
    """The ignore rules must actually be effective now that nothing is tracked.

    Asserted via `git check-ignore`, which evaluates the real rule stack
    (repo .gitignore + excludes + global), rather than by grepping the file -
    a rule can be present and still be overridden by a later negation.
    """
    probes = [
        ".env",
        ".env.supabase_test",
        ".env.astra",
        ".env.bak",
        ".venv/lib/python3.9/site-packages/certifi/cacert.pem",
        "venv/bin/activate",
    ]
    proc = subprocess.run(
        ["git", "check-ignore", "--no-index", "-v", *probes],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    ignored = {line.rsplit("\t", 1)[-1] for line in proc.stdout.splitlines()}
    missing = [p for p in probes if p not in ignored]
    assert not missing, (
        f"these paths are NOT matched by any ignore rule: {missing}\n"
        f"git check-ignore output:\n{proc.stdout}"
    )


def test_credential_incident_receipt_exists_and_declares_rotation_state() -> None:
    """The incident receipt is part of the deliverable, not a scratch file."""
    import json

    receipt_path = REPO_ROOT / "artifacts" / "security" / "credential_incident_receipt.json"
    assert receipt_path.exists(), (
        f"missing {receipt_path.relative_to(REPO_ROOT)}; regenerate with "
        "`python scripts/credential_incident_receipt.py --out "
        "artifacts/security/credential_incident_receipt.json`"
    )
    receipt = json.loads(receipt_path.read_text())
    assert receipt["status"] in {"ROTATION_REQUIRED", "ROTATED_CONFIRMED_BY_OWNER"}
    # Remediation may only be claimed once the owner confirms rotation.
    if receipt["status"] == "ROTATION_REQUIRED":
        assert receipt["remediation_claimed"] is False, (
            "receipt claims remediation while still marked ROTATION_REQUIRED"
        )
    # No credential value may appear in the receipt. Every recorded
    # fingerprint must be a 16-hex-char truncated digest.
    import re

    blob = receipt_path.read_text()
    for match in re.finditer(r'"value_sha256_16":\s*"([^"]*)"', blob):
        assert re.fullmatch(r"[0-9a-f]{16}", match.group(1)), match.group(1)
