# Therapy Fit v2 Stress Test Matrix (design only; no code changes)

**Goal:** Reveal whether Therapy Fit v2 is real, heuristic, or broken by driving the *existing* code paths into their edge cases and degraded modes.  
**Scope:** The three `/api/ayesha/therapy-fit/*` flows:
- Bundle/Analyze (v2): `api/routers/ayesha_therapy_fit.py::{ayesha_analysis_bundle, ayesha_therapy_fit_analyze}`
- Targeted Brief V1: `api/routers/ayesha_therapy_fit.py::generate_targeted_brief` → `api/services/therapy_fit/*`
- Repurposing Arsenal: `api/routers/therapy_fit_router.py::{get_repurposing_arsenal, get_drug_detail}`

---

## Matrix (≥25 scenarios)

For each scenario:
- **Setup**: environment/service availability toggles
- **Request**: HTTP path + payload
- **Expected code path**: router → services → scorer → fallbacks
- **Expected behavior**: response shape and degraded honesty
- **Reveals**: what bug/lie this could uncover

### 1) Contract integrity — `/targeted-brief` missing required field
- **Setup:** none
- **Request:** `POST /api/ayesha/therapy-fit/targeted-brief` body `{ "disease_context": {} }`
- **Expected code path:** Pydantic validation `api/schemas/ayesha_target.py::CandidateQuery`
- **Expected behavior:** 422 validation error (missing `patient_id`)
- **Reveals:** whether contract enforcement is real

### 2) Contract integrity — `/targeted-brief` missing disease_context
- **Request:** body `{ "patient_id": "AK" }`
- **Expected behavior:** 422 (missing `disease_context`)

### 3) Contract integrity — `/bundle` with invalid `level` query param
- **Request:** `POST /api/ayesha/therapy-fit/bundle?level=bad` body `{}`
- **Expected code path:** `api/routers/ayesha_therapy_fit.py::ayesha_analysis_bundle` (level parsing)
- **Expected behavior:** Either (a) validation error, or (b) fallback to `all`/default — **must be observed**.
- **Reveals:** silent coercion vs strict contract

### 4) Contract integrity — `/bundle` with body containing unexpected field types
- **Request:** body `{ "ca125_history": "not-a-list" }`
- **Expected behavior:** 422 validation error (BundleRequest)

### 5) Contract integrity — `/bundle` with ca125_history list but invalid row schema
- **Request:** `{ "ca125_history": [123, "x", {"value": "NaN"}] }`
- **Expected code path:** `api/routers/ayesha_therapy_fit.py::_compute_resistance_gate` → `normalize_ca125_series` (best-effort)
- **Expected behavior:** resistance gate either errors to status `"NOT_EVALUATED"` or returns warnings; must not crash bundle.
- **Reveals:** whether bad CA-125 input can crash the bundle

---

### 6) Scoring integrity — `/bundle` L1 with no coordinates and heuristics OFF
- **Setup:** Ensure request does **not** set `allow_heuristic_sequence`.
- **Request:** `/bundle?level=l1` body `{}`
- **Expected code path:** `build_profile_for_level("l1")` → `run_therapy_fit_analysis` → `EfficacyOrchestrator.predict` → `SequenceProcessor.score_sequences`
- **Expected behavior:** Likely empty `seq_scores` if profile lacks allele-complete SNVs; response should remain well-formed but low confidence/insufficient tier.
- **Reveals:** whether L1 can run “honestly” without heuristics

### 7) Scoring integrity — `/bundle` L1 with no coordinates and heuristics ON
- **Setup:** Force `efficacy_options_override` in `run_therapy_fit_analysis` via router params if supported; otherwise create a scenario/profile that triggers `options.allow_heuristic_sequence=True` (requires code-path confirmation).
- **Expected code path:** `SequenceProcessor.score_sequences` → heuristic branch (`engine_used="heuristic"`)
- **Expected behavior:** Non-empty seq_scores and non-empty drug rankings despite missing coords; provenance receipts should show heuristic.
- **Reveals:** whether UI/response distinguishes heuristic from true scoring

### 8) Scoring integrity — allele-incomplete SNV should be excluded with receipts
- **Request:** Target the efficacy endpoint directly:
  - `POST /api/efficacy/predict` with `mutations=[{"gene":"TP53","chrom":"17","pos":7577120,"ref":"G","alt":""}]`
- **Expected code path:** `SequenceProcessor.score_sequences` exclusions list
- **Expected behavior:** variant excluded with reason `missing_ref_or_alt` or `non_snv_requires_normalization`; no crash.
- **Reveals:** whether allele completeness gates are enforced

### 9) Scoring integrity — non-SNV indel should be excluded (requires normalization)
- **Request:** `/api/efficacy/predict` with `ref="A", alt="AT"` or ref length != alt length
- **Expected behavior:** excluded with `non_snv_requires_normalization`

### 10) Scoring integrity — evidence timeout forces tier “insufficient”
- **Setup:** Break evidence provider connectivity or set `DISABLE_LITERATURE=true`.
- **Request:** `/api/efficacy/predict` normal allele-complete missense.
- **Expected code path:** `DrugScorer.score_drug` evidence_fallback branch → tier `"insufficient"`
- **Expected behavior:** tier insufficient and citations empty; efficacy_score may be 0.0 if fusion not active.
- **Reveals:** whether “no evidence retrieved” is conflated with “insufficient evidence”

---

### 11) Heuristic leakage — `TargetedTherapyService` PARP boost hard override
- **Request:** `/targeted-brief` with a candidate class containing “parp” and a base score >20.
- **Expected code path:** `api/services/therapy_fit/service.py::TargetedTherapyService.generate_brief` override block
- **Expected behavior:** score forced to ≥92 regardless of upstream impact
- **Reveals:** drug-name/class overrides dominating outcome

### 12) Heuristic leakage — hormonal therapy cap outside LGSOC
- **Request:** `/targeted-brief` with `disease_context` set to non-LGSOC and candidate class “hormonal”.
- **Expected behavior:** cap at 40

### 13) Heuristic leakage — CandidateScorer impact fallback to 0.5
- **Setup:** Disable efficacy endpoint availability or configure candidate with unknown drug name.
- **Expected behavior:** impact_score provenance `source="WIWFM_Fallback"` and value 0.5

### 14) Heuristic leakage — access bonus dominates ranking
- **Setup:** Force impact fallback to 0.5 across candidates; provide one candidate with high trials_count.
- **Expected behavior:** ranking driven by access_bonus `min(0.2,0.05*n)`

### 15) Heuristic leakage — MBD4 PARP penalty triggers
- **Request:** `/targeted-brief` with patient biomarkers including `MBD4_Loss` and a PARP candidate
- **Expected behavior:** impact multiplied by 0.2 (`CandidateScorer.score_candidates`)

---

### 16) Degraded-mode honesty — missing clinical_trials.db (SQL fallback path)
- **Setup:** Remove/rename `data/clinical_trials.db` (in test environment) and force trials service failure.
- **Expected behavior:** trial_count becomes 0; access_bonus 0; system should not crash.
- **Reveals:** whether DB dependency is handled gracefully

### 17) Degraded-mode honesty — missing ovarian candidate JSON
- **Setup:** Remove/rename `api/services/therapy_fit/candidates/ovarian.json`.
- **Request:** `/targeted-brief`
- **Expected behavior:** Should return error or empty options; must be observed.
- **Reveals:** whether candidate universe is a hard dependency with clean failure behavior

### 18) Degraded-mode honesty — missing repurposing arsenal JSON
- **Setup:** Remove/rename `api/routers/candidates/ovarian.json`.
- **Request:** `GET /api/ayesha/therapy-fit/repurposing-arsenal`
- **Expected behavior:** Should error; must not return silently incorrect empty list without provenance.

### 19) Degraded-mode honesty — Evo2 disabled + heuristics disallowed
- **Setup:** `DISABLE_EVO2=true`, do not request heuristic sequence.
- **Request:** `/api/efficacy/predict` with allele-complete SNV
- **Expected behavior:** Fusion may run if eligible; else empty seq_scores → empty drugs.
- **Reveals:** whether pipeline fails closed

### 20) Degraded-mode honesty — Fusion present but partial eligibility (Fusion should not short-circuit)
- **Setup:** Set `FUSION_AM_URL` and provide a mix of missense + non-missense SNVs.
- **Expected behavior:** Fusion skipped (must score ALL SNVs) → Evo2 path used instead.
- **Reveals:** whether Fusion coverage gate is correctly enforced

---

### 21) Quarantine/discard logic — feasibility FAIL exposure mismatch
- **Request:** `GET /api/ayesha/therapy-fit/repurposing-arsenal/{slug}` for a candidate with PK fields set such that gap_ratio >= 50.
- **Expected behavior:** feasibility_result.verdict == FAIL_EXPOSURE_MISMATCH in response.
- **Reveals:** whether feasibility gate is actually applied in arsenal output

### 22) Quarantine/discard logic — feasibility INSUFFICIENT_DATA
- **Request:** candidate missing IC50/Cmax fields
- **Expected behavior:** feasibility_result.verdict == INSUFFICIENT_DATA (and how UI treats it)

### 23) Quarantine/discard logic — bundle resistance gate not evaluated, ensure no false “adjustment”
- **Request:** `/bundle` with no SAE/kill chain signals
- **Expected behavior:** `_apply_therapy_fit_adjustment` leaves `therapy_fit_adjustment` absent
- **Reveals:** whether system incorrectly claims resistance-aware scoring

---

### 24) Output truthfulness — ensure response exposes provenance/receipts for heuristic scoring
- **Setup:** enable heuristic sequence scoring (scenario 7).
- **Expected behavior:** response contains provenance fields showing `engine_used="heuristic"` (SequenceProcessor receipts) propagated through EfficacyOrchestrator response provenance.
- **Reveals:** whether heuristic mode is detectable by a client

### 25) Output truthfulness — distinguish “insufficient evidence” vs “evidence unavailable”
- **Setup:** run two runs:
  1) Evidence providers reachable but low strength
  2) Evidence providers unavailable / disabled
- **Expected behavior:** both may yield tier “insufficient”; inspect provenance to see whether evidence_fallback is recorded.
- **Reveals:** whether system can be audited for “no evidence retrieved”

### 26) Disease leakage — run bundle with melanoma-like cancer_type and confirm regimen switch
- **Setup:** provide profile/scenario where `tumor_context.cancer_type` contains “melanoma” (if scenario system supports; else call `_compute_io_harm_prevention` directly in a unit harness).
- **Expected behavior:** regimen_key becomes `nivo_monotherapy_melanoma`.
- **Reveals:** hidden disease string matching paths

### 27) Disease leakage — repurposing arsenal used for non-ovarian disease
- **Request:** None (endpoint itself is ovarian candidates)
- **Expected behavior:** verify it still serves ovarian candidate universe; ensure no disease param changes it.
- **Reveals:** non-generic asset path masquerading as generic tool

---

## Top 10 highest-risk scenarios (fastest “truth extraction”)
1. Heuristic SeqScore without coords (Scenario 7)
2. Profile key mismatch disables SPE enrichment (Scenario 2 in slop register; design a bundle run that demonstrates it)
3. IO p_resp mapping from IO pathway score (Scenario 3)
4. Evidence outage vs insufficient evidence indistinguishability (Scenario 25)
5. Targeted Brief PARP boost override (Scenario 11)
6. CandidateScorer impact fallback 0.5 (Scenario 13)
7. Trials SQL fallback to 0 (Scenario 16)
8. Missing candidate JSON failure behavior (Scenario 17)
9. Fusion partial eligibility gate (Scenario 20)
10. Feasibility FAIL exposure mismatch behavior surfacing (Scenario 21)

---

## Red team: 5 fastest ways v2 could look smarter than it is
1. Enable heuristic sequence scoring so outputs appear “model-scored” even when no GRCh38 coordinates exist.
2. Let `final_score` default to `efficacy_score` while UI implies resistance-aware ranking (resistance gate not evaluated).
3. Conflate “no evidence retrieved” with “insufficient evidence” and report the same tier without a clear status.
4. Use the `/targeted-brief` path (with hard overrides like PARP≥92) and present it as the primary “Therapy Fit” result.
5. Serve the repurposing arsenal (ovarian-only JSON) and present it as a disease-generic candidate universe.

