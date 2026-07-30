#!/usr/bin/env python3
"""
Seed AK (Ayesha K.) user account in Supabase.

Usage:
    python scripts/seed_ak_user.py

Requires env vars:
    SUPABASE_URL
    SUPABASE_SERVICE_ROLE_KEY   (service role key — bypasses RLS)

This script is idempotent — safe to run multiple times.
It creates the Supabase Auth user and the user_profiles row.
"""
import os
import sys
import asyncio
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

# ── AK's profile ─────────────────────────────────────────────────────────────
AK_EMAIL = "ak@ak.com"
AK_PASSWORD = os.getenv("AK_SEED_PASSWORD", "CrisPRO-AK-2025!")  # Override via env
AK_PROFILE = {
    "full_name": "Ayesha K.",
    "role": "patient",
    "tier": "free",
    "institution": "CrisPRO Demo",
}
# ─────────────────────────────────────────────────────────────────────────────


def get_supabase_admin():
    """Get Supabase admin client using service role key."""
    try:
        from supabase import create_client
    except ImportError:
        logger.error("supabase package not installed. Run: pip install supabase")
        sys.exit(1)

    url = os.getenv("SUPABASE_URL")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

    if not url or not service_key:
        logger.error("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set.")
        sys.exit(1)

    return create_client(url, service_key)


async def seed():
    from dotenv import load_dotenv
    load_dotenv()

    client = get_supabase_admin()

    # ── Step 1: Create Supabase Auth user ────────────────────────────────────
    logger.info(f"Creating Supabase Auth user: {AK_EMAIL}")
    try:
        resp = client.auth.admin.create_user({
            "email": AK_EMAIL,
            "password": AK_PASSWORD,
            "email_confirm": True,  # Skip email confirmation
            "user_metadata": AK_PROFILE,
        })
        user_id = resp.user.id
        logger.info(f"✅ Auth user created: {user_id}")
    except Exception as e:
        err_str = str(e).lower()
        if "already registered" in err_str or "already exists" in err_str or "duplicate" in err_str:
            logger.info("ℹ️  Auth user already exists — fetching existing user ID")
            # List users and find AK
            users = client.auth.admin.list_users()
            ak_user = next((u for u in users if u.email == AK_EMAIL), None)
            if not ak_user:
                logger.error(f"Could not find existing user {AK_EMAIL}")
                sys.exit(1)
            user_id = ak_user.id
            logger.info(f"✅ Found existing auth user: {user_id}")
        else:
            logger.error(f"Failed to create auth user: {e}")
            sys.exit(1)

    # ── Step 2: Upsert user_profiles row ─────────────────────────────────────
    logger.info(f"Upserting user_profiles row for {user_id}")
    try:
        profile_data = {
            "id": user_id,
            "email": AK_EMAIL,
            "full_name": AK_PROFILE["full_name"],
            "role": AK_PROFILE["role"],
            "tier": AK_PROFILE["tier"],
            "institution": AK_PROFILE["institution"],
        }
        client.table("user_profiles").upsert(profile_data, on_conflict="id").execute()
        logger.info("✅ user_profiles row upserted")
    except Exception as e:
        logger.error(f"Failed to upsert user_profiles: {e}")
        sys.exit(1)

    # ── Step 3: Upsert user_quotas row ───────────────────────────────────────
    logger.info(f"Upserting user_quotas row for {user_id}")
    try:
        quota_data = {
            "user_id": user_id,
            "tier": "free",
            "variant_analyses_limit": 100,
            "variant_analyses_used": 0,
            "drug_queries_limit": 50,
            "drug_queries_used": 0,
            "food_queries_limit": 30,
            "food_queries_used": 0,
            "clinical_trials_limit": 100,
            "clinical_trials_used": 0,
        }
        client.table("user_quotas").upsert(quota_data, on_conflict="user_id").execute()
        logger.info("✅ user_quotas row upserted")
    except Exception as e:
        logger.warning(f"user_quotas upsert failed (table may not exist yet): {e}")

    logger.info("")
    logger.info("═══════════════════════════════════════════════════")
    logger.info("✅  AK seed complete")
    logger.info(f"   Email:    {AK_EMAIL}")
    logger.info(f"   Password: {AK_PASSWORD}")
    logger.info(f"   User ID:  {user_id}")
    logger.info(f"   Role:     {AK_PROFILE['role']}")
    logger.info("═══════════════════════════════════════════════════")
    logger.info("")
    logger.info("Next steps:")
    logger.info("  1. Set AK_SEED_PASSWORD env var before running in production")
    logger.info("  2. Share credentials with AK securely")
    logger.info("  3. AK can change password via Supabase Auth or the app")


if __name__ == "__main__":
    asyncio.run(seed())
