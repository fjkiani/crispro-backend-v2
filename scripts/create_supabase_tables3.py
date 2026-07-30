import psycopg2

# Supabase often uses the format aws-0-[region].pooler.supabase.com
# For a project matching xfhiwodulrbbtfcqneqt, let's try standard port 5432 and 6543
# with standard auth formats.
DSNs = [
    "postgresql://postgres:Ayeshaforlife1985!@db.xfhiwodulrbbtfcqneqt.supabase.co:5432/postgres",
    "postgresql://postgres:Ayeshaforlife1985!@db.xfhiwodulrbbtfcqneqt.supabase.co:6543/postgres",
    "postgresql://postgres.xfhiwodulrbbtfcqneqt:Ayeshaforlife1985!@aws-0-us-east-1.pooler.supabase.com:6543/postgres",
    "postgresql://postgres.xfhiwodulrbbtfcqneqt:Ayeshaforlife1985!@aws-0-us-west-1.pooler.supabase.com:6543/postgres",
    "postgresql://postgres.xfhiwodulrbbtfcqneqt:Ayeshaforlife1985!@aws-0-eu-central-1.pooler.supabase.com:6543/postgres",
]

sql_commands = """
-- Create cache_store table
CREATE TABLE IF NOT EXISTS public.cache_store (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    expires_at TIMESTAMP NOT NULL
);
"""

success = False
for dsn in DSNs:
    try:
        print(f"Trying: {dsn.split('@')[1]}")
        conn = psycopg2.connect(dsn, connect_timeout=5)
        conn.autocommit = True
        cursor = conn.cursor()
        print("Connected! Executing test script...")
        cursor.execute(sql_commands)
        print("Success!")
        conn.close()
        success = True
        
        # Save the working DSN to a file
        with open("/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/oncology-backend-minimal/scripts/working_dsn.txt", "w") as f:
            f.write(dsn)
            
        break
    except Exception as e:
        print(f"Failed: {str(e).strip()}")
