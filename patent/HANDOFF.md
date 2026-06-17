# CrisPRO-001-PROV Patent Submission — Agent Handoff

**Package version:** v0.5  
**Handoff date:** 2026-06-16  
**Canonical source:** `fjkiani/crispro` commit `d33f640` (2026-05-21)  
**Repo location:** `fjkiani/crispro-backend-v2` → branch `feat/patent-submission-v0.5` → folder `patent/`  
**Prepared by:** Biomni / Phylo pre-filing automated analysis

---

## Section 1 — What Is Done

The following work is complete and verified. Do not redo it.

### Patent package (sourced verbatim from commit d33f640)
- 34 claims drafted across 4 independent claims (method, system, CRM, database product)
- 10 figures (FIG. 1–10) generated and included in `CrisPRO_001_PROV_COMPLETE.pdf`
- Full specification written: §1 Field, §2 Background, §3 Summary, §4 Detailed Description, §5 Claims, §6 Abstract
- ADS cover sheet data assembled

### Audit package (10 JSONs, 130,973 bytes, all parse cleanly)

| File | What it contains |
|---|---|
| `README_submission.json` | Index of all files, filing instructions, what each JSON is authoritative for |
| `CrisPRO_001_PROV_master.json` | Master record: inventors, entity status, filing metadata, claims summary |
| `claims_v0.5.json` | All 34 claims with full text, dependency map, moat classification (load-bearing / reinforcing / decorative) |
| `legal_flags.json` | 8 flags requiring attorney action before filing, each with severity and required action |
| `ads_cover_sheet.json` | ADS data: inventors, entity status, correspondence address |
| `submission_checklist.json` | Pre-filing checklist with pass/fail status for each item |
| `audit_trade_secret.json` | Trade secret registry: what is protected, how, and 2 blocking issues |
| `audit_figure_quality.json` | Figure-by-figure quality audit: resolution, clarity, USPTO compliance, 2 blocking issues |
| `audit_prior_disclosure.json` | Prior disclosure timeline, PCT risk assessment, US grace period calculation |
| `audit_protection_strength.json` | Design-around analysis (8 vectors), prior art exposure (5 threats), 7 priority fixes |

### What has been verified
- All 10 JSONs parse cleanly (Python `json.load`)
- All claim text sourced verbatim from commit `d33f640` — no reconstruction from memory
- Prior disclosure dates confirmed from live GitHub commit metadata (not from memory)
- PAT authentication confirmed working for `crispro-backend-v2`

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
**Action:** Edit the source `.md` file for §4.4, regenerate `CrisPRO_001_PROV_COMPLETE.pdf`, and confirm the redaction is present in the new PDF before filing.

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

These are ordered by priority. FIX-01 is the single most important structural change.

### FIX-01 — CRITICAL: Add broader independent claim (dual-vector without contradiction score)
**Problem (DA-01):** A competitor who builds the same dual-vector architecture but uses a single signed score instead of separate support/contradiction scores avoids **all 34 claims** in the current v0.5 filing. There is no claim that covers the dual-vector architecture alone.  
**Proposed new independent claim:**
> "A computer-implemented method comprising: (a) defining a multi-dimensional biological mechanism space having dimensions corresponding to distinct biologically defined mechanistic pathways or resistance processes; (b) generating, from patient data, a first vector representing a patient state in the biological mechanism space; (c) independently generating, from intervention data, a second vector representing a therapeutic intervention state in the same biological mechanism space, wherein the second vector is not derived from or conditioned on the first vector; (d) computing a geometric alignment score between the first vector and the second vector; and (e) ranking or classifying one or more therapeutic interventions based at least in part on the geometric alignment score."

**Structure:** This becomes the new broad independent claim. The current Claim 1 (with support score + contradiction score + net alignment) becomes a dependent claim on this new claim.

### FIX-02 — HIGH: Move interpretable-axes language into the independent claim
**Problem (DA-02):** A competitor using a learned embedding (neural network latent space) could argue their dimensions "correspond to" biological pathways without being named. Claim 22 (interpretable axes) is only a dependent claim.  
**Proposed addition to new independent claim (a):**
> "wherein each dimension is associated with a defined biological function rather than a latent embedding coordinate, such that functionally equivalent pathways are encompassed regardless of the specific naming convention used."

### FIX-03 — HIGH: Remove enrollment-modification limitation from independent claim
**Problem (DA-04):** The "wherein the ranked output is used to modify patient enrollment" language in current Claim 1(g) is the §101 practical application anchor but also creates a design-around route for research-only tools.  
**Action:** In the non-provisional, split Claim 1(g) into two parts:
- Independent claim element: "ranking or classifying therapeutic interventions based on the net alignment score"
- New dependent claim: "wherein the ranked output is used to modify patient enrollment, arm assignment, cohort composition, or screen-failure rate"

The §101 anchor is preserved in the specification's practical application section without being a claim element that creates a design-around route.

### FIX-04 — HIGH (IMMEDIATE, pre-provisional): Redact §4.4
See BLOCK-1 above. This fix must happen before the provisional is filed, not just before the non-provisional.

### FIX-05 — MEDIUM: Elevate Claim 34 to depend directly from Claim 1
**Problem:** Claim 34 (production formula) is three dependency levels deep: 34 → 6 → 1. If Claim 6 is invalidated, Claim 34 falls even if Claim 1 survives.  
**Action:** In the non-provisional, add a version of Claim 34 that depends directly from Claim 1:
> "The method of claim 1, wherein the net alignment score is computed as the dot product of the patient-state vector and the intervention-state vector divided by the L2 norm of the intervention-state vector, without normalizing by the L2 norm of the patient-state vector."

### FIX-06 — MEDIUM: Add independent claim covering contradiction score standalone
**Problem:** The contradiction score is the most novel element but is only protected as part of Claim 1's full 7-element set. No claim covers the contradiction score concept independently.  
**Proposed new independent claim:**
> "A computer-implemented method for mechanism-aware patient-to-intervention alignment comprising: generating a patient-state vector encoding biological pathway activity; generating an intervention-state vector encoding mechanism-of-action contributions; computing a support score reflecting pathway alignment between the vectors; computing a contradiction score reflecting resistance features, pathway opposition, or prior-exposure conflicts that are independent of the features used to compute the support score; and producing an output based on the support score and the contradiction score."

---

## Section 5 — File Index

| File | Authoritative for | Do NOT use for |
|---|---|---|
| `CrisPRO_001_PROV_master.json` | Inventor names, entity status, filing metadata | Claim text (use `claims_v0.5.json`) |
| `claims_v0.5.json` | Verbatim claim text, dependency map, moat classification | Prior art analysis (use `audit_protection_strength.json`) |
| `legal_flags.json` | Attorney action items, severity, required actions | Filing checklist (use `submission_checklist.json`) |
| `ads_cover_sheet.json` | ADS form data for USPTO EFS-Web | Claim text or specification |
| `submission_checklist.json` | Pre-filing go/no-go status | Attorney strategy |
| `audit_trade_secret.json` | What is trade secret, what is patent, what must not be disclosed | Filing decisions |
| `audit_figure_quality.json` | Figure compliance status, blocking issues | Claim analysis |
| `audit_prior_disclosure.json` | Disclosure timeline, PCT risk, grace period dates | Claim text |
| `audit_protection_strength.json` | Design-around analysis, prior art exposure, priority fixes | Filing metadata |
| `HANDOFF.md` | This document — agent-to-agent handoff | Anything else |

**The PDF and figures are NOT in this repo.** They are in the local results folder only. Do not push them to any repo that may become public — the full specification is a trade secret until filed.

---

## Section 6 — What the Next Agent Must NOT Do

1. **Do not push `CrisPRO_001_PROV_COMPLETE.pdf` or `filing_package/figures/` to any public or semi-public repo.** The full specification is a trade secret until the provisional is filed and a priority date is established.

2. **Do not disclose TAG_VECTORS path, line count, or the ceiling constant (0.8898) in any filing, email, or document.** These are trade secrets. The §4.4 redaction (BLOCK-1) must be applied before any version of the PDF is shared.

3. **Do not file PCT without attorney confirmation.** The 2026-05-05 public disclosure almost certainly bars PCT. An attorney must confirm whether any exception applies before attempting PCT filing.

4. **Do not treat FIX-01 as optional.** It is the single most important structural change for the non-provisional. Without it, a competitor who drops the contradiction score avoids all 34 claims.

5. **Do not use `audit_protection_strength.json` patent numbers (Guardant WO2025208027A1, Flatiron US12237082B2) as confirmed prior art without attorney verification.** These numbers were carried from the filing package — an attorney must pull the actual claims before prosecution.

6. **Do not file the provisional before resolving BLOCK-1, BLOCK-2, and BLOCK-3.** Filing with a trade secret disclosure in §4.4 is irreversible.

7. **Do not reconstruct claim text from memory.** Always use `claims_v0.5.json` as the authoritative source. The canonical source is `fjkiani/crispro` commit `d33f640`.

---

*End of handoff. Questions → Fahad Kiani.*
