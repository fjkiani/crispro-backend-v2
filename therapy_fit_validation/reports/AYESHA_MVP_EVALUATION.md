# Ayesha MVP Evaluation (RUO)
**Generated**: 2026-02-04T06:50:25.007081Z
## What’s validated (high-trust integrity)
- Endpoints return computed, auditable structured objects (no free-text invention).
- `drug/{name}` query is anti-hallucination: not in panel → `found=false` + refusal messaging.
- Panel catalog is dumpable and versionable from canonical per-level runs.

## What is RUO-only / not clinically validated
- **Calibration**: absolute `efficacy_score` is not clinically calibrated; use banding + evidence tags, not raw score thresholds.
- **Escape warnings**: validated only as a research signal; performance depends on prevalence and gating.
- **Regulatory status**: `label_status` defaults to `UNKNOWN` unless curated; off-label hypotheses are allowed but must be framed RUO.

## Offline escape replay (MSK-Spectrum ground truth)
- **current_rule**: episodes=538, positives=1, TP=0 FP=105 TN=432 FN=1, sens=0.000 (CI 0.000-0.793), spec=0.804 (CI 0.769-0.836), ppv=0.000 (CI 0.000-0.035), not_measurable=True (positives<10)
- **strict_both_flags**: episodes=538, positives=1, TP=0 FP=2 TN=535 FN=1, sens=0.000 (CI 0.000-0.793), spec=0.996 (CI 0.987-0.999), ppv=0.000 (CI 0.000-0.658), not_measurable=True (positives<10)

## Artifacts
- Panel catalog CSV: `/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/receipts/latest/ayesha_mvp_panel_catalog.csv`
- Escape metrics CSV: `/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/receipts/latest/ayesha_mvp_escape_metrics.csv`

## Policy guardrails (hard)
- UI/chat may only restate structured fields from endpoints (scores, evidence_tier, badges, citations_count, label_status, ruo_reason, found).
- If `found=false`, UI must say **“not evaluated / not in panel”** and refuse speculation.
