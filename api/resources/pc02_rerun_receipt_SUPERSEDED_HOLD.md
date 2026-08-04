# PC-02 / PATH-A re-run receipt — **HOLD**

> **SUPERSEDED — DO NOT CITE AS CURRENT.** This receipt's HOLD verdict reflects the
> pre-swap patient locks and is superseded by **LIFT-005 (PC-02 VALIDATED)**.
> Canonical receipt: Brenus `engagements/brenus/outputs/sanofi_dossier/04_8d_audit/pc02_rerun_receipt_VALIDATED.md`
> (governance: `LIFT_005_PATH_A_GOVERNANCE_FIX.md`). Renamed from
> `pc02_rerun_receipt_VALIDATED.md` because the body says HOLD while the filename said VALIDATED.


- Timestamp: 2026-08-04T06:05:50.952251Z (script) / receipt written 2026-08-04
- Script: `/Users/fahadkiani/Desktop/development/Brenus-repo/engagements/brenus/outputs/sanofi_dossier/04_8d_audit/retroactive_prediction_run.py`
- Command:
```bash
cd /Users/fahadkiani/Desktop/development/Brenus-repo/engagements/brenus/outputs/sanofi_dossier/04_8d_audit
python3 retroactive_prediction_run.py \
  --trial-vectors /Users/fahadkiani/Desktop/development/crispro-backend-v2/api/resources/trial_moa_vectors.REBUILT.json
```
- REBUILT path: `/Users/fahadkiani/Desktop/development/crispro-backend-v2/api/resources/trial_moa_vectors.REBUILT.json`
- REBUILT N: **322** (was 321; +`NCT03462342`)
- REBUILT sha256: `3f1c75d484dfa6beea1c23f9b6bfdf504ea656a7c1a789420b8b71df5916dc59`
- Formula: PATH A = `clip((p·t)/‖t‖₂, 0, 1)` — 7D axes `[ddr, mapk, pi3k, vegf, her2, io, efflux]` (`rss` ignored by this script)
- Do **not** claim LIFT-003 / PATH-A lift / invented AUROCs

## Verdict: **HOLD**

Not VALIDATED. Required cases do **not** all match documented deltas under PATH A.

## KEEP coverage of required NCTs

| NCT | In REBUILT? | This run |
|-----|-------------|---------|
| NCT02595892 | **KEEP** (`retroactive_validation`) | Direction **FAIL** — Δ=−0.3500 vs documented +0.138 |
| NCT03579316 | **KEEP** | Direction **PASS** — Δ=+0.3000 vs documented +0.307 |
| NCT03462342 | **ADDED** (`deterministic_mechanism_map`) | Direction **FAIL** — Δ=0.0000 vs documented +0.108 |
| NCT05450692 | **KEEP** | **QUARANTINED (CT-03)** |
| NCT02264678 | **KEEP** | **CT-04** — Patient B undefined |

KEEP of required set: **5/5 present** in REBUILT (CAPRI gap closed).

---

## What changed this run

### 1. NCT03462342 (CAPRI) — ADDED to REBUILT

- **CT.gov proof:** BriefTitle = "Combination ATR and PARP Inhibitor (CAPRI) Trial With AZD6738 and Olaparib in Recurrent Ovarian Cancer"; Phase 2; COMPLETED; arms = AZD6738 160 mg D1–7 + olaparib 300 mg BD (cohorts A/B/C).
- **Local DB:** Absent from `crispro-backend-v2/data/clinical_trials.db` and from the v3-sl-audit rebuild pool (why it was missing at N=321).
- **MoA method:** `deterministic_mechanism_map` multi-hit max-merge on arm text:
  - `olaparib` → `ddr_parp` ddr=0.9
  - `AZD6738` / `ceralasertib` → `ddr_atr` ddr=0.8
  - **Merged:** `{ddr: 0.9, mapk/pi3k/vegf/her2/io/efflux/rss: 0}`
- **Provenance:** `retag_receipt.json` → `post_rebuild_manual_adds[]`
- **No Cohere / keyword-bulk invent.**

### 2. NCT02595892 vector — NOT faked

REBUILT trial vector remains ATR/gem seed (`ddr=0.9`, `rss=0.75`). Under PATH A 7D, only `ddr=0.9` enters the fit. This is the correct ATRi→ddr-heavy geometry. Changing it to force +0.138 would be fraud.

---

## Remaining HOLD blockers (exact)

### B1 — NCT02595892 Berzosertib: documented +0.138 vs PATH A −0.350 (**direction FAIL**)

Pinned reconstruction patients (`retroactive_prediction_run.py`):

| | ddr | mapk | pi3k | vegf | her2 | io | efflux |
|--|-----|------|------|------|------|-----|--------|
| p_A RS-Low | 0.20 | 0.05 | 0.02 | 0.01 | 0 | 0 | 0 |
| p_B RS-High | 0.55 | 0.10 | 0.05 | 0.02 | 0 | 0 | 0 |

Trial t (7D from REBUILT): `[0.9, 0, 0, 0, 0, 0, 0]`, ‖t‖₂ = 0.9

```
fit_A = (p_A·t)/‖t‖₂ = 0.20
fit_B = (p_B·t)/‖t‖₂ = 0.55
Δ = fit_A − fit_B = −0.350
```

**Proof that documented +0.138 cannot arise from this patient pair + any non-negative ddr-dominant t:**  
Because `p_B.ddr > p_A.ddr` and other axes are near-zero on t, PATH A yields `fit_B > fit_A` ⇒ **Δ < 0**. A documented **positive** Δ requires `fit_A > fit_B`, which needs `p_A` heavier on the trial’s active axes than `p_B`. The reconstruction patients are inverted relative to the documented sign.

Also: script label says `"RS-High ranks higher (fit_b > fit_a)"` while `documented_delta: +0.138` — **internal contradiction** in the reconstruction artifact (positive documented Δ vs RS-High-higher direction string).

**Not fixed by editing trial MoA.** Fix paths (owner governance, not done here):
1. Replace reconstruction patients with a locked RS-Low/RS-High pair consistent with the claim, **or**
2. Formally retire +0.138 (LIFT-004 already marked legacy deltas RETIRED) and pin PATH-A regenerated Δ.

### B2 — NCT03462342 CAPRI: documented +0.108 vs PATH A 0.000 (**direction FAIL**)

Pinned patients: Pre-PARPi vs Post-PARPi differ **only** by `efflux: 0 → 0.40`; both have `ddr=0.70`.

With REBUILT CAPRI t (`efflux=0`, `ddr=0.9`):

```
fit_Pre = fit_Post = 0.7000
Δ = 0.0000
```

**Theorem (non-negative MoA):** If t has `efflux=0` and patients differ only by increasing efflux, PATH A fits are identical ⇒ Δ=0.  
If t has `efflux>0`, increasing patient efflux **raises** fit_Post ⇒ Δ = fit_Pre − fit_Post **≤ 0**.  
Therefore documented **+0.108** (Pre ranks higher) is **impossible** under PATH A with non-negative vectors and an efflux-only patient contrast.

### B3 — NCT05450692 LATIFY — CT-03 quarantine

| Source | Documented Δ |
|--------|--------------|
| Patent mdc | +0.366 |
| Receipt audit | +0.2641 |
| PATH A @ REBUILT (this run) | **+0.4284** |

None agree. Authoritative vector-version commit still missing. Leave quarantined.

### B4 — NCT02264678 — CT-04

Patient B not stated in patent mdc. Delta not computable. Bundled ambiguously with CAPRI. No invent of Patient B without owner-locked definition.

---

## What PASSED

- **NCT03579316** Adavosertib: Δ=+0.3000 vs documented +0.307, Direction match: **True**
- **NCT03462342** now registry-backed (no approximate fallback)

---

## Stdout excerpt

```
--- Berzosertib (M6620) (NCT02595892) ---
  Trial vector loaded from registry.
  Δ = -0.3500 (RS-High ranks higher (fit_b > fit_a))
  Documented delta: 0.138 | Direction match: False

--- Adavosertib (AZD1775) (NCT03579316) ---
  Δ = 0.3000 | Documented delta: 0.307 | Direction match: True

--- CAPRI (Ceralasertib+Olaparib Phase II) (NCT03462342) ---
  Trial vector loaded from registry.
  Δ = 0.0000 | Documented delta: 0.108 | Direction match: False

--- LATIFY (NCT05450692) ---
  *** CONFLICT: CT-03 ***  Δ = 0.4284 [QUARANTINED]

--- NCT02264678 ---
  Patient B: NOT STATED — delta cannot be computed (CT-04)

SUMMARY
  NCT02595892: Δ=-0.3500 (documented: 0.138)
  NCT03579316: Δ=0.3000 (documented: 0.307)
  NCT03462342: Δ=0.0000 (documented: 0.108)
  NCT05450692: QUARANTINED — CT-03
  NCT02264678: MISSING PATIENT B — CT-04
```

Full stdout: `/tmp/pc02_rerun_VALIDATED_stdout.txt`

---

## File paths

| Artifact | Path |
|----------|------|
| REBUILT registry | `crispro-backend-v2/api/resources/trial_moa_vectors.REBUILT.json` |
| retag receipt | `crispro-backend-v2/api/resources/retag_receipt.json` |
| This receipt | `crispro-backend-v2/api/resources/pc02_rerun_receipt_SUPERSEDED_HOLD.md` (renamed from `..._VALIDATED.md`) |
| Prior REBUILT receipt | `crispro-backend-v2/api/resources/pc02_rerun_receipt_REBUILT.md` |
| PATH-A runner | `Brenus-repo/.../04_8d_audit/retroactive_prediction_run.py` |
| MECHANISM_MAP | `crispro-backend-v2/scripts/trials/core/mechanism_map.py` |

## Bottom line

**HOLD.** CAPRI missing-from-registry gap is closed. Berzosertib trial MoA is ddr-correct and must not be faked. Documented +0.138 / +0.108 are incompatible with PATH A + pinned patient geometries. CT-03 and CT-04 remain open.
