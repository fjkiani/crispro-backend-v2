# Track B Claim Forensics v1

Adversarial claim-forensics audit of the Track B v3 receipt claim
(518 samples / 52 events / OOF AUC 0.6438 / Brier 0.22715 / p 0.004975)
against the pinned data branch `data/track-b-public-cohorts-v1` @
`1e3fbafd78edcfdbe74953cf6f3f1832295c39a2` (byte-unchanged).

RESEARCH USE ONLY. NOT FOR CLINICAL DECISION-MAKING.

## Layout

- `FORENSIC_REPORT.md` (in `deliverables/`) — capstone report answering the eight
  mandated questions; start here.
- `deliverables/` — the 21 committed audit artifacts (JSON + MD + figures + OOF CSV).
- `code/` — the 16 drivers that generate the deliverables (11 Python analysis
  drivers, 4 R scripts for the curatedOvarianData extraction/deduplication
  channels, and the v1.1 reference findings script that is the reproduction
  target). All paths are env-overridable; see `run_audit.py` docstring.
- `run_audit.py` — regenerates every deliverable and verifies sha256 equality
  against `deliverables/`. All deliverables are deterministic (no run-time
  timestamps); equality is byte-exact.
- Tests: `api/services/resistance_prophet/research/tests/test_track_b_forensics_v1.py`.

## Headline tokens

| Question | Token |
|---|---|
| 518/52 origin | `TRACK_B_518_SAMPLE_ORIGIN = INFERRED_ONLY` |
| Endpoint semantics | `MISLABELED_ENDPOINT` (diagnosis-anchored recurrence window framed as PFS) |
| 26-sample blacklist | `CANONICAL_BLACKLIST_ACCEPTED_ON_PACKAGE_AUTHORITY_NOT_INDEPENDENTLY_VERIFIED` |
| Original model | `ORIGINAL_TRACK_B_MODEL_NOT_REPRODUCIBLE_FROM_SHIPPED_ARTIFACTS` |
| Evidence grade | original claim **L1**; strongest supportable claim **L2** (14-gene LOCO discrimination-only, RUO) |
