-- ============================================================
-- PLCO Extended Schema — Run AFTER 001_create_plco_schema.sql
-- Adds: plco_patients_enriched + plco_tcga_mutation_reference
-- Project: xfhiwodulrbbtfcqneqt
-- ============================================================

-- ── Table: plco_patients_enriched ─────────────────────────────────────────────
-- Extended version of plco_patients with decoded labels + computed kinetics.
-- Produced by Hex Agent, loaded by Zo ETL.
CREATE TABLE IF NOT EXISTS plco_patients_enriched (
    plco_id TEXT PRIMARY KEY,

    -- Decoded label columns
    arm_label          TEXT,   -- 'intervention_screening' | 'usual_care'
    histtype_label     TEXT,   -- 'serous_HGSOC' | 'mucinous' | 'clear_cell' | ...
    stage_label        TEXT,   -- 'I' | 'II' | 'IIIC' | 'IV' | 'unknown'
    grade_label        TEXT,   -- 'low' | 'intermediate' | 'high' | 'unknown'
    race_label         TEXT,
    trt_label          TEXT,   -- 'surgery_chemo' | 'surgery_only' | ...

    -- CA-125 kinetics (Layer 4 signal)
    ca125_peak          REAL,   -- max CA-125 across all timepoints (U/mL)
    ca125_baseline      REAL,   -- first measurement (timepoint 0)
    ca125_rise_delta    REAL,   -- peak - baseline
    ca125_velocity      REAL,   -- avg rise per timepoint
    ca125_ever_abnormal SMALLINT, -- 1 if any screening result flagged abnormal

    -- TVU screening
    tvu_ever_abnormal  SMALLINT,
    dual_abnormal      SMALLINT, -- both CA-125 AND TVU abnormal

    -- Risk bucket (prototype threshold)
    ca125_risk_bucket  TEXT,   -- 'high' | 'intermediate' | 'low'

    -- Survival endpoints
    os_days            INTEGER,
    os_event           SMALLINT,  -- 1=died, 0=censored
    time_to_dx_days    REAL,      -- days from enrollment to cancer diagnosis

    -- Subpopulation flags
    is_cancer_case     SMALLINT,
    is_gwas_eligible   SMALLINT,  -- in_TGWAS_population == 1 (56,902 women)
    has_biospecimen    SMALLINT,  -- any biopolink > 0
    is_hgsoc           SMALLINT,  -- serous grade 3
    is_screening_arm   SMALLINT,

    -- Pass-through core fields (denormalized for convenience)
    ovar_cancer        SMALLINT,
    ovar_stage         REAL,
    ovar_grade         REAL,
    ovar_histtype      REAL,
    age                SMALLINT,
    arm                SMALLINT,
    in_tgwas_population SMALLINT,

    loaded_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_enriched_cancer    ON plco_patients_enriched(is_cancer_case);
CREATE INDEX IF NOT EXISTS idx_enriched_histtype  ON plco_patients_enriched(histtype_label);
CREATE INDEX IF NOT EXISTS idx_enriched_hgsoc     ON plco_patients_enriched(is_hgsoc);
CREATE INDEX IF NOT EXISTS idx_enriched_gwas      ON plco_patients_enriched(is_gwas_eligible);
CREATE INDEX IF NOT EXISTS idx_enriched_delta     ON plco_patients_enriched(ca125_rise_delta);
CREATE INDEX IF NOT EXISTS idx_enriched_bucket    ON plco_patients_enriched(ca125_risk_bucket);


-- ── Table: plco_tcga_mutation_reference ───────────────────────────────────────
-- Mutation frequencies from TCGA via cBioPortal, keyed by histological subtype.
-- Produced by Hex Agent. Bridge column: histtype_label.
CREATE TABLE IF NOT EXISTS plco_tcga_mutation_reference (
    id             BIGSERIAL PRIMARY KEY,
    histtype_label TEXT NOT NULL,  -- matches plco_patients_enriched.histtype_label
    gene           TEXT NOT NULL,  -- Hugo symbol (TP53, BRCA1, KRAS, etc.)
    mutation_freq  REAL NOT NULL,  -- fraction 0.0–1.0
    n_samples      INTEGER,        -- TCGA sample count
    source         TEXT,           -- 'ov_tcga_pub' | 'ov_tcga' | 'literature'
    alteration_type TEXT,          -- 'mutation' | 'amplification' | 'deletion'
    notes          TEXT,
    created_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(histtype_label, gene)
);

CREATE INDEX IF NOT EXISTS idx_mutation_ref_histtype ON plco_tcga_mutation_reference(histtype_label);
CREATE INDEX IF NOT EXISTS idx_mutation_ref_gene     ON plco_tcga_mutation_reference(gene);
CREATE INDEX IF NOT EXISTS idx_mutation_ref_freq     ON plco_tcga_mutation_reference(mutation_freq DESC);


-- ── View: plco_patient_mutation_profile ───────────────────────────────────────
-- The correlation view: joins PLCO patients with their probabilistic mutation profile.
-- Used by backend API for patient-level mutation probability queries.
CREATE OR REPLACE VIEW plco_patient_mutation_profile AS
SELECT
    p.plco_id,
    p.histtype_label,
    p.stage_label,
    p.grade_label,
    p.is_cancer_case,
    p.is_hgsoc,
    p.ca125_rise_delta,
    p.ca125_peak,
    p.ca125_risk_bucket,
    p.os_days,
    m.gene,
    m.mutation_freq,
    m.alteration_type,
    m.source AS tcga_source,
    -- Adjusted probability (grade-weighted)
    ROUND(CAST(
        m.mutation_freq * CASE
            WHEN p.grade_label = 'high'         THEN 1.15
            WHEN p.is_hgsoc = 1                 THEN 1.10
            WHEN p.grade_label = 'intermediate' THEN 1.00
            ELSE 0.85
        END
    AS NUMERIC), 4) AS adjusted_mutation_prob
FROM plco_patients_enriched p
JOIN plco_tcga_mutation_reference m ON p.histtype_label = m.histtype_label;

-- Example query: "What's this patient's TP53 probability?"
-- SELECT * FROM plco_patient_mutation_profile WHERE plco_id = 'P001' AND gene = 'TP53';
