## Decision log (2026-05-06)

- **Canonical surface (GO for internal RUO development surface)**: `POST /api/ayesha/therapy-fit/bundle`, `POST /api/ayesha/therapy-fit/analyze` (**not yet “clinically serious” until P0 honesty fixes close**)
- **Quarantined surfaces (NO-GO as siblings of canonical)**:
  - `POST /api/ayesha/therapy-fit/targeted-brief` (legacy V1; explicit mock grading/overrides)
  - `GET /api/ayesha/therapy-fit/repurposing-arsenal` (legacy; ovarian-only universe + feasibility gate)

### Top blockers (decision-grade)
- **P0**: SPE enrichment can silently lock/unscope due to profile key-shape mismatch (`TF2-SLOP-002`)
- **P0**: IO gate consumes `p_resp` mapped directly from pathway score (probability semantics leak) (`TF2-SLOP-003`)
- **P0**: Trials fallback can report SQL provenance `MED` even when count=0 and SQLite missing (`TF2-SLOP-008`)
- **P0**: Mixed prefix allows consumers to call non-canonical engines and get plausible JSON (`TF2-SLOP-010`)
- **P0**: Heuristic/low-signal paths can still emit ranked drugs unless explicitly labeled (`TF2-SLOP-001`)
- **P0**: RNA-seq contract is not production-usable across SPE/IO/Prophet (units + wiring mismatch) (`RNASEQ-P0-001`)
- **P0**: Resistance gate plumbing slop (hardcoded drug_class + drops CA-125 series into Prophet) (`RES-OV-P0-001`)
- **P0**: Kill chain score semantics ambiguous for frontend (safety score vs risk polarity) (`RES-OV-P0-002`)

### Next fix order (pre-approved-fix gating required)
1) **Response honesty labels** for canonical bundle/analyze: explicit `engine_used`, `evidence_status`, `spe_status`, `io_status`, `resistance_status`
2) **SPE profile shape fix**: align builder output keys with SPE enrichment expectations (and surface `LOCKED_NO_EXPRESSION`)
3) **IO p_resp semantics fix**: rename field or add `p_resp_source="io_pathway_score"` + keep policy conservative
4) **Trials provenance fix**: do not emit `MoA_Trials_SQL/MED` when `count=0` and SQL path absent; expose `TRIALS_UNAVAILABLE`
5) **Route quarantine**: move legacy endpoints off `/api/ayesha/therapy-fit/*` or return explicit `surface_kind` + `use_instead`
6) **RNA-seq contract hardening**: add explicit expression contract markers + refuse unit mismatches; wire to SPE/IO/Prophet as explicit (not implicit)
7) **Resistance gate plumbing**: stop hardcoding drug_class; pass CA-125/timing context into Prophet (or explicitly mark dropped inputs)
8) **Kill chain semantics marker**: label polarity/semantics next to `kill_chain_score` so FE cannot invert accidentally

**Decision:** Canonical bundle/analyze is the only allowed surface for internal RUO development; not “clinically serious” until P0 honesty fixes close. Legacy endpoints are quarantine-only until route separation + explicit surface markers ship.

