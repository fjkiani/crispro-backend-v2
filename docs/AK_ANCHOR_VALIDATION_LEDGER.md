<!--
  SOURCE: fjkiani/crispro monorepo -> publications/AK_ANCHOR_VALIDATION_LEDGER.md
  PUSHED TO backend-v2 for the team building against this repo.

  PATH MAPPING (monorepo -> this repo, crispro-backend-v2):
    oncology-coPilot/oncology-backend-minimal/api/  ->  api/
    e.g. .../api/services/therapy_fit/feasibility_gate.py  ->  api/services/therapy_fit/feasibility_gate.py
         .../api/services/gene_calibration.py              ->  api/services/gene_calibration.py

  Manuscript references (10-spe, 00-mbd4, 02-trial-matching, 03-sae-resistance,
  06-io, 07-MFAP4, 08-kelim, 08-io-pan-cancer, 11-hgsoc-subgroup, timing-engine,
  05-pgx) live in the monorepo publications/ tree, not in this backend repo.
-->

# AK Anchor Validation Ledger

**Status:** Ground-truth audit for hand-off. Read before touching the tumor-board packet.
**Scope:** Maps every product anchor to the post-anti-slop-rewrite manuscript evidence.
**Anchor patient:** AK — Stage IVB HGSOC, MBD4 p.K431Nfs*54 homozygous, TP53 mutant, BRCA WT (LOH unknown), MSS, PD-L1 CPS 10, weak ER+, CA-125 2842, KELIM 0.87.

> **How to read this:** Each anchor is tagged `VALIDATED`, `SLOP`, or `NEEDS_VALIDATION`.
> - `VALIDATED` = safe to present as a claim (with the stated confidence bound).
> - `SLOP` = debunked or overstated; **must not** appear in any board packet or deck.
> - `NEEDS_VALIDATION` = mechanistically plausible; present as *rationale for testing*, never as a result.
>
> These verdicts follow the numbers as rewritten under `publications/_publication-skills/anti-ai-slop-review/`.
> The rewrites made the numbers **worse and more honest** on purpose. Trust the survivors.

---

## Anchor status matrix

| Anchor | Evidence source | Verdict | Bounding number |
|---|---|---|---|
| **SPE — Structural Pharmacology Engine** (feasibility gate) | `10-spe-feasibility-gate/rxiv/manuscript.md` | ✅ VALIDATED | Deterministic. Ivermectin 250× gap → FAIL; metformin 0.08× → PASS |
| **S/P/E — Sequence/Pathway/Evidence** (efficacy scoring) | orchestrator code (no manuscript) | ⚠️ PARTIAL | Scoring runs; `gene_calibration.py` still mocks ClinVar with random numbers |
| **WIWFM** (variant → efficacy) | anchored on `00-mbd4` for AK only | ⚠️ VALIDATED for AK's variant only | Generic WIWFM confidence not independently validated |
| **Full Therapy Ranking** | `10-spe` (quarantine) + `02-trial-matching` (fit) | ✅ VALIDATED as filter/ranker; ❌ NOT as outcome predictor | Mechanism fit separates DDR 0.874 vs non-DDR 0.038; survival null HR=1.122, p=0.288 |
| **SL — Synthetic Lethality** | `00-mbd4-manuscript/rxiv/manuscript.md` | ✅ VALIDATED (cell-line/in-silico) | MBD4-LOF → ATR dependence (ceralasertib p=0.021, d=−0.50), **not** PARP |
| **IO — Immuno-oncology** | `06-io-response-prediction` + `08-io-pan-cancer` | 🔴 NEEDS_VALIDATION | Melanoma AUC 0.601 nested CV, **permutation p=0.191**; pan-cancer BLOCKED (no labels) |
| **Resistance Prophet** | `03-sae-resistance` + `07-MFAP4` + `08-kelim-resistance` + `timing-engine` | 🟡 MIXED | See breakdown |
| **Patient AK profile** | `00-mbd4` + `11-hgsoc-subgroup` + `05-pgx` | ✅ Best-anchored patient | MBD4→ATR/cytidine axis is the headline that survived every confounder test |

---

## Per-anchor detail

### 1. SPE (Structural Pharmacology Engine) — ✅ VALIDATED
- **Source:** `publications/10-spe-feasibility-gate/rxiv/manuscript.md`
- **What's real:** Deterministic gap ratio = `IC50 / free_Cmax`. Three-band (PASS <5×, CONDITIONAL 5–50×, FAIL >50×). No model, no training, no drift.
- **Receipts:** Ivermectin 250× → FAIL + precipitation artifact flag. Metformin 0.08× → PASS. LLM benchmark shows GPT/Claude hallucinate PK verdicts; the gate does not.
- **Code:** `oncology-coPilot/oncology-backend-minimal/api/services/therapy_fit/feasibility_gate.py`, wired at scoring step 0 in `scoring.py`.
- **Validate next:** nothing blocking. Optional: expand candidate PK table beyond the ovarian panel with sourced Cmax/PPB.

### 2. S/P/E (Sequence/Pathway/Evidence scoring) — ⚠️ PARTIAL
- **What's real:** orchestrator assembles S+P+E weighted score; runs end-to-end.
- **SLOP risk:** `gene_calibration.py` mocks ClinVar percentiles with random numbers. Any confidence derived from that path is **not** publication-grade.
- **Validate next:** replace mocked calibration with a real ClinVar/gnomAD-backed percentile source; re-report confidence after.

### 3. WIWFM — ⚠️ VALIDATED for AK's variant only
- **What's real:** MBD4-LOF biology (see anchor 5) makes AK's variant-level call defensible.
- **SLOP risk:** generic per-drug WIWFM confidence numbers are not independently validated.
- **Validate next:** hold-out cohort with known drug outcomes to calibrate WIWFM confidence bands.

### 4. Full Therapy Ranking — ✅ filter/ranker, ❌ outcome predictor
- **Source:** `02-trial-matching/rxiv/manuscript.md`
- **What's real (construct validity):** 7-D mechanism vector cleanly separates DDR-directed trials (mean fit 0.874) from non-DDR (0.038). Reveals a **precision-ineligible majority**: 53.7% of TCGA-OV don't reach strong mechanistic alignment.
- **What's SLOP:** retrospective survival is **null (HR=1.122, p=0.288)**. Do not claim survival benefit from ranking.
- **Use it to:** *find* DDR/ATR trials for AK, not to *promise* outcome.

### 5. SL (Synthetic Lethality) — ✅ VALIDATED (cell-line/in-silico) — **AK HEADLINE**
- **Source:** `00-mbd4-manuscript/mbd4_parp_response/rxiv/manuscript.md`
- **What's real:** MBD4-LOF defines an **ATR-checkpoint-dependent** state → ceralasertib sensitivity (p=0.021, Cohen's d=−0.50). Vulnerability **strengthened** under confounder tests (MSI-H purge, TP53 stratification). Cytidine analogs = strong SL axis.
- **Falsified (good):** the "MBD4 loss → PARP1 upregulation → PARP-inhibitor sensitivity" hypothesis is **rejected**. This prevents a mis-targeted PARP trial for AK.
- **Validate next:** wet-lab confirmation in an MBD4-null HGSOC model; the current evidence is computational/cell-line.

### 6. IO — 🔴 NEEDS_VALIDATION
- **Sources:** `06-io-response-prediction/rxiv/manuscript.md`, `08-io-pan-cancer/DATA_VERIFICATION_STATUS.md`
- **Melanoma model:** two-pathway (exhaustion + infiltration) AUC 0.601 nested CV — matches TMEscore (0.619)/IMPRES (0.587) but **permutation test p=0.191** → does not clear chance. Report the optimism gap (0.687→0.601).
- **Pan-cancer:** **BLOCKED** — response labels live in publication supplementary PDFs/Excel, not programmatically accessible. AUC uncomputable.
- **Validate next (unblock task):** extract GSE206422 (and alternatives) response labels from Nat Commun supplementary tables → recompute AUC. Until then, **no IO efficacy claim.**

### 7. Resistance Prophet — 🟡 MIXED (most SLOP purged here)
- 🔴 **SAE features = DEBUNKED.** `03-sae-resistance`: headline AUROC **0.783 collapses to 0.478** (worse than chance) after fixing CV data leakage. Only durable signal = plain DNA-repair gene counts. **Kill every SAE-resistance slide.**
- 🔴 **MFAP4 = OVERSTATED.** `07-MFAP4`: 0.763 → corrected **0.684, CI touches chance**, no independent survival stratification. Weak signal oversold.
- 🟡 **KELIM convergence = SIMULATION ONLY.** `08-kelim-resistance/MANUSCRIPT.md`: interaction model **+0.000 uplift** over Colomban additive on simulated data; coefficients in `ovarian.py` are **placeholders**. Underlying KELIM biology (Colomban 2023, You 2022) is externally validated literature — cite *that*, not our engine. AK's KELIM 0.87 is interpretable via literature, not via our numbers.
- ✅ **PFI Timing Engine = VALIDATED.** `timing-engine/rxiv/manuscript.md`: **95.6% exact-day agreement** on reannotated TCGA-OV; distributional consistency with ARIEL3 (χ²=2.38, p=0.12). Arithmetic verified separately from clinical plausibility → non-circular.
- **Validate next:** real-data KELIM validation (ARIEL2/3, GOG-0218) before any convergence-engine number is quoted.

### 8. Patient AK profile — ✅ best-anchored patient
- **Prognostic context:** `11-artistry7-hgsoc-subgroup` — low-FAP/high-CXCL10 state, HR=0.72, p=3.05×10⁻⁶, n=2,446. **Prognostic only** (patient selection), not predictive.
- **PGx safety:** `05-pgx-dosing-guidance` — specificity solid (523 nonactionable, p=0.904); actionable-carrier benefit large but **underpowered** (83.1% RRR, p=0.054); CYP2C19-clopidogrel gradient clear (4.28×, p=6.7×10⁻⁴).

---

## Tumor-board guidance for AK

**Present with confidence (VALIDATED):**
1. **MBD4-LOF → ATR-inhibitor rationale (ceralasertib), NOT PARP** — the headline; falsifies the PARP route, prevents a mis-targeted trial.
2. **Cytidine-analog synthetic-lethal axis** as a second mechanistic option.
3. **SPE feasibility gate** on any repurposing candidate (quarantine with receipts).
4. **PFI timing** for platinum-free-interval sequencing.
5. **HGSOC low-FAP/high-CXCL10 prognostic context** (prognostic only).

**Do NOT present (SLOP / debunked):**
- SAE "diamond feature" resistance scores (0.478 honest CV).
- MFAP4 as a resistance biomarker (CI touches chance).
- Any IO efficacy claim (permutation p=0.191; pan-cancer blocked).
- KELIM *convergence-engine* numbers as if earned (simulated placeholders — cite literature KELIM instead).

**Frame as "rationale for testing" (NEEDS_VALIDATION):**
- Mechanism-based trial matches (great filter, null outcome prediction).

---

## Open validation tasks (hand-off)

| # | Task | Owner | Unblocks |
|---|---|---|---|
| V1 | Replace mocked ClinVar calibration (`gene_calibration.py`) with real percentile source | backend | S/P/E confidence |
| V2 | Extract GSE206422 (+alt) IO response labels from Nat Commun supp → recompute AUC | data | IO anchor |
| V3 | Real-data KELIM validation (ARIEL2/3, GOG-0218) | clinical/stats | Resistance Prophet KELIM |
| V4 | Wet-lab MBD4-null HGSOC model → ceralasertib sensitivity | wet-lab | SL anchor promotion |
| V5 | WIWFM confidence calibration on outcome-linked hold-out | ML | generic WIWFM |
| V6 | Purge SAE-resistance + MFAP4 claims from all decks/packets | comms | anti-slop compliance |
