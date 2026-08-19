#!/usr/bin/env python3
"""Workstream A (part 1): repository archaeology for the Track B claim.

Searches every reachable ref of crispro-backend-v2 (local heads, all 26 remote
heads, bundle-only refs) plus targeted sweeps of the two Brenus checkouts for:
  - magic numbers: 0.6438, 0.22715, 0.004975, 518, 52
  - terms: model_53, PFI, PFI-6, platinum-free, platinum free
  - five-cohort list anchor: GSE17260 (only in claim-relevant files)
Output: structured JSON with per-pattern hits (deduped by path+line, refs listed)
and pickaxe first-introduction commits.
"""
import json, re, subprocess, sys
from pathlib import Path
import os

REPO = os.environ.get("TRACK_B_REPO", "/workspace/crispro-backend-v2")
OUT = Path(os.environ.get("TRACK_B_AUDIT_OUT", "/workspace/forensics/out"))
OUT.mkdir(parents=True, exist_ok=True)

def git(*args, cwd=REPO, check=False):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} -> {r.returncode}: {r.stderr[:500]}")
    return r

# ---- ref corpus (exclude origin/HEAD symref and the audit branch itself) ----
refs = [l.strip() for l in git("for-each-ref", "--format=%(refname)").stdout.splitlines()
        if l.strip() and not l.endswith("origin/HEAD")
        and l.strip() != "refs/heads/audit/track-b-claim-forensics-v1"]

DISTINCTIVE = ["0.6438", "0.22715", "0.004975", "model_53", "PFI-6", "platinum-free",
               "platinum free", "PFI6"]
# PFI as standalone token (word-boundary-ish via regex)
REGEX_PATTERNS = {"PFI_token": r"\bPFI\b"}
CONTEXT_NUMBERS = ["518", "52"]
CLAIM_PATH_RE = re.compile(r"track_?b|resistance_prophet|model_53|platinum|ov_plat|w3|benchmark|MODEL_CARD|receipt|dossier", re.I)

def grep_ref(pattern, ref, extra=None, use_regex=False):
    """Return list of (path, lineno, line)."""
    args = ["grep", "-nI", "--no-color"]
    if not use_regex:
        args += ["-F"]
    args += ["-e", pattern, ref, "--"]
    if extra:
        args += extra
    r = git(*args)
    hits = []
    if r.returncode in (0, 1):
        for line in r.stdout.splitlines():
            # format: <ref>:<path>:<lineno>:<text>
            m = re.match(r"^[^:]*:(.*?):(\d+):(.*)$", line)
            if m:
                hits.append((m.group(1), int(m.group(2)), m.group(3)[:400]))
    return hits

def pickaxe_first(pattern, use_regex=False):
    """First commit (oldest) that changed the count of `pattern`, across all refs."""
    args = ["log", "--all", "--reverse", "--format=%H|%aI|%s"]
    args += (["-G", pattern] if use_regex else ["-S", pattern])
    r = git(*args)
    lines = [l for l in r.stdout.splitlines() if "|" in l]
    if not lines:
        return None
    h, d, s = lines[0].split("|", 2)
    return {"commit": h, "date": d, "subject": s[:200], "n_touching_commits": len(lines)}

result = {"refs_searched": refs, "n_refs": len(refs), "patterns": {}}

for pat in DISTINCTIVE:
    hits_by_key = {}
    for ref in refs:
        for path, ln, text in grep_ref(pat, ref):
            key = (path, ln, text)
            hits_by_key.setdefault(key, set()).add(ref)
    entries = [{"path": k[0], "line": k[1], "text": k[2], "refs": sorted(v)}
               for k, v in sorted(hits_by_key.items())]
    result["patterns"][pat] = {
        "n_unique_hits": len(entries),
        "hits": entries[:300],
        "truncated": len(entries) > 300,
        "pickaxe_first": pickaxe_first(pat),
    }
    print(f"{pat:>16}: {len(entries)} unique hits", flush=True)

for name, rx in REGEX_PATTERNS.items():
    hits_by_key = {}
    for ref in refs:
        for path, ln, text in grep_ref(rx, ref, use_regex=True):
            key = (path, ln, text)
            hits_by_key.setdefault(key, set()).add(ref)
    entries = [{"path": k[0], "line": k[1], "text": k[2], "refs": sorted(v)}
               for k, v in sorted(hits_by_key.items())]
    result["patterns"][name] = {
        "n_unique_hits": len(entries),
        "hits": entries[:400],
        "truncated": len(entries) > 400,
        "pickaxe_first": pickaxe_first(rx, use_regex=True),
    }
    print(f"{name:>16}: {len(entries)} unique hits", flush=True)

# ---- context numbers 518 / 52: only inside claim-relevant files ----
# claim-relevant = files that hit any distinctive pattern OR whose path matches CLAIM_PATH_RE
claim_files = set()
for pat, blob in result["patterns"].items():
    for h in blob["hits"]:
        claim_files.add(h["path"])
for ref in refs:
    r = git("ls-tree", "-r", "--name-only", ref)
    for p in r.stdout.splitlines():
        if CLAIM_PATH_RE.search(p):
            claim_files.add(p)
claim_files = sorted(claim_files)
result["claim_relevant_files"] = claim_files
print(f"\nclaim-relevant files: {len(claim_files)}", flush=True)

for pat in CONTEXT_NUMBERS:
    hits_by_key = {}
    rx = rf"(?<![0-9.]){pat}(?![0-9])"  # not part of a longer number
    for ref in refs:
        r = git("grep", "-nI", "--no-color", "-P", "-e", rx, ref, "--", *claim_files[:4000])
        if r.returncode in (0, 1):
            for line in r.stdout.splitlines():
                m = re.match(r"^[^:]*:(.*?):(\d+):(.*)$", line)
                if m:
                    key = (m.group(1), int(m.group(2)), m.group(3)[:400])
                    hits_by_key.setdefault(key, set()).add(ref)
    entries = [{"path": k[0], "line": k[1], "text": k[2], "refs": sorted(v)}
               for k, v in sorted(hits_by_key.items())]
    result["patterns"][pat] = {
        "n_unique_hits": len(entries),
        "hits": entries[:400],
        "truncated": len(entries) > 400,
        "pickaxe_first": None,
        "note": "searched only inside claim-relevant files with numeric-boundary regex",
    }
    print(f"{pat:>16}: {len(entries)} unique hits (claim-relevant files only)", flush=True)

# ---- Brenus targeted sweep (distinctive patterns only) ----
brenus = {}
for repo in os.environ.get("TRACK_B_EXTRA_REPOS", "/workspace/Brenus,/workspace/brenus_push").split(","):
    if not Path(repo).exists():
        continue
    rrefs = [l.strip() for l in subprocess.run(
        ["git", "for-each-ref", "--format=%(refname)"], cwd=repo,
        capture_output=True, text=True).stdout.splitlines() if l.strip()]
    for pat in DISTINCTIVE + ["PFI_token"]:
        use_rx = pat == "PFI_token"
        pattern = r"\bPFI\b" if use_rx else pat
        seen = {}
        for ref in rrefs:
            args = ["grep", "-nI", "--no-color"] + ([] if use_rx else ["-F"]) + ["-e", pattern, ref, "--"]
            r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
            if r.returncode in (0, 1):
                for line in r.stdout.splitlines():
                    m = re.match(r"^[^:]*:(.*?):(\d+):(.*)$", line)
                    if m:
                        seen.setdefault((m.group(1), int(m.group(2)), m.group(3)[:300]), set()).add(ref)
        brenus.setdefault(repo, {})[pat] = [
            {"path": k[0], "line": k[1], "text": k[2], "refs": sorted(v)} for k, v in sorted(seen.items())
        ][:100]
        brenus[repo][pat + "__n"] = len(seen)
result["brenus_sweep"] = brenus

# ---- full commit timeline (for timing analysis) ----
r = git("log", "--all", "--format=%H|%aI|%cI|%d|%s")
result["commit_timeline"] = [
    dict(zip(["commit", "author_date", "commit_date", "decorations", "subject"], l.split("|", 4)))
    for l in r.stdout.splitlines()
]
result["n_commits"] = len(result["commit_timeline"])

out = OUT / "archaeology_raw.json"
out.write_text(json.dumps(result, indent=2) + "\n")
print(f"\nwrote {out} ({out.stat().st_size} bytes)")
print(f"commits in corpus: {result['n_commits']}")
