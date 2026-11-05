-- ============================================================
-- PLCO Ovarian Cancer Research Schema
-- Project: kbxxzeburywutkwgccio (Supabase)
-- Created: 2026-02-27
-- Run this in Supabase SQL Editor to create tables.
-- ============================================================

-- ── Enable UUID extension (if not already) ─────────────────
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ────────────────────────────────────────────────────────────
-- Table 1: plco_patients
-- Core patient record: demographics + cancer outcome + survival
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS plco_patients (
    plco_id                  TEXT PRIMARY KEY,
    arm                      SMALLINT,         -- 1=intervention/screening, 2=usual care
    age                      SMALLINT,
    agelevel                 SMALLINT,         -- age category
    race7                    SMALLINT,
    sex                      SMALLINT,
    center                   SMALLINT,
    rndyear                  SMALLINT,         -- randomization year

    -- Cancer outcome (primary labels)
    ovar_cancer              SMALLINT NOT NULL DEFAULT 0,  -- 1=cancer diagnosed
    ovar_stage               REAL,             -- AJCC stage (numeric)
    ovar_stage_7e            REAL,             -- 7th edition
    ovar_grade               REAL,             -- 1=low, 3=high
    ovar_histtype            REAL,             -- histological type code
    ovar_topography          TEXT,             -- ICD-O topography code
    ovar_morphology          REAL,
    ovar_cancer_diagdays     REAL,             -- days to diagnosis from enrollment
    ovar_cancer_first        REAL,             -- first cancer flag

    -- Treatment
    ovar_curative_surg       REAL,             -- curative surgery performed
    ovar_curative_chemo      REAL,             -- curative chemo given
    ovar_primary_trt         SMALLINT,         -- primary treatment code

    -- Exit (ovarian cancer follow-up)
    ovar_exitstat            SMALLINT,
    ovar_exitage             SMALLINT,
    ovar_exitdays            INTEGER,

    -- Mortality
    is_dead                  SMALLINT,
    mortality_exitdays       INTEGER,
    mortality_exitstat       SMALLINT,
    d_cause_of_death         REAL,
    d_seer_death             REAL,
    d_dthovar                SMALLINT,         -- death from ovarian cancer flag

    -- Genomics / study flags
    in_tgwas_population      SMALLINT,         -- linked to GWAS data
    ovary_trial_flag         SMALLINT,
    dual                     SMALLINT,
    build_cancers            SMALLINT,
    build_incidence_cutoff   INTEGER,

    -- ETL metadata
    loaded_at                TIMESTAMPTZ DEFAULT NOW(),
    updated_at               TIMESTAMPTZ DEFAULT NOW()
);

-- Index for fast cancer-positive queries
CREATE INDEX IF NOT EXISTS idx_plco_patients_cancer
    ON plco_patients(ovar_cancer);
CREATE INDEX IF NOT EXISTS idx_plco_patients_stage
    ON plco_patients(ovar_stage);
CREATE INDEX IF NOT EXISTS idx_plco_patients_arm
    ON plco_patients(arm);
CREATE INDEX IF NOT EXISTS idx_plco_patients_tgwas
    ON plco_patients(in_tgwas_population);


-- ────────────────────────────────────────────────────────────
-- Table 2: plco_ca125_series
-- Longitudinal CA-125 measurements — normalized (1 row per timepoint)
-- 78K patients × 6 timepoints = ~468K rows
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS plco_ca125_series (
    id               BIGSERIAL PRIMARY KEY,
    plco_id          TEXT NOT NULL REFERENCES plco_patients(plco_id) ON DELETE CASCADE,
    timepoint        SMALLINT NOT NULL,        -- 0 through 5

    ca125_level      REAL,                     -- CA-125 level in U/mL
    ca125ii_level    REAL,                     -- CA-125 II assay (ELISA)
    ca125_result     REAL,                     -- screening result code (0=normal, 1=abnormal)
    ca125_src        REAL,                     -- source of measurement
    ca125_days       REAL,                     -- days from enrollment to measurement

    UNIQUE(plco_id, timepoint)
);

CREATE INDEX IF NOT EXISTS idx_ca125_plco_id  ON plco_ca125_series(plco_id);
CREATE INDEX IF NOT EXISTS idx_ca125_timepoint ON plco_ca125_series(timepoint);
CREATE INDEX IF NOT EXISTS idx_ca125_level    ON plco_ca125_series(ca125_level);
CREATE INDEX IF NOT EXISTS idx_ca125_abnormal
    ON plco_ca125_series(plco_id) WHERE ca125_result = 1;


-- ────────────────────────────────────────────────────────────
-- Table 3: plco_tvu_series
-- Transvaginal ultrasound screening results — normalized
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS plco_tvu_series (
    id             BIGSERIAL PRIMARY KEY,
    plco_id        TEXT NOT NULL REFERENCES plco_patients(plco_id) ON DELETE CASCADE,
    timepoint      SMALLINT NOT NULL,

    tvu_result     REAL,                       -- 0=normal, 1=abnormal
    tvu_days       REAL,                       -- days from enrollment

    UNIQUE(plco_id, timepoint)
);

CREATE INDEX IF NOT EXISTS idx_tvu_plco_id   ON plco_tvu_series(plco_id);
CREATE INDEX IF NOT EXISTS idx_tvu_abnormal
    ON plco_tvu_series(plco_id) WHERE tvu_result = 1;


-- ────────────────────────────────────────────────────────────
-- Table 4: plco_covariates
-- Demographics, risk factors, comorbidities
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS plco_covariates (
    plco_id            TEXT PRIMARY KEY REFERENCES plco_patients(plco_id) ON DELETE CASCADE,

    -- Body metrics
    bmi_curr           REAL,
    bmi_20             REAL,
    bmi_50             REAL,
    weight_f           REAL,
    height_f           REAL,

    -- Reproductive history
    post_menopausal    REAL,
    fmenstr            REAL,                   -- age at first menstruation
    lmenstr            REAL,                   -- age at last menstruation
    menstrs_stat_type  REAL,
    preg_f             REAL,
    livec              REAL,
    prega              REAL,

    -- Smoking
    pack_years         REAL,
    cig_stat           REAL,
    cig_years          REAL,
    cig_stop           REAL,

    -- Family history (oncology core)
    fh_cancer          REAL,
    ovarsumm_fh        REAL,                   -- 1st-degree relative with ovarian CA
    ovarsumm_fh_cnt    REAL,
    breast_fh          REAL,
    breast_fh_cnt      REAL,

    -- Gynecologic history
    endometriosis      REAL,
    benign_ovcyst      REAL,
    uterine_fib        REAL,
    tubal              REAL,
    tuballig           REAL,

    -- Hormone use
    bcontr_f           REAL,                   -- oral contraceptive use
    bcontrt            REAL,                   -- duration of oral contraceptive use
    horm_f             REAL,                   -- HRT
    horm_stat          REAL,
    curhorm            REAL,

    -- Comorbidities
    hyperten_f         REAL,
    diabetes_f         REAL,
    hearta_f           REAL,
    stroke_f           REAL,

    -- CA-125 history
    ca125_history      REAL,
    ca125_prot         REAL,

    -- Sociodemographic
    educat             REAL,
    marital            REAL,
    hispanic_f         REAL,
    asppd              REAL,
    ibuppd             REAL
);

CREATE INDEX IF NOT EXISTS idx_covariates_fh
    ON plco_covariates(ovarsumm_fh);
CREATE INDEX IF NOT EXISTS idx_covariates_bmi
    ON plco_covariates(bmi_curr);


-- ────────────────────────────────────────────────────────────
-- Materialized View: plco_cancer_positive_with_kinetics
-- Pre-joined view for CA-125 kinetics analysis on cancer cases
-- Used by backend API + frontend benchmarks
-- ────────────────────────────────────────────────────────────
CREATE MATERIALIZED VIEW IF NOT EXISTS plco_cancer_kinetics AS
SELECT
    p.plco_id,
    p.ovar_cancer,
    p.ovar_stage,
    p.ovar_grade,
    p.ovar_histtype,
    p.ovar_cancer_diagdays,
    p.ovar_curative_surg,
    p.ovar_curative_chemo,
    p.is_dead,
    p.mortality_exitdays,
    p.arm,
    -- CA-125 kinetics computed columns
    s0.ca125_level AS ca125_t0,
    s1.ca125_level AS ca125_t1,
    s2.ca125_level AS ca125_t2,
    s3.ca125_level AS ca125_t3,
    s4.ca125_level AS ca125_t4,
    s5.ca125_level AS ca125_t5,
    s0.ca125_days  AS ca125_days0,
    s1.ca125_days  AS ca125_days1,
    s2.ca125_days  AS ca125_days2,
    -- Rise delta (Layer 4 kinetics signal)
    GREATEST(s0.ca125_level, s1.ca125_level, s2.ca125_level,
             s3.ca125_level, s4.ca125_level, s5.ca125_level)
    - LEAST(s0.ca125_level, s1.ca125_level, s2.ca125_level,
            s3.ca125_level, s4.ca125_level, s5.ca125_level) AS ca125_rise_delta,
    -- Max CA-125 over screening period
    GREATEST(s0.ca125_level, s1.ca125_level, s2.ca125_level,
             s3.ca125_level, s4.ca125_level, s5.ca125_level) AS ca125_peak,
    -- Covariates
    c.bmi_curr,
    c.post_menopausal,
    c.ovarsumm_fh,
    c.pack_years,
    c.endometriosis,
    c.in_tgwas_population
FROM plco_patients p
LEFT JOIN plco_ca125_series s0 ON p.plco_id = s0.plco_id AND s0.timepoint = 0
LEFT JOIN plco_ca125_series s1 ON p.plco_id = s1.plco_id AND s1.timepoint = 1
LEFT JOIN plco_ca125_series s2 ON p.plco_id = s2.plco_id AND s2.timepoint = 2
LEFT JOIN plco_ca125_series s3 ON p.plco_id = s3.plco_id AND s3.timepoint = 3
LEFT JOIN plco_ca125_series s4 ON p.plco_id = s4.plco_id AND s4.timepoint = 4
LEFT JOIN plco_ca125_series s5 ON p.plco_id = s5.plco_id AND s5.timepoint = 5
LEFT JOIN plco_covariates c    ON p.plco_id = c.plco_id;

CREATE INDEX ON plco_cancer_kinetics(ovar_cancer);
CREATE INDEX ON plco_cancer_kinetics(ca125_rise_delta);

-- Refresh command (run after ETL):
-- REFRESH MATERIALIZED VIEW plco_cancer_kinetics;


-- ────────────────────────────────────────────────────────────
-- RLS: Row Level Security
-- Service role bypasses RLS automatically.
-- Anon/authenticated users get read-only access.
-- ────────────────────────────────────────────────────────────
ALTER TABLE plco_patients   ENABLE ROW LEVEL SECURITY;
ALTER TABLE plco_ca125_series ENABLE ROW LEVEL SECURITY;
ALTER TABLE plco_tvu_series ENABLE ROW LEVEL SECURITY;
ALTER TABLE plco_covariates ENABLE ROW LEVEL SECURITY;

-- Read-only policy for authenticated clients (frontend)
CREATE POLICY "plco_read_authenticated" ON plco_patients
    FOR SELECT USING (auth.role() IN ('authenticated', 'service_role'));

CREATE POLICY "plco_ca125_read_authenticated" ON plco_ca125_series
    FOR SELECT USING (auth.role() IN ('authenticated', 'service_role'));

CREATE POLICY "plco_tvu_read_authenticated" ON plco_tvu_series
    FOR SELECT USING (auth.role() IN ('authenticated', 'service_role'));

CREATE POLICY "plco_covariates_read_authenticated" ON plco_covariates
    FOR SELECT USING (auth.role() IN ('authenticated', 'service_role'));
