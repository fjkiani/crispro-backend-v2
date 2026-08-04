# PC-02 / PATH-A re-run receipt (CLEAN vectors)

- Timestamp: 2026-08-04T05:42:46.936285+00:00
- Script: `/Users/fahadkiani/Desktop/development/Brenus-repo/engagements/brenus/outputs/sanofi_dossier/04_8d_audit/retroactive_prediction_run.py`
- Command:
```bash
python3 retroactive_prediction_run.py \
  --trial-vectors /Users/fahadkiani/Desktop/development/crispro-backend-v2/api/resources/trial_moa_vectors.CLEAN.json
```
- CLEAN sha256: `c7d904652c3c5abae80ad501e9c0a4297f265f9d10bebc99c1103891dc9d4c49`
- KEEP N: 13

## Verdict: **HOLD**

Reasons (evidence, not marketing):
1. `NCT03579316`, `NCT03462342`, `NCT02264678` **MISSING** from CLEAN → script fell back to approximate trial vectors (not registry-backed).
2. `NCT02595892` loaded from CLEAN but **direction mismatch** vs documented delta (`Δ=-0.3500` vs documented `0.138`, Direction match: False).
3. `NCT05450692` remains **QUARANTINED (CT-03)** dual documented deltas unresolved.
4. Do **not** claim LIFT / PATH-A success from this run.

## Stdout excerpt

```
======================================================================
8D MoA Vector — Retroactive Validation Run
Timestamp: 2026-08-04T05:42:25.420621Z
Formula: PATH A = (p·t)/‖t‖₂, clipped to [0,1]
Vector source: actual trial_moa_vectors.json
======================================================================

p_ref = {'ddr': 0.88, 'mapk': 0.12, 'pi3k': 0.05, 'vegf': 0.02, 'her2': 0.0, 'io': 0.0, 'efflux': 0.0}
PATH A ceiling for p_ref = ‖p_ref‖₂ = 0.889775

--- Berzosertib (M6620) (NCT02595892) ---
  Publication: FULLY_PUBLISHED
  Trial vector loaded from registry.
  Patient A (RS-Low (low replication stress)): fit = 0.2000
  Patient B (RS-High (high replication stress)): fit = 0.5500
  Δ = -0.3500 (RS-High ranks higher (fit_b > fit_a))
  Documented delta: 0.138 | Direction match: False

--- Adavosertib (AZD1775) (NCT03579316) ---
  Publication: FULLY_PUBLISHED
  WARNING: NCT03579316 not found in trial_moa_vectors.json
  Falling back to approximate trial vector.
  Patient A (PTEN-intact): fit = 0.6247
  Patient B (PTEN-loss (pi3k=0.8)): fit = 0.5151
  Δ = 0.1096 (PTEN-intact ranks higher (fit_a > fit_b))
  Documented delta: 0.307 | Direction match: True

--- CAPRI (Ceralasertib+Olaparib Phase II) (NCT03462342) ---
  Publication: FULLY_PUBLISHED
  WARNING: NCT03462342 not found in trial_moa_vectors.json
  Falling back to approximate trial vector.
  Patient A (Pre-PARPi (efflux-naïve)): fit = 0.7090
  Patient B (Post-PARPi (efflux=0.4)): fit = 0.7090
  Δ = 0.0000 (Pre-PARPi ranks higher (fit_a > fit_b))
  Documented delta: 0.108 | Direction match: False

--- LATIFY (Ceralasertib+Durvalumab) (NCT05450692) ---
  Publication: PRELIMINARY — ASCO 2025 abstract (PC-03)
  *** CONFLICT: CT-03: +0.366 (patent mdc) vs +0.2641 (receipt audit). Authoritative value pending vector version commit. ***
  Trial vector loaded from registry.
  Patient A (STK11-loss (IO=0.75)): fit = 0.8722
  Patient B (STK11-intact): fit = 0.4438
  Δ = 0.4284 (STK11-loss ranks higher (fit_a > fit_b))
  Documented delta (patent): 0.366 [QUARANTINED — CT-03]
  Documented delta (receipt): 0.2641 [QUARANTINED — CT-03]

--- Ceralasertib+Olaparib Phase I/Ib (NCT02264678) ---
  Publication: FULLY_PUBLISHED (Phase I/Ib)
  *** CONFLICT: CT-04: No delta stated. Patient B vector not defined. Bundled ambiguously with NCT03462342. ***
  Patient B: NOT STATED — delta cannot be computed (CT-04)

======================================================================
SUMMARY
======================================================================
  NCT02595892: Δ=-0.3500 (documented: 0.138)
  NCT03579316: Δ=0.1096 (documented: 0.307)
  NCT03462342: Δ=0.0000 (documented: 0.108)
  NCT05450692: QUARANTINED — CT-03: +0.366 (patent mdc) vs +0.2641 (receipt audit). Authoritative value pending vector version commit.
  NCT02264678: MISSING PATIENT B — delta not computable (CT-04)

CAVEATS:
  1. Trial vectors are APPROXIMATE unless trial_moa_vectors.json is provided.
  2. LATIFY delta is QUARANTINED (CT-03) — two values, unresolved.
  3. NCT02264678 delta is MISSING (CT-04) — patient B vector not defined.
  4. All scores computed under PATH A. PATH B (cosine) produces different values.
  5. Legal priority date is PENDING USPTO receipt (CT-05).

```
