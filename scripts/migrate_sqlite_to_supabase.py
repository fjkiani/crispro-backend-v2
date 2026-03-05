import sqlite3
import pandas as pd
from supabase import create_client, Client
import json
import os

URL = "https://xfhiwodulrbbtfcqneqt.supabase.co"
KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InhmaGl3b2R1bHJiYnRmY3FuZXF0Iiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc2NzkzNjg5OSwiZXhwIjoyMDgzNTEyODk5fQ.-qI3gDL55Ir1snsyLinBeQ01Ch0SL9b5uzDxkIH1C40"

supabase: Client = create_client(URL, KEY)

def migrate_table(db_path, table_name):
    if not os.path.exists(db_path):
        print(f"Database {db_path} not found.")
        return

    print(f"Migrating table: {table_name}")
    conn = sqlite3.connect(db_path)
    
    df = pd.read_sql_query(f"SELECT * FROM {table_name}", conn)
    records = df.to_dict(orient="records")
    
    # Replace nan with None
    for record in records:
        for k, v in record.items():
            if pd.isna(v):
                record[k] = None
    
    chunk_size = 500
    total = len(records)
    
    print(f"Found {total} records. Uploading in chunks of {chunk_size}...")
    for i in range(0, total, chunk_size):
        chunk = records[i:i + chunk_size]
        try:
            res = supabase.table(table_name).upsert(chunk).execute()
            print(f"Inserted {min(i + chunk_size, total)} / {total}")
        except Exception as e:
            if "relation" in str(e) and "does not exist" in str(e):
                print(f"ERROR: Table {table_name} does not exist in Supabase! You must create the table first using the SQL Editor.")
                return False
            else:
                print(f"Failed to insert chunk at index {i}: {e}")
                return False
    return True

if __name__ == "__main__":
    db_path = "/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/oncology-backend-minimal/data/clinical_trials.db"
    cache_path = "/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/oncology-backend-minimal/data/cache.db"
    
    success = True
    success = success and migrate_table(db_path, "trials")
    success = success and migrate_table(db_path, "clinical_trials")
    success = success and migrate_table(db_path, "trials_fresh")
    success = success and migrate_table(cache_path, "cache_store")
    
    if success:
        print("Migration of structured data complete.")
    else:
        print("\nMigration failed. It is highly likely the tables have not been created in Supabase yet.")
        print("Please run the SQL commands in create_tables.sql in the Supabase SQL Editor.")
