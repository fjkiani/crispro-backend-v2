# Track B Sample Attrition Ledger (Workstream B)

## Token: `TRACK_B_518_SAMPLE_ORIGIN = INFERRED_ONLY`

The value 518 as propagated in every current artifact is, by the repository's own admission (MODEL_CARD.md section 1.5; track_b_v3_evidence.json n_total_provenance), INFERRED from the v2 comparator receipt on a linkage assumption, not a recorded field of the v3 receipt. The original receipt's sample set is unrecoverable: no 518-sample ID list exists in any swept artifact (MISSING limb), and 0 of 18 prespecified filter paths from the pinned package reproduce 518 (closest: 548). The number was introduced in a single commit and never edited, so there is no evidence of post-outcome tuning of the NUMBER itself (POST_HOC not assigned); the post-hoc element in this claim line is the 5-gene feature selection on the evaluation data, classified separately as C08 LEAKAGE_AFFECTED. REPRODUCED is impossible: the set membership is unverifiable.

## Attrition chain (recomputed from the per-sample manifest)

| Step | n | events | removed | events removed |
|---|---|---|---|---|
| all_package_rows | 764 | 67 | 0 | 0 |
| sample_type == 'tumor' | 746 | 67 | 18 | 0 |
| AND neo != 'y' | 728 | 63 | 18 | 4 |
| AND endpoint class != INDETERMINATE at 183d (= FIVE_COHORT_INTERNAL) | 694 | 63 | 34 | 0 |
| AND NOT canonical_blacklist_member (= CURATED_OVARIAN_CANONICAL_COMPATIBLE) | 668 | 62 | 26 | 1 |

## 18 prespecified denominator variants (recomputed; equal to committed artifact)

| variant | n | events | blacklist |
|---|---|---|---|
| all_package_rows | 764 | 67 | False |
| all_package_rows__canonical_blacklist_applied | 738 | 66 | True |
| analysis_set_permissive | 694 | 63 | False |
| analysis_set_permissive__canonical_blacklist_applied | 668 | 62 | True |
| strict_platinum_set | 382 | 40 | False |
| strict_platinum_set__canonical_blacklist_applied | 356 | 39 | True |
| endpoint_definite_class | 727 | 67 | False |
| endpoint_definite_class__canonical_blacklist_applied | 701 | 66 | True |
| tumor_only | 746 | 67 | False |
| tumor_only__canonical_blacklist_applied | 720 | 66 | True |
| tumor_and_not_neoadjuvant | 728 | 63 | False |
| tumor_and_not_neoadjuvant__canonical_blacklist_applied | 702 | 62 | True |
| analysis_set_serous_only | 616 | 53 | False |
| analysis_set_serous_only__canonical_blacklist_applied | 590 | 52 | True |
| analysis_set_late_stage_only | 626 | 61 | False |
| analysis_set_late_stage_only__canonical_blacklist_applied | 600 | 60 | True |
| analysis_set_serous_late_stage | 574 | 52 | False |
| analysis_set_serous_late_stage__canonical_blacklist_applied | 548 | 51 | True |

Variants hitting n=518: NONE; hitting 52 events: ['analysis_set_serous_late_stage', 'analysis_set_serous_only__canonical_blacklist_applied']; both: NONE.

## Origin evidence

- **earliest_artifact_with_518**: {"file": "receipts/model_53_v2_comparator.json", "sha256": "b55410f73290c9114c6f197f123ec82f0eeb178873458a95378f6d568e1495b7", "generated_at": "2026-07-20T11:51:53.746916+00:00", "committed_to_backend_at": "361c4765 (2026-07-20T12:12:01Z, 20 min later)"}
- **sample_id_list_recovered**: false
- **sample_id_list_evidence**: "No tracked file in any swept ref (backend 39 refs + tag, crispro_ms 22, crispro_inspect 5, Brenus x2, 9 bundles) contains >=400 GSM tokens other than three excluded non-Track-B files."
- **repo_admission**: "MODEL_CARD.md section 1.5 + track_b_v3_evidence.json n_total_provenance: 'INFERRED from model_53_v2_comparator.json ... NOT a v3 receipt field.'"
- **pickaxe_history**: {"commits_adding_or_removing_n518": ["361c476556fbf7b18e483d3f0a692c08f8e13c48 2026-07-20T12:12:01+00:00 feat(resistance): v2 external replication + pooled re-test + AK-demo evidence coherence (RUO)"], "interpretation": "518 entered once (361c4765) and was never edited; no outcome-aware revision of the number itself."}
- **reconciliation_attempt**: {"variants_evaluated": 18, "variants_hitting_n_518": [], "variants_hitting_52_events": ["analysis_set_serous_late_stage", "analysis_set_serous_only__canonical_blacklist_applied"], "variants_hitting_both": [], "closest_n": [[30, "analysis_set_serous_late_stage__canonical_blacklist_applied", 548, 51], [56, "analysis_set_serous_late_stage", 574, 52], [72, "analysis_set_serous_only__canonical_blacklis
- **generator_code**: "NEVER_COMMITTED (Workstream A corpus sweep; signature = cohort names + model-fit call + permutation + brier)"
