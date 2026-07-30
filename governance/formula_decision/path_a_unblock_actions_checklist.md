# PATH A Unblock Actions Checklist
**Document type:** Governance action checklist  
**Status:** ACTIVE — actions authorized upon manager signature of `path_a_manager_decision_record.md`  
**Version:** 1.0  
**Prepared by:** Formula Decision Recorder — 8D MoA Vector Manuscript & Patent Package

---

> **Prerequisite for all actions below:** `path_a_manager_decision_record.md` must be signed by the manager. No action below is authorized until that signature is in place.

---

## Ordered Action List

---

### Action 1 — Lock Manuscript §2.4 Formula Certainty Language (CT-01)

- [ ] Remove all hedged or conditional formula language from manuscript §2.4; replace with definitive PATH A statement: `fit = clip((p·t) / ‖t‖₂, 0, 1)`
- **Owner:** [MANUSCRIPT LEAD — PLACEHOLDER]
- **Input required:** Signed `path_a_manager_decision_record.md`; current manuscript §2.4 draft
- **Output:** Updated manuscript §2.4 with locked formula language; CT-01 quarantine lifted
- **Deadline:** [PLACEHOLDER — MANAGER TO COMPLETE]
- **Dependency:** Manager signature on decision record (Action 0 — prerequisite)

---

### Action 2 — Apply Manuscript §2.4 Narrative Update (Change 1.2)

- [ ] Apply Change 1.2: update §2.4 narrative to confirm PATH A as the production ranker formula; ensure no PATH B language remains anywhere in the manuscript
- **Owner:** [MANUSCRIPT LEAD — PLACEHOLDER]
- **Input required:** CT-01 wording lock (Action 1 completed); Change 1.2 diff/patch
- **Output:** Revised manuscript with §2.4 narrative finalized; Change 1.2 marked applied
- **Deadline:** [PLACEHOLDER — MANAGER TO COMPLETE]
- **Dependency:** Action 1 completed

---

### Action 3 — Obtain Access to `trial_moa_vectors.json` (BLOCKER-07)

- [ ] Resolve trade-secret access blocker for `trial_moa_vectors.json`; obtain authorized read access for computation lead
- **Owner:** [DATA STEWARD / LEGAL — PLACEHOLDER]
- **Input required:** Authorization from data owner; BLOCKER-07 resolution process
- **Output:** Authorized access to `trial_moa_vectors.json` confirmed in writing
- **Deadline:** [PLACEHOLDER — MANAGER TO COMPLETE]
- **Dependency:** Manager signature on decision record (establishes which formula to use for recomputation)

---

### Action 4 — Recompute DL-03 DDR Mean Under PATH A

- [ ] Recompute DDR mean for trial registry abstract entry (currently stated as 0.874) using PATH A formula and `trial_moa_vectors.json`; record new value
- **Owner:** [COMPUTATION LEAD — PLACEHOLDER]
- **Input required:** `trial_moa_vectors.json` (Action 3 completed); PATH A formula: `fit = clip((p·t) / ‖t‖₂, 0, 1)`
- **Output:** Verified DDR mean value for DL-03; updated trial registry abstract entry; DL-03 quarantine lifted
- **Deadline:** [PLACEHOLDER — MANAGER TO COMPLETE]
- **Dependency:** Action 3 completed (BLOCKER-07 resolved)

---

### Action 5 — Recompute PC-05 DDR Mean Under PATH A

- [ ] Recompute DDR mean for trial registry full entry (currently stated as 0.821) using PATH A formula and `trial_moa_vectors.json`; record new value
- **Owner:** [COMPUTATION LEAD — PLACEHOLDER]
- **Input required:** `trial_moa_vectors.json` (Action 3 completed); PATH A formula: `fit = clip((p·t) / ‖t‖₂, 0, 1)`
- **Output:** Verified DDR mean value for PC-05; updated trial registry full entry; PC-05 quarantine lifted
- **Deadline:** [PLACEHOLDER — MANAGER TO COMPLETE]
- **Dependency:** Action 3 completed (BLOCKER-07 resolved)

---

### Action 6 — Recompute DL-07 DDR Mean and Discrimination Ratio Under PATH A

- [ ] Recompute DDR mean and 37.4× discrimination ratio for trial registry full entry (DL-07) using PATH A formula and `trial_moa_vectors.json`; record new values; note that recomputed DDR mean must be ≤ 0.8898 (PATH A ceiling for p_ref) — any value above this ceiling indicates a data or script error
- **Owner:** [COMPUTATION LEAD — PLACEHOLDER]
- **Input required:** `trial_moa_vectors.json` (Action 3 completed); PATH A formula: `fit = clip((p·t) / ‖t‖₂, 0, 1)`
- **Output:** Verified DDR mean and discrimination ratio for DL-07; updated trial registry full entry; DL-07 quarantine partially lifted (statistics portion only — see Action 7 for Figure 2 discrepancy)
- **Deadline:** [PLACEHOLDER — MANAGER TO COMPLETE]
- **Dependency:** Action 3 completed (BLOCKER-07 resolved)

---

### Action 7 — Initiate Figure 2 Provenance Investigation (CT-02)

- [ ] Formally open Figure 2 provenance investigation: identify which script, which vector version, and which patient profile generated Figure 2 DDR mean = 0.983; this value is mathematically impossible under PATH A (ceiling 0.8898 for p_ref) and is publication-blocking
- **Owner:** [COMPUTATION LEAD — PLACEHOLDER]
- **Input required:** Signed `path_a_manager_decision_record.md` (establishes PATH A ceiling as reference); repo access (separate blocker — must be resolved independently); Figure 2 generation script history
- **Output:** Written provenance report identifying source of DDR mean = 0.983; corrected Figure 2 with verified value ≤ 0.8898; CT-02 quarantine lifted only upon confirmed correction
- **Deadline:** [PLACEHOLDER — MANAGER TO COMPLETE — NOTE: PUBLICATION-BLOCKING]
- **Dependency:** Manager signature on decision record; repo access blocker resolved (separate from formula decision)

---

### Action 8 — Full Manuscript PATH B Language Audit

- [ ] Audit entire manuscript, supplementary materials, and patent application for any remaining PATH B language (`fit = clip((p·t) / (‖p‖₂ · ‖t‖₂), 0, 1)`); correct all instances to PATH A
- **Owner:** [MANUSCRIPT LEAD — PLACEHOLDER]
- **Input required:** Signed `path_a_manager_decision_record.md`; full manuscript and patent draft files
- **Output:** Audit report confirming zero PATH B language remaining; corrected files
- **Deadline:** [PLACEHOLDER — MANAGER TO COMPLETE]
- **Dependency:** Action 1 and Action 2 completed

---

## Actions NOT Unblocked by PATH A Selection (Listed for Completeness)

The following items remain blocked by separate issues and are **not** authorized or unblocked by the PATH A formula decision:

| Item | Blocker | Required Action |
|------|---------|-----------------|
| CT-03 / DL-05 / PC-06 (LATIFY delta +0.366 / +0.2641) | Vector version conflict — separate from formula decision | Identify and commit correct vector version; recompute LATIFY deltas |
| PC-02 (reproducibility downgrade) | Permanent — not formula-related | No action; permanent downgrade stands |
| Repo access blockers | Separate infrastructure/access issue | Resolve repo access independently |

---

*This checklist is the operational companion to `path_a_manager_decision_record.md`. All actions are contingent on manager signature of that record.*
