import os
import zipfile
from supabase import create_client, Client

SUPABASE_URL = os.environ.get("VITE_SUPABASE_URL", "https://xfhiwodulrbbtfcqneqt.supabase.co")
# User provided key via chat
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InhmaGl3b2R1bHJiYnRmY3FuZXF0Iiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc1NTgyMjE4OCwiZXhwIjoyMDcxMzk4MTg4fQ.Xmq8nkygA2veMIrH2874qvIjxHnm-P-jxoo4iAZ_Bvg"

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

def ensure_bucket(bucket_name):
    # Try to get bucket, if error or none, create it
    try:
        supabase.storage.get_bucket(bucket_name)
        print(f"Bucket {bucket_name} already exists.")
    except Exception:
        print(f"Creating bucket: {bucket_name}...")
        supabase.storage.create_bucket(bucket_name)

def zip_directory(folder_path, zip_path):
    print(f"Zipping {folder_path} -> {zip_path}")
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, _, files in os.walk(folder_path):
            for file in files:
                file_path = os.path.join(root, file)
                # Keep directory structure inside zip relative to the folder
                arcname = os.path.relpath(file_path, folder_path)
                zipf.write(file_path, arcname)

def upload_file(bucket_name, file_path, object_name):
    print(f"Uploading {file_path} to {bucket_name}/{object_name}...")
    with open(file_path, 'rb') as f:
        try:
            supabase.storage.from_(bucket_name).upload(object_name, f)
            print("Upload complete!")
        except Exception as e:
            if "Duplicate" in str(e):
                print("File already exists in storage. Skipping.")
            else:
                print(f"Upload failed: {e}")

if __name__ == "__main__":
    ensure_bucket("ml-models")
    ensure_bucket("external-datasets")
    
    # 1. Zip and Upload Embedding Models
    models_dir = "/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/oncology-backend/embedding_models"
    models_zip = "/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/embedding_models_backup.zip"
    if os.path.exists(models_dir):
        zip_directory(models_dir, models_zip)
        upload_file("ml-models", models_zip, "embedding_models_backup.zip")
    else:
        print(f"Models directory not found: {models_dir}")
        
    # 2. Zip and Upload Britoc / TCGA
    britoc_dir = "/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/oncology-backend-minimal/data/britoc"
    external_dir = "/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/oncology-backend-minimal/data/external"
    
    datasets_zip = "/Users/fahadkiani/Desktop/development/crispr-assistant-main/oncology-coPilot/raw_datasets_backup.zip"
    
    print(f"Zipping datasets...")
    if os.path.exists(britoc_dir) or os.path.exists(external_dir):
        with zipfile.ZipFile(datasets_zip, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as zipf:
            if os.path.exists(britoc_dir):
                for root, _, files in os.walk(britoc_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        arcname = os.path.relpath(file_path, britoc_dir)
                        # Put in a subfolder inside the zip
                        zipf.write(file_path, os.path.join("britoc", arcname))
            if os.path.exists(external_dir):
                for root, _, files in os.walk(external_dir):
                    for file in files:
                        file_path = os.path.join(root, file)
                        arcname = os.path.relpath(file_path, external_dir)
                        zipf.write(file_path, os.path.join("external", arcname))
        
        upload_file("external-datasets", datasets_zip, "raw_datasets_backup.zip")
    else:
        print("Data directories not found.")
