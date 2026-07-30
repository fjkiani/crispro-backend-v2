# Backend Load-Time Contract Closure Receipt

**Date:** 2026-05-10
**Repo:** crispro-backend-v2 (main)
**Scope:** Backend contract only. Frontend code-splitting (route lazy loading, manual chunks,
CoPilot lazy shell, Ayesha dashboard progressive hydration) is in the oncology-coPilot repo
and is tracked separately.

---

## What This Closes

The frontend performance audit (AYESHA_DASHBOARD_AUDIT.md) identified that Ayesha landing
pages block first meaningful render on full care orchestration. The backend must provide a
lite-mode contract so the frontend can request only the minimum data needed for first paint.

This receipt documents the backend contract changes that enable that pattern.

---

## Changes Landed

### 1. Lite First-Paint Flags — `POST /api/ayesha/complete_care_v2`

Two new optional request fields added to `CompleteCareV2Request`:

| Flag | Default | Effect when True |
|---|---|---|
| `skip_auxiliary_parallel_requests` | `false` | Skips BEFORE execution: food validator, supplement recommendations, resistance playbook, SAE Phase 2 (sae_features, resistance_alert, Evo2 injection). Sets deferred sentinels. |
| `skip_resistance_prophet` | `false` | Skips Resistance Prophet before it runs, even if `include_resistance_prediction=True`. |

**Lite first-paint payload contract** (for `/ayesha` and `/ayesha-trials` first render):

```json
{
  "stage": "IVB",
  "treatment_line": "first-line",
  "germline_status": "positive",
  "include_trials": true,
  "include_soc": true,
  "include_ca125": true,
  "include_wiwfm": true,
  "include_io_selection": true,
  "include_food": false,
  "include_resistance": false,
  "include_resistance_prediction": false,
  "max_trials": 3,
  "skip_auxiliary_parallel_requests": true,
  "skip_resistance_prophet": true
}
```

**Deferred fields in lite-mode response:**

```json
{
  "sae_features": {"status": "lite_mode_deferred"},
  "resistance_alert": {"status": "lite_mode_deferred"},
  "food_validation": null,
  "supplement_recommendations": null,
  "resistance_playbook": null,
  "resistance_prediction": null
}
```

**Core fields still returned on first paint:**
`trials`, `soc_recommendation`, `ca125_intelligence`, `wiwfm`, `io_selection`,
`mechanism_map`, `next_test_recommender`, `hint_tiles`, `safety_alerts`

### 2. `safety_alerts` Schema Fix — `CompleteCareV2Response`

`safety_alerts` was computed in the orchestrator (CA-125 Signal 3, KELIM watch, Rustin
fallback) but was not declared in `CompleteCareV2Response`. Now declared as
`Optional[List[Dict[str, Any]]]`. No logic change — additive schema fix only.

### 3. `sl_status` Honesty Field — `POST /api/ayesha/therapy-fit/bundle`

Added `sl_status` to the bundle response. Based on the `include_synthetic_lethality`
query flag (not just null-checking the data field). States:

| Value | Meaning |
|---|---|
| `computed` | SL was requested and returned data without error |
| `deferred` | `include_synthetic_lethality=false` — first-paint lite call |
| `error` | SL was requested but `_run_sl_bundle` raised or returned error |
| `unavailable` | SL was requested but returned no data (DepMap unavailable etc.) |

**Bundle lite first-paint call:**
```
POST /api/ayesha/therapy-fit/bundle?level=l1&include_synthetic_lethality=false
```
Response will contain `"sl_status": "deferred"` — frontend reads this to show
"SL detail pending" CTA without auto-calling `/api/agents/synthetic_lethality`.

### 4. Timing Middleware — All Endpoints

New `TimingMiddleware` registered in both `main_minimal.py` and `api/main.py`.
Emits on every response:

| Header | Value |
|---|---|
| `X-Run-Id` | Echoes caller-supplied `x-run-id` header, or generates 8-char UUID fragment |
| `X-Process-Time-Ms` | Wall-clock time in milliseconds for the full request/response cycle |

---

## Non-Negotiables Checklist

- [x] RUO labels unchanged
- [x] Therapy Fit scoring semantics unchanged
- [x] Backend honesty fields unchanged (no frontend assumptions injected)
- [x] No new hardcoded clinical claims
- [x] Cache key correctness preserved (`persistent_cache` hashes `request.dict()` which includes new flags — lite and full requests cache independently)
- [x] `include_resistance_prediction=False` default unchanged
- [x] IO selection is NOT skipped by lite mode (it is already opt-in via `include_io_selection`)
- [x] SL and Resistance Prophet are correctly separated (SL = `/api/agents/synthetic_lethality`, Prophet = `resistance_service.get_resistance_prediction()`)

---

## Open Items (Frontend Repo — oncology-coPilot)

These are NOT closed by this receipt:

- [ ] Route-level lazy loading (`React.lazy` in `src/routes/*.jsx`)
- [ ] Manual vendor chunks in `vite.config.js`
- [ ] Ayesha 360 first-paint: use lite flags above, `max_trials: 3`
- [ ] Ayesha dashboard: move Therapy Fit bundle behind idle/interaction load
- [ ] CoPilot lazy shell: keep button mounted, lazy-load drawer internals

---

## Verdict

**Backend contract: CLOSED.** Frontend performance sign-off requires the oncology-coPilot
frontend PR to be merged and validated separately.
