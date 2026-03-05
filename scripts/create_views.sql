-- ============================================================
-- Operation TRIAL-HARDEN: Schema Migration + Discovery VIEWs
-- Run: sqlite3 data/clinical_trials.db < scripts/create_views.sql
-- ============================================================

-- Schema migration: add provenance columns
ALTER TABLE trials ADD COLUMN moa_tag_version TEXT;
ALTER TABLE trials ADD COLUMN moa_tag_ruleset_hash TEXT;
ALTER TABLE trials ADD COLUMN moa_tag_source_fields TEXT;
ALTER TABLE trials ADD COLUMN moa_tagged_at TEXT;
ALTER TABLE trials ADD COLUMN enrollment_status_label TEXT;

-- ── VIEW: Discovery-eligible (RECRUITING only) ────────────────
-- This is THE source of truth. discovery.py uses this view.
DROP VIEW IF EXISTS v_discovery_recruiting;
CREATE VIEW v_discovery_recruiting AS
SELECT *,
  'Enrolling' AS enrollment_label
FROM trials
WHERE (
  -- INCLUSION: Ovarian cancer + related conditions
  (
    lower(coalesce(conditions,'')) LIKE '%ovarian%'
    AND lower(coalesce(conditions,'')) NOT LIKE '%polycystic%'
    AND lower(coalesce(conditions,'')) NOT LIKE '%insufficiency%'
  )
  OR lower(coalesce(conditions,'')) LIKE '%fallopian%'
  OR lower(coalesce(conditions,'')) LIKE '%peritoneal%'
  OR lower(coalesce(title,'')) LIKE '%ovarian cancer%'
  OR lower(coalesce(title,'')) LIKE '%high grade serous%'
)
AND (
  -- EXCLUSION: Non-oncology noise
  lower(coalesce(conditions,'')) NOT LIKE '%infertility%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%endometrial%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%cervical%'
  AND lower(coalesce(title,'')) NOT LIKE '%polycystic%'
)
AND (
  -- HGSOC GUARD: Block non-ovarian cancers that slip through via 'ovarian' keyword in mixed conditions.
  -- Audit: Feb 23 2026. 34 contaminated trials found across 2888. NCT03067181 (germ cell) confirmed bypassing.
  lower(coalesce(conditions,'')) NOT LIKE '%germ cell%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%testicular%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%childhood%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%embryonal%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%seminoma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%neuroblastoma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%wilms%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%pediatric cancer%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%leukemia%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%lymphoma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%myeloma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%sarcoma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%blastoma%'
)
AND (
  -- STATUS: Recruiting only
  lower(coalesce(status,'')) LIKE '%recruiting%'
  AND lower(coalesce(status,'')) NOT LIKE '%not_yet_recruiting%'
  AND lower(coalesce(status,'')) NOT LIKE '%active_not_recruiting%'
)
AND (
  -- COMPLETENESS: Must have core fields
  interventions_json IS NOT NULL AND interventions_json != '' AND interventions_json != '[]'
)
AND status NOT IN ('WITHDRAWN', 'TERMINATED', 'SUSPENDED');


-- ── VIEW: All active (RECRUITING + ACTIVE_NOT_RECRUITING) ────
DROP VIEW IF EXISTS v_discovery_all_active;
CREATE VIEW v_discovery_all_active AS
SELECT *,
  CASE
    WHEN upper(coalesce(status,'')) = 'RECRUITING' THEN 'Enrolling'
    WHEN upper(coalesce(status,'')) = 'ACTIVE_NOT_RECRUITING' THEN 'Not Enrolling'
    ELSE 'Other'
  END AS enrollment_label
FROM trials
WHERE (
  (
    lower(coalesce(conditions,'')) LIKE '%ovarian%'
    AND lower(coalesce(conditions,'')) NOT LIKE '%polycystic%'
    AND lower(coalesce(conditions,'')) NOT LIKE '%insufficiency%'
  )
  OR lower(coalesce(conditions,'')) LIKE '%fallopian%'
  OR lower(coalesce(conditions,'')) LIKE '%peritoneal%'
  OR lower(coalesce(title,'')) LIKE '%ovarian cancer%'
  OR lower(coalesce(title,'')) LIKE '%high grade serous%'
)
AND (
  lower(coalesce(conditions,'')) NOT LIKE '%infertility%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%endometrial%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%cervical%'
  AND lower(coalesce(title,'')) NOT LIKE '%polycystic%'
)
AND (
  -- HGSOC GUARD: Same exclusion as v_discovery_recruiting. Audit: Feb 23 2026.
  lower(coalesce(conditions,'')) NOT LIKE '%germ cell%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%testicular%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%childhood%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%embryonal%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%seminoma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%neuroblastoma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%wilms%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%pediatric cancer%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%leukemia%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%lymphoma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%myeloma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%sarcoma%'
  AND lower(coalesce(conditions,'')) NOT LIKE '%blastoma%'
)
AND (
  lower(coalesce(status,'')) LIKE '%recruiting%'
  OR lower(coalesce(status,'')) LIKE '%active%'
)
AND (
  interventions_json IS NOT NULL AND interventions_json != '' AND interventions_json != '[]'
)
AND status NOT IN ('WITHDRAWN', 'TERMINATED', 'SUSPENDED');


-- ── VIEW: DDR cross-cancer (eligible for Ayesha UI) ──────────
DROP VIEW IF EXISTS v_ddr_eligible;
CREATE VIEW v_ddr_eligible AS
SELECT *
FROM trials
WHERE (
  moa_tags LIKE '%ddr%'
  OR moa_tags LIKE '%parp_inhibitor%'
  OR moa_tags LIKE '%atr_inhibitor%'
  OR moa_tags LIKE '%wee1_inhibitor%'
)
AND (
  -- Must be recruitable
  lower(coalesce(status,'')) LIKE '%recruiting%'
  OR lower(coalesce(status,'')) LIKE '%active%'
)
AND (
  -- Must not hard-exclude ovarian
  lower(coalesce(inclusion_criteria,'')) LIKE '%solid tumor%'
  OR lower(coalesce(inclusion_criteria,'')) LIKE '%advanced cancer%'
  OR lower(coalesce(inclusion_criteria,'')) LIKE '%ovarian%'
  OR lower(coalesce(conditions,'')) LIKE '%ovarian%'
  OR lower(coalesce(conditions,'')) LIKE '%gynecologic%'
  -- fallback: if eligibility doesn't mention any specific cancer, allow
  OR (
    lower(coalesce(inclusion_criteria,'')) NOT LIKE '%breast%only%'
    AND lower(coalesce(inclusion_criteria,'')) NOT LIKE '%prostate%only%'
    AND lower(coalesce(inclusion_criteria,'')) NOT LIKE '%pancreatic%only%'
  )
)
AND status NOT IN ('WITHDRAWN', 'TERMINATED', 'SUSPENDED');
