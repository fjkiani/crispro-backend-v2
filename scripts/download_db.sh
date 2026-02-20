#!/usr/bin/env bash
# =============================================================================
# download_db.sh — Fetch clinical_trials.db on Render cold start
#
# Usage: Set TRIALS_DB_URL in Render env vars to a direct download link
#        e.g. an S3 pre-signed URL or Dropbox/Google Drive direct link.
#
# Set SQLITE_DB_PATH in Render env vars to override where the DB is mounted.
# Default: <project_root>/data/clinical_trials.db
#
# In Render: Start Command = bash scripts/download_db.sh && uvicorn api.main:app ...
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
DATA_DIR="$PROJECT_ROOT/data"
DB_FILE="${SQLITE_DB_PATH:-$DATA_DIR/clinical_trials.db}"

mkdir -p "$(dirname "$DB_FILE")"

# If DB already exists and is non-empty, skip download
if [ -f "$DB_FILE" ] && [ -s "$DB_FILE" ]; then
    SIZE=$(wc -c < "$DB_FILE")
    echo "✅ clinical_trials.db already present (${SIZE} bytes) — skipping download"
    exit 0
fi

# Download if URL is provided
TRIALS_DB_URL="${TRIALS_DB_URL:-}"
if [ -z "$TRIALS_DB_URL" ]; then
    echo "⚠️  TRIALS_DB_URL not set — skipping DB download"
    echo "    Trial features will fall back to empty response."
    echo "    To enable: set TRIALS_DB_URL=<direct-download-url> in Render env vars"
    exit 0
fi

echo "⬇️  Downloading clinical_trials.db from TRIALS_DB_URL..."
curl -fsSL --retry 3 --retry-delay 5 -o "$DB_FILE" "$TRIALS_DB_URL"

SIZE=$(wc -c < "$DB_FILE" 2>/dev/null || echo 0)
if [ "$SIZE" -lt 1000 ]; then
    echo "❌ Download failed or file too small (${SIZE} bytes) — removing"
    rm -f "$DB_FILE"
    exit 0
fi

echo "✅ clinical_trials.db downloaded (${SIZE} bytes) to $DB_FILE"
