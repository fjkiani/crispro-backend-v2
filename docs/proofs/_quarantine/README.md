# Quarantined Phase 0/1 receipts

These JSON files claimed Cloud/local upserts (e.g. 5287 points) and retrieve hits
from an agent VM that had a **non-committed** `/tmp` corpus symlink.

They are **not** clean-clone proof: `data/aacr_2026/embeddings/all_units.jsonl`
is gitignored and was not on the branch.

Authoritative corpus digest for fetch verification:
`scripts/aacr_index/CORPUS_MANIFEST.json` + `scripts/aacr_index/fetch_corpus.sh`.

Do not cite these quarantined files as CI/clean-clone evidence.
