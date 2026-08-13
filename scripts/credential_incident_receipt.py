#!/usr/bin/env python3
"""Enumerate tracked-secret exposure and emit a receipt that never prints a value.

The rule this script enforces is that an incident report has to be actionable
without itself becoming a second copy of the leak.  For every tracked dotenv
file we walk the whole reachable history, read each blob, and record - per
commit, per key - only:

  * the key name (``SUPABASE_SERVICE_KEY``),
  * whether a non-empty value was present at that commit,
  * ``sha256(value)`` truncated to 16 hex chars, which is enough to tell two
    distinct secrets apart and to confirm later that rotation actually
    changed the value, and
  * the value's character length and charset class.

A truncated SHA-256 of a >=40-char high-entropy token is not invertible, so
the receipt can be committed to the repository and handed to an auditor.

Exit status is 1 when at least one live (non-empty) secret is still present at
HEAD, because that is the condition that requires owner rotation before any
history rewrite.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

# Key names that carry a credential rather than a hostname or a flag. Matched
# case-insensitively against the whole key, so SUPABASE_SERVICE_KEY and
# ASTRA_DB_APPLICATION_TOKEN both hit.
SECRET_KEY_PATTERN = re.compile(
    r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|DSN|PRIVATE)", re.IGNORECASE
)

# Keys that match the pattern but are structurally not secrets.
SECRET_KEY_ALLOWLIST = frozenset({"SUPABASE_URL", "KEY_PREFIX"})

# A value that is obviously a placeholder rather than a live credential.
PLACEHOLDER = re.compile(
    r"^(your[-_ ]|<|\$\{|xxx+$|changeme|placeholder|todo|none|null|\"\"|''|)$",
    re.IGNORECASE,
)


def sh(*args: str) -> str:
    return subprocess.run(
        args, capture_output=True, text=True, check=True, cwd=REPO
    ).stdout


def sh_ok(*args: str) -> str | None:
    proc = subprocess.run(args, capture_output=True, text=True, cwd=REPO)
    return proc.stdout if proc.returncode == 0 else None


def classify_charset(value: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+", value):
        return "jwt_three_segment"
    if re.fullmatch(r"[0-9a-fA-F]+", value):
        return "hex"
    if re.fullmatch(r"[A-Za-z0-9+/=]+", value):
        return "base64ish"
    return "mixed"


@dataclass
class KeyObservation:
    key: str
    present: bool
    value_sha256_16: str | None
    value_len: int
    charset: str
    placeholder: bool


@dataclass
class BlobObservation:
    commit: str
    committed_at: str
    subject: str
    blob_sha: str
    keys: list[KeyObservation] = field(default_factory=list)


def parse_dotenv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if not SECRET_KEY_PATTERN.search(k) or k in SECRET_KEY_ALLOWLIST:
            continue
        out[k] = v
    return out


def observe(path: str) -> list[BlobObservation]:
    """Every commit that touched ``path``, with per-key fingerprints."""
    log = sh_ok(
        "git", "log", "--all", "--format=%H\t%aI\t%s", "--", path
    )
    if not log:
        return []
    observations: list[BlobObservation] = []
    for line in log.strip().splitlines():
        commit, iso, subject = line.split("\t", 2)
        blob = sh_ok("git", "show", f"{commit}:{path}")
        if blob is None:
            continue  # deleted at this commit
        blob_sha = sh_ok("git", "rev-parse", f"{commit}:{path}")
        keys = []
        for k, v in parse_dotenv(blob).items():
            is_placeholder = bool(PLACEHOLDER.match(v))
            keys.append(
                KeyObservation(
                    key=k,
                    present=bool(v) and not is_placeholder,
                    value_sha256_16=(
                        hashlib.sha256(v.encode()).hexdigest()[:16] if v else None
                    ),
                    value_len=len(v),
                    charset=classify_charset(v) if v else "empty",
                    placeholder=is_placeholder,
                )
            )
        observations.append(
            BlobObservation(
                commit=commit,
                committed_at=iso,
                subject=subject,
                blob_sha=(blob_sha or "").strip(),
                keys=sorted(keys, key=lambda o: o.key),
            )
        )
    return observations


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--repo", type=Path, default=Path.cwd())
    args = ap.parse_args()

    global REPO
    REPO = str(args.repo)

    # Candidate paths come from REACHABLE HISTORY, never from the index.
    # Sourcing them from `git ls-files` makes the scanner blind the instant
    # the files are untracked - the remediation commit would silently reduce
    # the audit's coverage to zero and the receipt would report a clean repo
    # while eight live credentials sat in history. Take the union of every
    # path any reachable commit ever touched with the current index.
    historical = set(
        sh("git", "log", "--all", "--pretty=format:", "--name-only").split("\n")
    )
    indexed = set(sh("git", "ls-files").splitlines())
    universe = {p for p in (historical | indexed) if p}

    tracked = sorted(p for p in universe if Path(p).name.startswith(".env"))
    venv_tracked = [p for p in indexed if p.startswith(".venv/")]
    venv_historical = sorted(p for p in universe if p.startswith(".venv/"))
    head = sh("git", "rev-parse", "HEAD").strip()

    files = {}
    live_at_head: list[str] = []
    for path in sorted(tracked):
        obs = observe(path)
        # Read the blob AT HEAD directly. Do NOT look for HEAD in the list of
        # commits that touched the file: a file is tracked at HEAD whenever the
        # tree at HEAD contains it, which is almost never the same thing as
        # "HEAD modified it". Searching the touch-log produced a false
        # NO_LIVE_SECRET_AT_HEAD for .env.supabase_test, whose last modifying
        # commit is d3b20d10 while HEAD is e55cb598.
        head_blob = sh_ok("git", "show", f"{head}:{path}")
        head_keys = (
            [
                KeyObservation(
                    key=k,
                    present=bool(v) and not bool(PLACEHOLDER.match(v)),
                    value_sha256_16=(
                        hashlib.sha256(v.encode()).hexdigest()[:16] if v else None
                    ),
                    value_len=len(v),
                    charset=classify_charset(v) if v else "empty",
                    placeholder=bool(PLACEHOLDER.match(v)),
                )
                for k, v in parse_dotenv(head_blob).items()
            ]
            if head_blob is not None
            else []
        )
        live_keys = sorted(k.key for k in head_keys if k.present)
        if live_keys:
            live_at_head.append(path)
        files[path] = {
            "tracked_at_head": head_blob is not None,
            "live_secret_keys_at_head": live_keys,
            "head_key_fingerprints": [
                asdict(k) for k in sorted(head_keys, key=lambda o: o.key)
            ],
            "n_commits_containing_file": len(obs),
            "exposure": [asdict(o) for o in obs],
        }

    # Exposure is a property of REACHABLE HISTORY, not of HEAD. Untracking a
    # file empties it out of future checkouts and changes nothing about who
    # can read the value: every commit under `exposure` still carries the
    # blob. Deriving `status` from HEAD would therefore let the untracking
    # commit itself flip this receipt to green while the credential is still
    # live and still recoverable by anyone with read access. Status stays
    # ROTATION_REQUIRED until the owner confirms a rotation out of band.
    exposed_in_history: dict[str, list[str]] = {}
    for path, meta in files.items():
        keys = sorted(
            {
                k["key"]
                for e in meta["exposure"]
                for k in e["keys"]
                if k["present"]
            }
        )
        if keys:
            exposed_in_history[path] = keys
    # Blast radius: which refs can still reach a commit that carries a live
    # secret. This is the set of places the value must be assumed to have
    # travelled to - forks, CI caches and existing clones of any of these.
    exposing_commits = sorted(
        {
            e["commit"]
            for meta in files.values()
            for e in meta["exposure"]
            if any(k["present"] for k in e["keys"])
        }
    )
    blast_radius: dict[str, list[str]] = {}
    for commit in exposing_commits:
        refs = sh_ok("git", "branch", "-a", "--contains", commit) or ""
        blast_radius[commit] = sorted(
            r.strip().lstrip("* ").strip()
            for r in refs.splitlines()
            if r.strip() and "->" not in r
        )

    distinct_secret_fingerprints = sorted(
        {
            k["value_sha256_16"]
            for meta in files.values()
            for e in meta["exposure"]
            for k in e["keys"]
            if k["present"] and k["value_sha256_16"]
        }
    )

    receipt = {
        "incident": "TRACKED_CREDENTIAL_IN_GIT",
        "repository": sh("git", "config", "--get", "remote.origin.url").strip(),
        "head_commit": head,
        "branch": sh("git", "rev-parse", "--abbrev-ref", "HEAD").strip(),
        "status": (
            "ROTATION_REQUIRED" if exposed_in_history else "NO_LIVE_SECRET_IN_HISTORY"
        ),
        "status_basis": (
            "reachable git history, not the HEAD tree: untracking a file does "
            "not reduce exposure, so an untracking commit must not be able to "
            "clear this status"
        ),
        "secrets_exposed_in_reachable_history": exposed_in_history,
        "exposing_commits": exposing_commits,
        "blast_radius_refs_containing_each_exposing_commit": blast_radius,
        "n_distinct_secret_values_exposed": len(distinct_secret_fingerprints),
        "distinct_secret_value_fingerprints": distinct_secret_fingerprints,
        "remediation_claimed": False,
        "remediation_note": (
            "Untracking the file removes it from the working tree of future "
            "clones. It does NOT remove the value from history: every commit "
            "listed under `exposure` still contains the blob and anyone with "
            "read access to the repository (or to any existing clone, fork, "
            "or CI cache) can recover it. The credential must therefore be "
            "treated as compromised and rotated by the owner. History rewrite "
            "is deliberately NOT performed here: rewriting before rotation "
            "destroys the audit trail while leaving the live key valid, and "
            "invalidates every outstanding clone for no security gain."
        ),
        "files_with_live_secret_at_head": live_at_head,
        "n_tracked_venv_entries_at_head": len(venv_tracked),
        "n_venv_entries_in_reachable_history": len(venv_historical),
        "venv_sample": venv_historical[:5],
        "value_disclosure_policy": (
            "No credential value appears in this receipt. Each value is "
            "fingerprinted as sha256(value)[:16], which distinguishes two "
            "secrets and confirms rotation changed the value, and is not "
            "invertible for a high-entropy token."
        ),
        "files": files,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(f"wrote {args.out}")
    print(f"status={receipt['status']}")
    print(f"files_with_live_secret_at_head={live_at_head}")
    print(f"tracked_venv_entries={len(venv_tracked)}")
    return 1 if live_at_head else 0


if __name__ == "__main__":
    sys.exit(main())
