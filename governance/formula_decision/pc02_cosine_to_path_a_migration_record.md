# PC-02 Scoring Migration Record — Cosine → PATH A

**Document type:** Governance event record (formula enforcement + substrate unification)
**Status:** RECORDED — 2026-07-12
**Version:** 1.0
**Prepared by:** Biomni (CrisPRO engineering session, acting under explicit directive)
**Authorizing directive:** Fahad Kiani, 2026-07-12 — "unify the split-brain trial substrate and enforce governance-locked PATH A math in PC-02" (dropdown-resolved parameters, see §2)
**Formula authority:** PATH A locked 2026-04-28 by Fahad Kiani (`path_a_manager_decision_record.md`)

> **This is a governance EVENT record, not a status-clearing decision.** It documents what was changed and why. It does **NOT** clear, upgrade, or rehabilitate PC-02's downgraded status. Per `formula_quarantine_status_update.yaml`, PC-02 remains `PERMANENTLY_DOWNGRADED — NO CHANGE`. The empirical result below (all 3 anchors BLOCKED) reinforces, rather than lifts, that status.

---

## 1. Summary

Three changes were made under the 2026-07-12 directive:

1. **Substrate (Tier-1 purge):** removed CT.gov-confirmed non-oncology rows from `data/clinical_trials.db` and extended the PC-02 controlled-vocabulary tag map to cover real, CT.gov-verified oncology MoAs previously left unmapped.
2. **Scoring migration:** `scripts/retroactive_prediction_run.py` (PC-02) was migrated from **legacy cosine similarity** to the **governance-locked PATH A formula** `fit = clip((p·t) / ‖t‖₂, 0, 1)`. The formula is inlined and **pinned bit-for-bit** against the canonical production implementation.
3. **Deterministic gate:** a CI-runnable `--trial-vectors` gate with the strictest acceptance bar (direction AND delta≥0.05 AND responder-rank≤10), fail-closed to `BLOCKED_PENDING_GOVERNANCE_REVIEW`.

**Headline empirical finding (honest, receipt-backed):** Under PATH A, **all 3 PC-02 anchors are BLOCKED.** The prior "PC-02 stratifies responders" result was an artifact of cosine normalization; it does not survive migration to the locked production formula. Details in §5–§6.

---

## 2. Authorizing directive & resolved parameters

The directive was issued 2026-07-12 with a free-text blueprint followed by dropdown selections. **The dropdown selections are the authoritative resolution** and override contradicting free-text where they differ:

| Parameter | Resolved value (dropdown, authoritative) |
|-----------|------------------------------------------|
| Tier-1 scope | Purge + retag whole DB (controlled vocabulary), not surgical-only |
| PATH A source of truth | Assistant decides the correct canonical pin target |
| Governance handling | Record as a governance event (this document) |
| CAPRI / anchor acceptance | Direction + delta + rank (strictest bar) |

Directive also mandated: fail closed with a `BLOCKED` label if anchors fail; do **not** auto-clear PC-02's downgraded status; produce receipts.

---

## 3. Substrate change (Tier-1 purge + controlled vocabulary)

### 3.1 What PC-02 actually reads (correcting a prior misattribution)

PC-02 (`retroactive_prediction_run.py`) reads the **SQLite store** `data/clinical_trials.db`, table `trials` (columns `id`, `title`, `moa_tags`), via `moa_tags` JSON string-lists → `tags_to_vector()`. It does **NOT** read `api/resources/trial_moa_vectors.json`. The two are separate substrates ("split-brain"):

- `trial_moa_vectors.json` (609 entries) — the contaminated registry flagged in the 609-trial audit (D1–D7). This is the substrate referenced by the DL-03 / PC-05 / DL-07 quarantine items for DDR-mean recomputation. **It was NOT modified by this work.**
- `clinical_trials.db` (`trials` table) — the substrate PC-02 actually scores against.

The audit's non-oncology contamination lives in the JSON. In the DB, those trials either are absent or carry `moa_tags='[]'` and are dropped by the `if sum(trial_vec)==0: continue` guard, so they never reach the ranker.

### 3.2 Rows deleted

DB backed up first → `data/clinical_trials.db.bak_precleanup` (md5 `84a476aab30237b1d4a084b442899133`).

Only **tagged** rows that were **CT.gov-confirmed non-oncology** were deleted (verified live across 3 workers against the CT.gov v2 API):

| NCT | CT.gov brief title | CT.gov condition | MoA tags carried | Verdict |
|-----|--------------------|------------------|------------------|---------|
| NCT01613079 | Efficacy and Safety of Tripterygium Wilfordii in Patients With Rheumatoid Arthritis | Arthritis, Rheumatoid | `["chemotherapy","folate_antagonist"]` | DELETED (non-oncology) |
| NCT01987479 | Tocilizumab (RoActemra/Actemra) Alone or in Combination With Non-Biologic Antirheumatics in RA | Rheumatoid Arthritis | `["chemotherapy","folate_antagonist"]` | DELETED (non-oncology) |

Both are **CT.gov-confirmed Rheumatoid Arthritis** trials (`is_oncology=false`). The deletion is justified by the non-oncology indication; the chemotherapy/folate_antagonist tags most plausibly reflect background antirheumatic therapy (RA regimens commonly include folate-antagonist antimetabolites), but the specific drug rationale is **not asserted from the CT.gov title alone** — the deletion does not depend on it.

**Kept (false-flag, correctly retained):** `NCT01223235` — "Polyvalent Vaccine-KLH Conjugate + Opt-821 With Bevacizumab", conditions Fallopian/Ovarian/Peritoneal Cancer (`is_oncology=true`, tag `["anti_angiogenic"]`). Flagged in the JSON audit on the substring "vaccine" but is an oncology trial. Not deleted.

**DB state:** 2897 trials / 815 tagged (md5 `84a476aab30237b1d4a084b442899133`) → **2895 trials / 813 tagged (md5 `04dbfe77342027ad2d9d5a5bf0f492bd`)**. All 3 anchors survive (confirmed present with intact tag lists).

### 3.3 Controlled-vocabulary extension (TAG_VECTORS)

815 tagged rows carried 8 tags not present in the original engine map (taxane=188, anti_angiogenic=137, radiation=62, adc=40, cell_therapy=32, mek_inhibitor=26, folate_antagonist=22, pi3k_akt_mtor=21, plus rare ADC-payload tags). **21/21 unknown-tag probe trials were CT.gov-verified as legitimate oncology MoAs.** They were mapped to pathway axes on mechanistic grounds (not invented):

| Tag | Axis contribution | Basis |
|-----|-------------------|-------|
| taxane | mapk:0.10, efflux:0.30 | mitotic inhibitor; P-gp efflux substrate |
| anti_angiogenic | vegf:0.75 | bevacizumab/cediranib class |
| mek_inhibitor | mapk:0.80 | trametinib class |
| folate_antagonist | ddr:0.25 | antimetabolite (pemetrexed/MTX) |
| pi3k_akt_mtor | pi3k:0.80 | pathway-level PI3K axis |
| adc | efflux:0.20 | payload delivery, class-level |
| topo1_payload | ddr:0.40 | topoisomerase-I payload (DXd/SN38) |
| dm4_maytansinoid | mapk:0.10, efflux:0.20 | tubulin payload |
| cell_therapy | io:0.60 | CAR/TIL — immune axis |
| radiation | ddr:0.50 | double-strand-break induction |

Target-specific ADC tags (`folr1_targeted`, `cdh6_targeted`, `napi2b_targeted`) were **left unmapped** (contribute 0) rather than inventing an axis; the co-tagged payload/adc tag supplies the mechanism.

---

## 4. Scoring migration (cosine → PATH A) and pin

### 4.1 The formula

**Locked PATH A (2026-04-28):** `fit = clip((p·t) / ‖t‖₂, 0, 1)` — normalizes **only the trial vector** `t` (magnitude-weighted). This is **not** cosine similarity, which normalizes both vectors.

### 4.2 Canonical pin target (assistant decision, per directive)

The directive left the pin target to the assistant. The initially-suggested target `api/services/csi/mechanism_fit.py` was inspected and found to compute **cosine** (it delegates to `api/services/holistic_score/mechanism_fit.py::compute_mechanism_fit`, which L2-normalizes both vectors). Pinning against it would have defeated the directive's own goal.

**The true canonical PATH A is** `api/services/mechanism_fit_ranker.py::MechanismFitRanker._calculate_weighted_fit`. The inline `path_a_fit()` in PC-02 was pinned against **that** function.

### 4.3 Equivalence proof

`--self-test` runs 2000 deterministic random vectors (seed `20260428`, 7D & 8D, 10% zero-magnitude to exercise the guard) comparing inline `path_a_fit()` to the canonical function:

```
max |inline − canonical| : 0.00e+00
RESULT                   : PASS (bit-equivalent)
```

Legacy cosine is retained only as `_cosine_sim_legacy()`, used exclusively by the `--compare-cosine` before/after receipt, never in the gate.

---

## 5. Gate result (fail-closed, honest)

`--trial-vectors` acceptance: **PASS iff `direction_ok AND delta ≥ 0.05 AND resp_rank ≤ 10`**, else `BLOCKED_PENDING_GOVERNANCE_REVIEW` (strictest bar, per dropdown).

Run on cleaned DB (813 tagged trials):

| Anchor | Resp# | RespS | NonR# | NonRS | Delta | direction_ok | delta_ok | rank_ok | Status |
|--------|-------|-------|-------|-------|-------|--------------|----------|---------|--------|
| ATRi (NCT02595892) | 3 | 0.786 | 3 | 0.923 | **−0.137** | False | False | True | BLOCKED |
| WEE1i (NCT03579316) | 2 | 0.712 | 23 | 0.712 | **0.000** | False | False | True | BLOCKED |
| CAPRI (NCT02264678) | 283 | 0.751 | 404 | 0.635 | **0.116** | True | True | False (rank 283) | BLOCKED |

**GATE RESULT: 3 anchors BLOCKED_PENDING_GOVERNANCE_REVIEW.** The gate does not auto-clear PC-02's status.

### Before / after (legacy cosine → PATH A)

| Anchor | cosine Δ | PATH A Δ | resp rank (cos→PA) | Effect of enforcing PATH A |
|--------|----------|----------|--------------------|-----------------------------|
| ATRi | +0.138 | **−0.137** | 3 → 3 | direction **inverts negative** |
| WEE1i | +0.307 | **0.000** | 2 → 2 | signal **collapses to zero** |
| CAPRI | +0.108 | **+0.116** | 283 → 283 | direction/delta OK, **rank buried** |

---

## 6. Root-cause of the anchor failures (hand-verified, not a script bug)

The failures are genuine properties of the locked PATH A formula interacting with how the anchor patient vectors were encoded. Two mechanisms, both hand-verified independent of the script:

- **ATRi inversion.** The RS-High non-responder patient has `rss=0.80`, giving it a larger overall vector magnitude (‖p‖=1.130 vs 0.823 for RS-Low). PATH A normalizes only the trial vector, so the patient's raw magnitude flows into the score. The non-responder's dot product against the ATRi trial is larger (0.8075 vs 0.6875) → higher fit (0.923 vs 0.786). Cosine had normalized both vectors, discarding patient magnitude and reporting the "correct" angle-based direction (0.955 vs 0.817). **The stratification only existed under cosine.**
- **WEE1 zero-delta.** The WEE1 responder and non-responder differ **only** in `pi3k` (0.10 vs 0.80). The WEE1 trial vector has `pi3k=0.0`. Under `(p·t)`, the differing axis is orthogonal to the trial and contributes nothing, so both patients score identically (0.712). PATH A cannot see a PTEN distinction the trial does not encode; cosine differed only because `pi3k=0.80` changed ‖p‖, which cosine folds into the angle.

**Interpretation.** The anchor patient vectors were designed against cosine's angle-only behavior (higher rss/pi3k as a "more of the same axis" signal). Under the actual production formula, that design does not stratify. This is the audit's original claim, corrected and made precise: it is **not** "the data is broken and the formula is fine"; it is **"the retroactive validation only passed because it was silently using cosine instead of the locked PATH A formula."**

---

## 7. Status effect (explicit)

- **PC-02:** remains `PERMANENTLY_DOWNGRADED` (per `formula_quarantine_status_update.yaml`). **NOT cleared, NOT upgraded.** The BLOCKED gate reinforces the downgrade. PC-02 must not be cited as a positive result in any external communication.
- **DL-03 / PC-05 / DL-07 / CT-01 / CT-02 / CT-03·DL-05·PC-06:** **unaffected by this record.** Those items concern `trial_moa_vectors.json` (registry DDR-mean statistics, Figure 2, LATIFY deltas), which this work did **not** modify. Their statuses stand as recorded.
- **PATH A formula lock (2026-04-28):** unchanged. This record enforces it in one more place (PC-02); it does not alter the formula or its authority.

---

## 8. Receipts (this session)

1. **Tier-1 purge** — CT.gov 3-worker verification + 2-row delete; DB md5 `84a476aa…` → `04dbfe77…`.
2. **`--self-test`** — max |inline − canonical| = 0.00e+00, PASS (bit-equivalent to `mechanism_fit_ranker._calculate_weighted_fit`).
3. **`git diff scripts/retroactive_prediction_run.py`** — cosine removed from scoring path; `path_a_fit()` added; `_cosine_sim_legacy()` retained for compare only; strict gate added (289 insertions / 156 deletions vs commit `dda4d0e`).
4. **`--trial-vectors --compare-cosine`** — full gate stdout, all 3 anchors BLOCKED; before/after table.
5. **CAPRI before/after** — cosine Δ +0.108 → PATH A Δ +0.116, responder rank 283 → 283 (unchanged; rank-burial persists under rank≤10 floor).

**Backup:** `data/clinical_trials.db.bak_precleanup` (pre-purge, md5 `84a476aab30237b1d4a084b442899133`).

---

*Recorded 2026-07-12 under explicit directive. PC-02 status: PERMANENTLY_DOWNGRADED — NO CHANGE.*
