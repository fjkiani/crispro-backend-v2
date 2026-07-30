
import os
import sqlite3
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Any

logger = logging.getLogger(__name__)

# Path to the dedicated cache database — configurable via env var for Render Disk
CACHE_DB_PATH = Path(os.getenv("CACHE_DB_PATH", str(Path(__file__).parent.parent.parent / "data" / "cache.db")))

class PersistentCache:
    """
    Mars-Grade Persistent Cache backed by SQLite.
    Survives server restarts. Handles TTL auto-expiry.
    """
    
    def __init__(self):
        self.db_path = CACHE_DB_PATH
        self._init_db()
        self._prune_expired()

    def _get_connection(self) -> sqlite3.Connection:
        """Get a fresh connection to the cache DB."""
        # Ensure directory exists
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(str(self.db_path))

    def _init_db(self):
        """Initialize the cache table if it doesn't exist."""
        try:
            with self._get_connection() as conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS cache_store (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL,
                        expires_at TIMESTAMP NOT NULL
                    )
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_expires_at ON cache_store(expires_at)")
                conn.commit()
            logger.info(f"✅ PersistentCache initialized at {self.db_path}")
        except Exception as e:
            logger.error(f"❌ Failed to init PersistentCache: {e}")

    def _prune_expired(self):
        """Delete all expired entries."""
        try:
            with self._get_connection() as conn:
                conn.execute("DELETE FROM cache_store WHERE expires_at < ?", (datetime.utcnow(),))
                conn.commit()
        except Exception as e:
            logger.error(f"❌ Failed to prune cache: {e}")

    def get(self, key: str) -> Optional[Any]:
        """Retrieve a value if it exists and hasn't expired."""
        try:
            with self._get_connection() as conn:
                cursor = conn.execute(
                    "SELECT value, expires_at FROM cache_store WHERE key = ?", 
                    (key,)
                )
                row = cursor.fetchone()
                
                if not row:
                    return None
                
                value_json, expires_at_str = row
                
                # Check expiration (SQLite stores timestamps as strings often, depends on adapter)
                # We use datetime.utcnow() for storage, assuming standard ISO format or adapter handling
                expires_at = datetime.fromisoformat(expires_at_str) if isinstance(expires_at_str, str) else expires_at_str

                if datetime.utcnow() > expires_at:
                    # Lazy delete
                    conn.execute("DELETE FROM cache_store WHERE key = ?", (key,))
                    conn.commit()
                    return None
                
                return json.loads(value_json)
                
        except Exception as e:
            logger.warning(f"⚠️ PersistentCache fetch error for {key}: {e}")
            return None

    def set(self, key: str, value: Any, ttl_seconds: int = 900):
        """Store a value with a TTL (default 15 mins)."""
        try:
            expires_at = datetime.utcnow() + timedelta(seconds=ttl_seconds)
            value_json = json.dumps(value)
            
            with self._get_connection() as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO cache_store (key, value, expires_at)
                    VALUES (?, ?, ?)
                """, (key, value_json, expires_at))
                conn.commit()
                
        except Exception as e:
            logger.error(f"❌ PersistentCache write error for {key}: {e}")

# Global instance
persistent_cache = PersistentCache()
