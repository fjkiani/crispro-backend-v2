# Therapy Fit v2 Slop Proofs

**Status:** PRODUCTION CLOSED for the five P0 SLOP closure tests.

**Scope:** Executable receipt for the AK / ovarian Therapy Fit v2 hardening items tracked as `TF2-SLOP-001`, `TF2-SLOP-002`, `TF2-SLOP-003`, `TF2-SLOP-008`, and `TF2-SLOP-010`.

**Proof file:** `tests/audit/test_therapy_fit_v2_slop_proofs.py`

**Closure commit:** `6337dcb1` (`fix(slop): close TF2-SLOP-001/002/003/008/010 + TF3-SL-BRIDGE-001`)

**Supplemental closure commit:** `ea4adda0` (`fix(slop): close SLOP-001 bundle gap + SLOP-003 AWAITING_DATA gap`)

**Strict proof command:**

```bash
cd oncology-coPilot/oncology-backend-minimal
PYTHONPATH=. python3 -m pytest -q \
  tests/audit/test_ayesha_bundle_overread_trace.py \
  tests/audit/test_therapy_fit_v2_high_risk_behaviors.py \
  tests/audit/test_therapy_fit_v2_slop_proofs.py
```

**Observed result on `fix/res-ov-p0-009-to-main`:** `27 passed`, `0 xfail`, `0 failed`.

**Full audit command:**

```bash
cd oncology-coPilot/oncology-backend-minimal
PYTHONPATH=. python3 -m pytest -q tests/audit/
```

**Observed result on `fix/res-ov-p0-009-to-main`:** `54 passed`, `0 xfail`, `0 failed`.

The original `xfail(strict=True)` markers have been removed from the five closure tests. The remaining `_xfail()` helper and comment in the test file are stale scaffolding only; the closure tests themselves now execute strictly.

---

## TF2-SLOP-001: Canonical Honesty Labels

**Risk:** The canonical AK Therapy Fit efficacy payload could present low-signal or heuristic outputs as fully evaluated scores.

**Fix applied:** `run_therapy_fit_analysis()` now returns an `honesty` dictionary with explicit `sequence_engine`, `evidence_status`, and `heuristic_sequence_used` fields. The `/bundle` response surfaces `efficacy["honesty"]` through the L1 efficacy object.

**Response-level field added:** `levels.L1.efficacy.honesty`

**Closure test:** `test_closure_tf2_slop_001_canonical_efficacy_includes_honesty_labels`

**Result:** PASS

---

## TF2-SLOP-002: SPE Shape Consistency

**Risk:** L1 profile construction did not guarantee the keys consumed by SPE and IO enrichment, creating hidden shape mismatch risk.

**Fix applied:** `build_profile_for_level("l1")` exposes `profile["germline"]["mutations"]` and `profile["expression_data"]`, while missing expression keeps the gate explicitly locked instead of silently implying a complete score.

**Response-level field added:** `decision_result.spe_gate_status` remains visible for missing expression paths.

**Closure tests:** `test_closure_tf2_slop_002_profile_has_spe_shape_keys`, `test_closure_tf2_slop_002_missing_expression_exposes_locked_gate_status`

**Result:** PASS

---

## TF2-SLOP-003: IO `p_resp` Source Semantics

**Risk:** IO `p_resp` looked like a model probability even though it was proxy-derived from pathway score, and the `AWAITING_DATA` path lacked source labels.

**Fix applied:** Both the full IO decision path and the `AWAITING_DATA` early-return path emit explicit source and semantic labels.

**Response-level fields added:** `decision_result.p_resp_source="io_pathway_score"`, `decision_result.p_resp_semantics="proxy_probability"`

**Closure test:** `test_closure_tf2_slop_003_io_p_resp_has_source_semantics_markers`

**Result:** PASS

---

## TF2-SLOP-008: Trials Provenance Fallback

**Risk:** When the trial service failed and the SQLite source was absent, the response could return `count=0` while still implying SQL-backed provenance.

**Fix applied:** The missing-SQL fallback no longer claims `MoA_Trials_SQL`; provenance confidence is downgraded to `LOW`.

**Response-level field added:** Low-confidence non-SQL provenance for unavailable trial counts.

**Closure test:** `test_closure_tf2_slop_008_trials_provenance_not_sql_when_count_zero_and_sql_missing`

**Result:** PASS

---

## TF2-SLOP-010: Legacy Repurposing Arsenal Markers

**Risk:** The legacy repurposing arsenal could appear patient-facing and canonical despite being heuristic-heavy and separate from the canonical AK bundle.

**Fix applied:** `get_repurposing_arsenal()` emits structured deprecation metadata and points clients to the canonical `/api/ayesha/therapy-fit/bundle` surface.

**Response-level fields added:** `meta.deprecated=true`, `meta.surface_kind="legacy_repurposing_arsenal_v1"`, `meta.use_instead="/api/ayesha/therapy-fit/bundle"`

**Closure test:** `test_closure_tf2_slop_010_repurposing_arsenal_emits_deprecation_markers`

**Result:** PASS

---

## Summary table

| Issue | Title | Response field(s) added | Closure test | Result |
|---|---|---|---|---|
| TF2-SLOP-001 | Heuristic scoring without honesty labels | `efficacy.honesty` (bundle + analyze) | `test_closure_tf2_slop_001_canonical_efficacy_includes_honesty_labels` | PASS |
| TF2-SLOP-002 | SPE key-shape mismatch | `decision_result.spe_gate_status` | `test_closure_tf2_slop_002_profile_has_spe_shape_keys` + `..._locked_gate_status` | PASS |
| TF2-SLOP-003 | IO p_resp semantics leak | `p_resp_source`, `p_resp_semantics`, `p_resp_note` | `test_closure_tf2_slop_003_io_p_resp_has_source_semantics_markers` | PASS |
| TF2-SLOP-008 | Trials SQL provenance when DB missing | `access_bonus.source = Trials_Unavailable_No_DB`, `confidence = LOW` | `test_closure_tf2_slop_008_trials_provenance_not_sql_when_count_zero_and_sql_missing` | PASS |
| TF2-SLOP-010 | Legacy route no deprecation marker | `meta.deprecated`, `meta.surface_kind`, `meta.use_instead` | `test_closure_tf2_slop_010_repurposing_arsenal_emits_deprecation_markers` | PASS |

---

## Production Readiness Verdict

The five P0 SLOP backend closure tests are production-closed on `fix/res-ov-p0-009-to-main` and on `origin/main` ancestry through `6337dcb1` / `ea4adda0`.

Backend AK Therapy Fit is no longer blocked by these five SLOP items. The remaining production risk is frontend consumption: the UI must surface these response-level honesty/degraded/legacy markers instead of presenting the old Targeted Brief or repurposing surfaces as canonical.

See `docs/audits/frontend_ak_audit.md` for the full frontend gap analysis and open issue register (FE-AK-001 through FE-AK-005).
