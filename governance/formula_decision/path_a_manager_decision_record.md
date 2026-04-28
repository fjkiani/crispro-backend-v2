# PATH A Formula Manager Decision Record
**Document type:** Formal governance decision record  
**Status:** SIGNED — EFFECTIVE 2026-04-28  
**Version:** 1.1  
**Prepared by:** Formula Decision Recorder — 8D MoA Vector Manuscript & Patent Package  
**Signed by:** Fahad Kiani (Manager of Record)  
**Signed on:** 2026-04-28

---

## 1. Decision Statement

PATH A (`fit = clip((p·t) / ‖t‖₂, 0, 1)`) is selected as the production ranker formula effective **2026-04-28**.

> **Manager approval statement (verbatim):** "Approved PATH A as production ranker formula effective immediately." — Fahad Kiani, 2026-04-28

---

## 2. Rationale

- **Manuscript alignment:** The manuscript §2.4 already describes PATH A correctly; no formula language change is required to the manuscript body upon this selection.
- **Patent alignment:** The patent application already discloses PATH A; this decision locks consistency between the production implementation and the disclosed formula, eliminating any prosecution risk from formula divergence.
- **Empirical consistency:** The 23× discrimination ratio reported in the trial registry is consistent with PATH A's magnitude-weighted scoring behavior; PATH B (cosine similarity, ceiling 1.0) would produce a materially different ratio and is inconsistent with the filed data.

> **Advisory note (non-binding):** The 23× ratio is cited as supporting evidence only. This decision is not contingent on that ratio surviving recomputation. The primary basis for selection is manuscript and patent alignment.

---

## 3. Effective Date / Time

**Effective:** 2026-04-28  
**Time zone:** UTC (session timestamp)

All downstream actions listed in §4 and in `path_a_unblock_actions_checklist.md` are **authorized to proceed immediately.**

---

## 4. Artifacts Unblocked by This Decision

| Artifact ID | File / Location | Action Now Permitted |
|-------------|-----------------|----------------------|
| DL-03 | Trial registry abstract (DDR mean 0.874) | Recompute DDR mean under PATH A; replace stated value once verified |
| DL-07 | Trial registry full entry (DDR mean 0.983; 37.4× ratio) | Recompute DDR mean and discrimination ratio under PATH A; replace stated values once verified |
| PC-05 | Trial registry full entry (DDR mean 0.821) | Recompute DDR mean under PATH A; replace stated value once verified |
| CT-01 | Manuscript §2.4 — formula certainty language | Finalize formula certainty language; remove hedging; lock wording to PATH A |
| CT-02 | Manuscript Figure 2 — DDR mean 0.983 discrepancy | PATH A selection defines the correct expected ceiling (0.8898 for p_ref); Figure 2 provenance investigation can now formally begin with a defined reference value |
| Change 1.2 | Manuscript §2.4 narrative | Apply §2.4 narrative update locking PATH A as production formula |

---

## 5. Artifacts Still Quarantined After This Decision

| Artifact ID | Reason Still Quarantined |
|-------------|--------------------------|
| DL-07 (Figure 2 DDR mean = 0.983) | Mathematically impossible under PATH A (ceiling 0.8898 for p_ref). PATH A selection does NOT resolve this. Requires independent investigation of Figure 2 provenance: which script, which vector version, which patient profile generated Figure 2. Publication-blocking until resolved. |
| CT-03 / DL-05 / PC-06 (LATIFY delta values: +0.366 / +0.2641) | Separate vector version issue — not a formula issue. Requires identification and commit of the correct vector version. PATH A selection has no effect on this quarantine. |
| PC-02 | Permanently downgraded for reproducibility reasons. Not affected by formula decision. Permanent status — no recomputation will change this. |

---

## 6. Sections Requiring Recomputation or Wording Lock

1. **Manuscript §2.4 — formula certainty language (CT-01)**
   - Action: Lock formula language to PATH A; remove any conditional or hedged phrasing
   - Owner: [MANUSCRIPT LEAD — PLACEHOLDER]
   - Deadline: [PLACEHOLDER — MANAGER TO COMPLETE]
   - Dependency: This decision record signed

2. **Manuscript §2.4 — narrative update (Change 1.2)**
   - Action: Apply narrative update confirming PATH A as production formula
   - Owner: [MANUSCRIPT LEAD — PLACEHOLDER]
   - Deadline: [PLACEHOLDER — MANAGER TO COMPLETE]
   - Dependency: CT-01 wording lock completed

3. **Trial registry DDR mean statistics — DL-03, DL-07, PC-05**
   - Action: Recompute all DDR means and discrimination ratios under PATH A using `trial_moa_vectors.json`
   - Owner: [COMPUTATION LEAD — PLACEHOLDER]
   - Deadline: [PLACEHOLDER — MANAGER TO COMPLETE]
   - Dependency: Access to `trial_moa_vectors.json` (currently BLOCKER-07 — trade secret access required)

4. **Figure 2 provenance investigation (CT-02 / DL-07 DDR 0.983)**
   - Action: Identify which script, vector version, and patient profile generated Figure 2; determine source of DDR mean = 0.983 (impossible under PATH A ceiling 0.8898)
   - Owner: [COMPUTATION LEAD — PLACEHOLDER]
   - Deadline: [PLACEHOLDER — MANAGER TO COMPLETE]
   - Dependency: This decision record signed (PATH A selection defines the reference ceiling); repo access (currently blocked — separate blocker)

5. **LATIFY delta values — CT-03 / DL-05 / PC-06**
   - Action: Identify and commit correct vector version; recompute LATIFY deltas
   - Owner: [COMPUTATION LEAD — PLACEHOLDER]
   - Deadline: [PLACEHOLDER — MANAGER TO COMPLETE]
   - Dependency: Vector version commit (separate from formula decision — not unblocked by this record)

---

## 7. Explicit Prohibition

PATH B language (`fit = clip((p·t) / (‖p‖₂ · ‖t‖₂), 0, 1)`) **must not be used** in any manuscript, patent, or external communication going forward.

This prohibition is effective upon signature of this record. Any document, slide, code comment, or communication referencing PATH B as the production formula must be corrected immediately. Violations must be reported to the manager of record.

---

## 8. Manager Signature Block

**Decision approved by:**

| Field | Value |
|-------|-------|
| Name | Fahad Kiani |
| Title | Manager of Record |
| Date | 2026-04-28 |
| Time | Session timestamp (UTC) |

**Approval statement:** "Approved PATH A as production ranker formula effective immediately."

**Signature:** Fahad Kiani ✓ (recorded in session 2026-04-28)

**Witness / Countersignature:** Not required for this governance tier.

---

## 9. Quarantine Carve-Out (Explicit)

This signature **does not** resolve and **does not** affect the following quarantined items:

| Item | Reason Unaffected |
|------|-------------------|
| DL-07 Figure 2 (DDR mean = 0.983) | Mathematically impossible under PATH A ceiling (0.8898 for p_ref). Separate investigation required. Publication-blocking. |
| CT-03 / DL-05 / PC-06 (LATIFY deltas) | Vector version issue, not a formula issue. |
| PC-02 | Permanently downgraded. No recomputation will change this. |

These three items remain in their prior quarantine state. This signature has no effect on them.

---

*This record supersedes all prior advisory memos regarding the PATH A / PATH B formula selection. It constitutes the authoritative governance record for the 8D MoA Vector production ranker formula, effective 2026-04-28.*
