import psycopg2

DSN = "postgresql://postgres:Ayeshaforlife1985!@db.xfhiwodulrbbtfcqneqt.supabase.co:5432/postgres"

sql_commands = """
-- Create trials table
CREATE TABLE IF NOT EXISTS public.trials (
    id TEXT PRIMARY KEY,
    title TEXT,
    status TEXT,
    phases TEXT,
    summary TEXT,
    conditions TEXT,
    interventions TEXT,
    source TEXT,
    inclusion_criteria TEXT,
    exclusion_criteria TEXT,
    inclusion_criteria_full TEXT,
    exclusion_criteria_full TEXT,
    primary_endpoint TEXT,
    interventions_json TEXT,
    locations_full_json TEXT,
    scraped_data_json TEXT,
    scraped_at TEXT,
    last_refreshed_at TEXT,
    moa_tags TEXT,
    moa_tag_version TEXT,
    moa_tag_ruleset_hash TEXT,
    moa_tag_source_fields TEXT,
    moa_tagged_at TEXT,
    enrollment_status_label TEXT,
    arm_investigational TEXT,
    arm_comparator TEXT,
    mechanism_class TEXT,
    trial_line_bucket TEXT,
    surface_antigen_target TEXT,
    phase_numeric INTEGER,
    hgsoc_relevance TEXT,
    tagged_by TEXT,
    tagged_at TEXT
);

-- Create clinical_trials table
CREATE TABLE IF NOT EXISTS public.clinical_trials (
    source_url TEXT PRIMARY KEY,
    nct_id TEXT,
    primary_id TEXT,
    title TEXT,
    status TEXT,
    phase TEXT,
    description_text TEXT,
    inclusion_criteria_text TEXT,
    exclusion_criteria_text TEXT,
    objectives_text TEXT,
    eligibility_text TEXT,
    raw_markdown TEXT,
    metadata_json TEXT,
    ai_summary TEXT DEFAULT NULL,
    pis_json TEXT DEFAULT NULL,
    orgs_json TEXT DEFAULT NULL,
    sites_json TEXT DEFAULT NULL
);

-- Create trials_fresh table
CREATE TABLE IF NOT EXISTS public.trials_fresh (
    id TEXT PRIMARY KEY,
    title TEXT,
    status TEXT,
    phases TEXT,
    summary TEXT,
    conditions TEXT,
    interventions TEXT,
    source TEXT,
    inclusion_criteria TEXT,
    exclusion_criteria TEXT,
    inclusion_criteria_full TEXT,
    exclusion_criteria_full TEXT,
    primary_endpoint TEXT,
    interventions_json TEXT,
    locations_full_json TEXT,
    scraped_data_json TEXT,
    scraped_at TEXT
);

-- Create cache_store table
CREATE TABLE IF NOT EXISTS public.cache_store (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    expires_at TIMESTAMP NOT NULL
);
"""

try:
    print("Connecting to Supabase PostgreSQL...")
    conn = psycopg2.connect(DSN)
    conn.autocommit = True
    cursor = conn.cursor()
    print("Executing table creation scripts...")
    cursor.execute(sql_commands)
    print("Tables created successfully!")
    conn.close()
except psycopg2.OperationalError as e:
    print(f"Connection failed: {e}")
    print("Trying IPv4 pooler connection string fallback...")
    try:
        DSN_POOLER = "postgresql://postgres.xfhiwodulrbbtfcqneqt:Ayeshaforlife1985!@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
        conn = psycopg2.connect(DSN_POOLER)
        conn.autocommit = True
        cursor = conn.cursor()
        print("Executing table creation scripts via Pooler...")
        cursor.execute(sql_commands)
        print("Tables created successfully via Pooler!")
        conn.close()
    except Exception as e2:
         print(f"Fallback connection failed: {e2}")
except Exception as e:
    print(f"Error: {e}")
