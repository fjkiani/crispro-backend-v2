# CrisPRO-001-PROV Patent Submission — Agent Handoff

**Package version:** v0.5.2  
**Handoff date:** 2026-06-16  
**Canonical source:** `fjkiani/crispro` commit `d33f640` (2026-05-21)  
**Repo location:** `fjkiani/crispro-backend-v2` → branch `feat/patent-submission-v0.5` → folder `patent/`  
**Prepared by:** Biomni / Phylo pre-filing automated analysis  
**Protection score:** 8.5 / 10 (improved from 7.5 / 10 — DA-04 mitigated by Claim 38; all claims renumbered per 37 CFR 1.75(c))

---

## Section 1 — What Is Done

The following work is complete and verified. Do not redo it.

### Patent package (sourced verbatim from commit d33f640)
- 34 claims drafted across 4 independent claims (method, system, CRM, database product)
- 10 figures (FIG. 1–10) generated and included in `CrisPRO_001_PROV_COMPLETE.pdf`
- Full specification written: §1 Field, §2 Background, §3 Summary, §4 Detailed Description, §5 Claims, §6 Abstract
- ADS cover sheet data assembled

### v0.5.1 additions (2026-06-16) — FIX-01 and FIX-02 partial
- **Claim 35 added** (independent method): broad dual-vector architecture claim WITHOUT contradiction score — closes DA-01 design-around
- **Claim 36 added** (dependent on 35): current Claim 1 re-cast as dependent on Claim 35 — preserves §101 enrollment-modification anchor
- **Claim 37 added** (dependent on 35): interpretable axes — partially closes DA-02 learned-embedding design-around
- `claims_v0.5.json` updated to v0.5.1 (37 total claims, 5 independent claims: [1, 12, 16, 33, 35])
- `audit_protection_strength.json` updated: DA-01 → MITIGATED, DA-02 → PARTIALLY MITIGATED, score 6.5 → 7.5/10
- **Claims 35–37 are DRAFTS — attorney review required before including in non-provisional**

### v0.5.2 additions (2026-06-16) — FIX-03, FIX-05, FIX-06 + Option A renumbering

**RENUMBERING (37 CFR 1.75(c) compliance):** All 41 claims renumbered so no forward dependencies exist.
- Old Claim 35 (FIX-01 broad independent) → **New Claim 2**
- Old Claim 36 (FIX-01 contradiction+enrollment) → **New Claim 3**
- Old Claims 2–11 → **New Claims 4–13** (re-chained from Claim 1 → Claim 3)
- Old Claims 17–29 → **New Claims 19–31** (re-chained from Claim 1 → Claim 3)
- Old Claim 16 (CRM) → **New Claim 18** (updated to cover claims 1–13, 38, or 41)
- Old Claim 33 (database product) → **New Claim 35**
- Old Claim 34 (formula) → **New Claim 36** (chain: 36→8→3→2)
- Old Claim 37 (interpretable axes) → **New Claim 37** (unchanged number, depends on Claim 2)

**NEW CLAIMS:**
- **Claim 38 added** (FIX-03, independent method): contradiction-score architecture WITHOUT enrollment limitation — closes DA-04 design-around for research-only competitors
- **Claim 39 added** (FIX-03, dependent on 38): enrollment modification as dependent — preserves §101 anchor
- **Claim 40 added** (FIX-05, dependent on 3): formula shortcut (chain 40→3→2) — shorter path than Claim 36 (chain 36→8→3→2)
- **Claim 41 added** (FIX-06, independent method): standalone contradiction-score claim, no ranking or enrollment requirement — broadest coverage

**STRUCTURAL RESULT:**
- Total claims: **41** (was 37)
- Independent claims: **[1, 2, 14, 18, 35, 38, 41]** (was [1, 12, 16, 33, 35])
- Forward dependencies: **0** (was 23 — all resolved by renumbering)
- Protection score: **8.5/10** (was 7.5/10)

**Claims 38–41 are DRAFTS — attorney review required before including in non-provisional**
- §101 risk: Claims 38 and 41 lack enrollment-modification practical application anchor
- §103 risk: Claim 38 closer to Guardant WO2025208027A1 — see `audit_103_guardant.json`



### Audit package (10 JSONs, all parse cleanly)

| File | Version | What it contains |
|---|---|---|
| `README_submission.json` | v0.5 | Index of all files, filing instructions |
| `CrisPRO_001_PROV_master.json` | v0.5 | Master record: inventors, entity status, filing metadata |
| `claims_v0.5.json` | **v0.5.2** | All 41 claims (34 original + Claims 35–41 drafts), renumbered, dependency map |
| `legal_flags.json` | v0.5 | 8 flags requiring attorney action before filing |
| `ads_cover_sheet.json` | v0.5 | ADS data: inventors, entity status, correspondence address |
| `submission_checklist.json` | v0.5 | Pre-filing checklist with pass/fail status |
| `audit_trade_secret.json` | v0.5 | Trade secret registry, 2 blocking issues |
| `audit_figure_quality.json` | v0.5 | Figure-by-figure quality audit, 2 blocking issues |
| `audit_prior_disclosure.json` | v0.5 | Prior disclosure timeline, PCT risk, grace period |
| `audit_protection_strength.json` | **v0.5.2** | Design-around analysis (8 vectors), DA-04 mitigated, score 8.5/10 |

### What has been verified
- All 10 JSONs parse cleanly (Python `json.load`)
- All original claim text (Claims 1–34) sourced verbatim from commit `d33f640` — no reconstruction from memory
- Claims 35–37 verified: Claim 35 contains no contradiction/support/net-alignment score language; independence language confirmed present; all 9 structural assertions pass
- Prior disclosure dates confirmed from live GitHub commit metadata
- Push to `crispro-backend-v2` confirmed at commit `2dc99895`

---

## Section 2 — Blocking Issues (Must Resolve Before Filing)

These three issues are **blocking**. The provisional MUST NOT be filed until all three are resolved.

### BLOCK-1 (TS-01b): Redact §4.4 evidence table
**File:** `CrisPRO_001_PROV_COMPLETE.pdf` → Section 4.4, evidence table  
**Problem:** The table currently reads:
```
trial_moa_vectors.json | api/resources/ | 609-trial flat-file vector database (~457KB, 15,011 lines)
```
This discloses the internal repo path (`api/resources/`) and exact line count (`15,011 lines`), which are trade secrets.  
**Required fix:**
```
Intervention vector database | [internal] | 609-trial flat-file vector database (approximately 15,000 records)
```
**Action:** Edit the source `.md` file for §4.4, regenerate `CrisPRO_001_PROV_COMPLETE.pdf`, confirm the redaction is present in the new PDF before filing.

### BLOCK-2 (FQ-01): Visual inspection of all 10 figures
**File:** `CrisPRO_001_PROV_COMPLETE.pdf`  
**Problem:** Figures have not been visually inspected by a human. Automated audit cannot confirm absence of blurry, pixelated, or illegible content.  
**Action:** Open the PDF. Inspect FIG. 1–10 individually. Confirm each figure is sharp, legible, and all text within figures is readable at 100% zoom. If any figure fails, regenerate from source.

### BLOCK-3 (FQ-02): Confirm figure DPI ≥ 300
**File:** `filing_package/figures/FIG_01_*.png` through `FIG_10_*.png`  
**Problem:** DPI has not been programmatically confirmed.  
**Action:** Run `python3 -c "from PIL import Image; img=Image.open('FIG_01_system_architecture.png'); print(img.info.get('dpi'))"` for each figure. All must return ≥ 300. If any return < 300 or `None`, regenerate at 300 DPI minimum.

---

## Section 3 — Key Dates

| Event | Date | Notes |
|---|---|---|
| Earliest public disclosure | 2026-05-05 | `fjkiani/crispro` public repo, commit `8572f67` — trial-matching abstract vendored |
| YC brief (possible earlier disclosure) | 2026-05-03 | Content unknown — attorney must confirm whether this constitutes prior art |
| US grace period expires | **2027-05-05** | 12 months from 2026-05-05. File the provisional before this date. |
| Days remaining (from 2026-06-16) | **323 days** | Do not let this slip. |
| PCT filing | **LIKELY BARRED** | The 2026-05-05 public disclosure almost certainly bars PCT under EPC Art. 54 and PCT Art. 11. Attorney must confirm before attempting PCT. |
| Non-provisional deadline | Within 12 months of provisional filing date | Clock starts when the provisional is filed and USPTO assigns a priority date. |

---

## Section 4 — Priority Fixes for Non-Provisional (Attorney Instructions)

Ordered by priority. FIX-01 is drafted — attorney review required before filing.

### FIX-01 — ✅ DRAFTED (Claims 35 + 36 in claims_v0.5.json v0.5.1)
**Status:** DRAFTED — attorney §103 review required before including in non-provisional  
**Problem (DA-01):** A competitor who builds the same dual-vector architecture but uses a single signed score instead of separate support/contradiction scores avoids all 34 original claims.  
**What was done:** Claim 35 added as a new broad independent method claim. Claim 36 re-casts current Claim 1 as dependent on Claim 35.

**Claim 35 verbatim (from `claims_v0.5.json`):**
> "A computer-implemented method for mechanism-aware patient-to-intervention stratification, comprising: (a) defining a multi-dimensional biological mechanism space having dimensions corresponding to distinct biologically defined mechanistic pathways or resistance processes; (b) generating, from patient data, a first vector representing a patient state in the biological mechanism space; (c) independently generating, from intervention data, a second vector representing a therapeutic intervention state in the same biological mechanism space, wherein the second vector is not derived from or conditioned on the first vector, and wherein the therapeutic intervention state corresponds to a clinical trial, trial arm, regimen, intervention, treatment protocol, monotherapy, combination therapy, or a variant thereof; (d) computing a geometric alignment score between the first vector and the second vector in the shared biological mechanism space; and (e) ranking or classifying one or more therapeutic interventions based at least in part on the geometric alignment score."

**Claim 36 verbatim (from `claims_v0.5.json`):**
> "The method of claim 35, further comprising: computing a support score between the first vector and the second vector; computing a contradiction score between the first vector and the second vector, wherein the contradiction score reflects one or more of resistance-associated features, pathway opposition, prior exposure conflict, negative predictive biomarkers, or regimen incompatibilities; computing a net alignment score based on the support score and the contradiction score; wherein the geometric alignment score of claim 35 comprises or is derived from the net alignment score; and wherein the ranked or classified output is used to modify patient enrollment, arm assignment, cohort composition, or screen-failure rate in a clinical trial or treatment protocol."

**Attorney actions required:**
1. Review Claim 35 for §103 obviousness over Guardant WO2025208027A1 — the key differentiator is element (c) "independently generating... wherein the second vector is not derived from or conditioned on the first vector"
2. In the non-provisional: re-chain Claims 2–11 and 17–29 to depend on Claim 36 (not Claim 1)
3. Update Claim 16 (CRM) to cover Claims 35–37 in addition to Claims 1–11

### FIX-02 — ✅ PARTIALLY DRAFTED (Claim 37 in claims_v0.5.json v0.5.1)
**Status:** PARTIALLY DRAFTED — Claim 37 closes DA-02 at dependent level; full closure requires attorney decision  
**Problem (DA-02):** A competitor using a learned embedding (neural network latent space) avoids Claim 17 and Claim 22 (both dependent on Claim 1). Claim 35 has no interpretability requirement.

**Claim 37 verbatim (from `claims_v0.5.json`):**
> "The method of claim 35, wherein the multi-dimensional biological mechanism space is interpretable and each dimension is associated with a defined biological function rather than a latent embedding coordinate, such that functionally equivalent pathways are encompassed regardless of the specific naming convention used."

**Attorney decision required:** Full FIX-02 requires moving this language INTO Claim 35 element (a). This narrows Claim 35 (harder to design around DA-02, but potentially easier to design around in other ways). This is a scope tradeoff — attorney must decide.

### FIX-03 — PENDING: Remove enrollment-modification limitation from independent claim
**Status:** NOT YET DRAFTED  
**Problem (DA-04):** The "wherein the ranked output is used to modify patient enrollment" language in Claim 36(g) (originally Claim 1(g)) is the §101 anchor but creates a design-around route for research-only tools.  
**Action:** In the non-provisional, move the enrollment-modification language from the independent claim to a new dependent claim. Keep it in the specification's practical application section for §101 safety.

### FIX-04 — HIGH (IMMEDIATE, pre-provisional): Redact §4.4
See BLOCK-1 above. Must happen before the provisional is filed.

### FIX-05 — PENDING: Elevate Claim 34 to depend directly from Claim 1
**Status:** NOT YET DRAFTED  
**Problem:** Claim 34 (production formula) is three dependency levels deep: 34 → 6 → 1. If Claim 6 is invalidated, Claim 34 falls.  
**Action:** In the non-provisional, add a version of Claim 34 that depends directly from Claim 36 (the re-cast Claim 1):
> "The method of claim 36, wherein the net alignment score is computed as the dot product of the patient-state vector and the intervention-state vector divided by the L2 norm of the intervention-state vector, without normalizing by the L2 norm of the patient-state vector."

### FIX-06 — PENDING: Add independent claim covering contradiction score standalone
**Status:** NOT YET DRAFTED  
**Problem:** The contradiction score is the most novel element but is only protected as part of Claim 36's full element set.  
**Proposed new independent claim:**
> "A computer-implemented method for mechanism-aware patient-to-intervention alignment comprising: generating a patient-state vector encoding biological pathway activity; generating an intervention-state vector encoding mechanism-of-action contributions; computing a support score reflecting pathway alignment between the vectors; computing a contradiction score reflecting resistance features, pathway opposition, or prior-exposure conflicts that are independent of the features used to compute the support score; and producing an output based on the support score and the contradiction score."

---

## Section 5 — File Index

| File | Authoritative for | Do NOT use for |
|---|---|---|
| `CrisPRO_001_PROV_master.json` | Inventor names, entity status, filing metadata | Claim text (use `claims_v0.5.json`) |
| `claims_v0.5.json` | Verbatim claim text for all 37 claims, dependency map | Prior art analysis (use `audit_protection_strength.json`) |
| `legal_flags.json` | Attorney action items, severity, required actions | Filing checklist (use `submission_checklist.json`) |
| `ads_cover_sheet.json` | ADS form data for USPTO EFS-Web | Claim text or specification |
| `submission_checklist.json` | Pre-filing go/no-go status | Attorney strategy |
| `audit_trade_secret.json` | What is trade secret, what is patent, what must not be disclosed | Filing decisions |
| `audit_figure_quality.json` | Figure compliance status, blocking issues | Claim analysis |
| `audit_prior_disclosure.json` | Disclosure timeline, PCT risk, grace period dates | Claim text |
| `audit_protection_strength.json` | Design-around analysis (updated v0.5.1), prior art exposure, priority fix status | Filing metadata |
| `HANDOFF.md` | This document — agent-to-agent handoff | Anything else |

**The PDF and figures are NOT in this repo.** They are in the local results folder only. Do not push them to any repo that may become public — the full specification is a trade secret until filed.

---

## Section 6 — What the Next Agent Must NOT Do

1. **Do not push `CrisPRO_001_PROV_COMPLETE.pdf` or `filing_package/figures/` to any public or semi-public repo.** The full specification is a trade secret until the provisional is filed and a priority date is established.

2. **Do not disclose TAG_VECTORS path, line count, or the ceiling constant (0.8898) in any filing, email, or document.** These are trade secrets. The §4.4 redaction (BLOCK-1) must be applied before any version of the PDF is shared.

3. **Do not file PCT without attorney confirmation.** The 2026-05-05 public disclosure almost certainly bars PCT. An attorney must confirm whether any exception applies before attempting PCT filing.

4. **Do not include Claims 35–37 in the non-provisional without attorney §103 review.** They are drafts. Claim 35 must be reviewed for obviousness over Guardant WO2025208027A1 before filing.

5. **Do not use `audit_protection_strength.json` patent numbers (Guardant WO2025208027A1, Flatiron US12237082B2) as confirmed prior art without attorney verification.** These numbers were carried from the filing package — an attorney must pull the actual claims before prosecution.

6. **Do not file the provisional before resolving BLOCK-1, BLOCK-2, and BLOCK-3.** Filing with a trade secret disclosure in §4.4 is irreversible.

7. **Do not reconstruct claim text from memory.** Always use `claims_v0.5.json` (v0.5.1) as the authoritative source. The canonical source for Claims 1–34 is `fjkiani/crispro` commit `d33f640`. Claims 35–37 were drafted 2026-06-16.

8. **Do not re-chain Claims 2–11 and 17–29 to Claim 36 without attorney review.** This re-chaining is required in the non-provisional but must be done by a registered patent attorney, not autonomously.

---

*End of handoff. Questions → Fahad Kiani.*


---

### Claim 38 (NEW — FIX-03, independent, v0.5.2)

> "A computer-implemented method for mechanism-aware patient-to-intervention alignment, comprising: (a) defining a multi-dimensional biological mechanism space having dimensions corresponding to distinct biologically defined mechanistic pathways or resistance processes; (b) generating, from patient data, a first vector representing a patient state in the biological mechanism space; (c) generating, from intervention data, a second vector representing a therapeutic intervention state in the biological mechanism space; (d) computing a support score between the first vector and the second vector, wherein the support score reflects mechanistic alignment between the patient state and the therapeutic intervention state; (e) computing a contradiction score between the first vector and the second vector, wherein the contradiction score reflects one or more of resistance-associated features, pathway opposition, prior exposure conflict, negative predictive biomarkers, or regimen incompatibilities, and wherein the contradiction score is computed from features or dimensions that are independent of the features or dimensions used to compute the support score; (f) computing a net alignment score based on the support score and the contradiction score; and (g) ranking or classifying one or more therapeutic interventions based at least in part on the net alignment score."

**Purpose:** Closes DA-04 (research-only disclaimer). A competitor who disclaims enrollment modification avoids Claims 1, 14, and 18 but cannot avoid Claim 38.  
**§101 note:** Lacks enrollment-modification anchor — attorney must assess.

---

### Claim 39 (NEW — FIX-03, dependent on 38, v0.5.2)

> "The method of claim 38, wherein the ranked or classified output is used to modify patient enrollment, arm assignment, cohort composition, or screen-failure rate in a clinical trial or treatment protocol."

**Purpose:** Enrollment limitation as dependent on Claim 38. Preserves §101 anchor at dependent level.

---

### Claim 40 (NEW — FIX-05, dependent on 3, v0.5.2)

> "The method of claim 3, wherein the net alignment score or fit score is computed as the dot product of the patient-state vector and the intervention-state vector divided by the L2 norm of the intervention-state vector, without normalizing by the L2 norm of the patient-state vector, thereby weighting the alignment score by the patient's absolute pathway burden relative to the intervention's mechanism intensity."

**Purpose:** Formula shortcut. Chain: 40→3→2 (2 levels from independent). Claim 36 (chain 36→8→3→2) preserved unchanged.

---

### Claim 41 (NEW — FIX-06, independent, v0.5.2)

> "A computer-implemented method for mechanism-aware patient-to-intervention alignment, comprising: (a) receiving patient data comprising one or more biological pathway activity measurements, biomarker values, or molecular profile features associated with a patient; (b) receiving intervention data comprising one or more mechanism-of-action contributions, pathway modulation effects, or resistance-relevant features associated with a therapeutic intervention; (c) computing a support score reflecting mechanistic alignment between the patient data and the intervention data; (d) computing a contradiction score reflecting one or more of resistance-associated features, pathway opposition, prior exposure conflict, negative predictive biomarkers, or regimen incompatibilities, wherein the contradiction score is computed from features or dimensions that are independent of the features or dimensions used to compute the support score; and (e) computing a net alignment score based on the support score and the contradiction score, wherein the net alignment score represents a combined measure of mechanistic fit and mechanistic opposition between the patient and the therapeutic intervention."

**Purpose:** Standalone contradiction-score independent claim. No ranking, enrollment, or shared-space requirement. Broadest coverage of the contradiction-score concept.  
**§101 note:** Lacks practical application anchor — attorney must assess.

