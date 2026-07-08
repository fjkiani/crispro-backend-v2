"""
Onboarding endpoints for the 3 CrisPRO personas: patient, hospital, pharma.

- POST /api/onboarding/patient — Ayesha (ovarian HGS locked server-side)
- POST /api/onboarding/hospital — hospital tumor-board persona
- POST /api/onboarding/pharma — Brenus / partner pharma persona
- GET  /api/onboarding/status — return all profile flags for the current user
- GET  /api/onboarding/pharma/profile — return the pharma profile for the current user

Profiles are persisted in a SQLite DB at data/onboarding_profiles.db, adjacent to
the existing feature-flag DB. Each POST is idempotent (upsert on user_id).
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..middleware.auth_middleware import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])

# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "onboarding_profiles.db"


def _get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db() -> None:
    conn = _get_db()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS patient_profiles (
                user_id TEXT PRIMARY KEY,
                full_name TEXT,
                disease TEXT DEFAULT 'ovarian_cancer_hgs',
                stage TEXT,
                ca125_value REAL,
                germline_status TEXT,
                treatment_line TEXT,
                location_state TEXT,
                location_city TEXT,
                tmb REAL,
                msi_status TEXT,
                hrd_score REAL,
                platinum_response TEXT,
                intake_level TEXT,
                created_at TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS hospital_profiles (
                user_id TEXT PRIMARY KEY,
                institution TEXT,
                npi_number TEXT,
                cancer_types_json TEXT,
                team_size INTEGER,
                research_interests TEXT,
                created_at TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS pharma_profiles (
                user_id TEXT PRIMARY KEY,
                company_name TEXT,
                user_role TEXT,
                therapeutic_area TEXT,
                asset_of_interest TEXT,
                use_case TEXT,
                created_at TEXT,
                updated_at TEXT
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


_init_db()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class PatientOnboardingIn(BaseModel):
    full_name: str
    stage: Optional[str] = None  # I / II / III / IV
    ca125_value: Optional[float] = None
    germline_status: Optional[str] = None  # brca1 / brca2 / wt / unknown
    treatment_line: Optional[str] = None  # first / second / etc.
    location_state: Optional[str] = None
    location_city: Optional[str] = None
    tmb: Optional[float] = None
    msi_status: Optional[str] = None
    hrd_score: Optional[float] = None
    platinum_response: Optional[str] = None


class HospitalOnboardingIn(BaseModel):
    institution: str
    npi_number: Optional[str] = None
    cancer_types: List[str] = Field(default_factory=list)
    team_size: Optional[int] = None
    research_interests: Optional[str] = None


class PharmaOnboardingIn(BaseModel):
    company_name: str
    user_role: Optional[str] = None  # BD / Medical / Commercial / Research
    therapeutic_area: Optional[str] = None
    asset_of_interest: Optional[str] = None
    use_case: Optional[str] = None


class OnboardingResponse(BaseModel):
    ok: bool
    persona: str
    redirect: str
    intake_level: Optional[str] = None
    profile: Dict[str, Any]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _compute_intake_level(payload: PatientOnboardingIn) -> str:
    """
    L0 = minimal (name only)
    L1 = disease + basic staging + CA-125
    L2 = full molecular (TMB / MSI / HRD / germline / platinum response)
    """
    if any(v is not None for v in (payload.tmb, payload.msi_status, payload.hrd_score)):
        return "L2"
    if payload.stage or payload.ca125_value is not None or payload.germline_status:
        return "L1"
    return "L0"


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    if "cancer_types_json" in d:
        try:
            d["cancer_types"] = json.loads(d.pop("cancer_types_json") or "[]")
        except Exception:
            d["cancer_types"] = []
    return d


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("/patient", response_model=OnboardingResponse)
async def onboard_patient(
    payload: PatientOnboardingIn,
    user=Depends(get_current_user),
):
    """
    Simplified ovarian-cancer patient onboarding.
    Disease is LOCKED to ovarian_cancer_hgs server-side, per approved plan.
    """
    user_id = user.get("user_id") or user.get("id") or user.get("sub")
    if not user_id:
        raise HTTPException(status_code=400, detail="Authenticated user has no id")

    intake_level = _compute_intake_level(payload)
    now = _now()

    conn = _get_db()
    try:
        conn.execute(
            """
            INSERT INTO patient_profiles (
                user_id, full_name, disease, stage, ca125_value, germline_status,
                treatment_line, location_state, location_city,
                tmb, msi_status, hrd_score, platinum_response,
                intake_level, created_at, updated_at
            )
            VALUES (?, ?, 'ovarian_cancer_hgs', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                full_name=excluded.full_name,
                disease='ovarian_cancer_hgs',
                stage=excluded.stage,
                ca125_value=excluded.ca125_value,
                germline_status=excluded.germline_status,
                treatment_line=excluded.treatment_line,
                location_state=excluded.location_state,
                location_city=excluded.location_city,
                tmb=excluded.tmb,
                msi_status=excluded.msi_status,
                hrd_score=excluded.hrd_score,
                platinum_response=excluded.platinum_response,
                intake_level=excluded.intake_level,
                updated_at=excluded.updated_at
            """,
            (
                user_id,
                payload.full_name,
                payload.stage,
                payload.ca125_value,
                payload.germline_status,
                payload.treatment_line,
                payload.location_state,
                payload.location_city,
                payload.tmb,
                payload.msi_status,
                payload.hrd_score,
                payload.platinum_response,
                intake_level,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM patient_profiles WHERE user_id=?", (user_id,)).fetchone()
    finally:
        conn.close()

    return OnboardingResponse(
        ok=True,
        persona="patient",
        redirect="/ayesha-trials",
        intake_level=intake_level,
        profile=_row_to_dict(row),
    )


@router.post("/hospital", response_model=OnboardingResponse)
async def onboard_hospital(
    payload: HospitalOnboardingIn,
    user=Depends(get_current_user),
):
    user_id = user.get("user_id") or user.get("id") or user.get("sub")
    if not user_id:
        raise HTTPException(status_code=400, detail="Authenticated user has no id")
    now = _now()

    conn = _get_db()
    try:
        conn.execute(
            """
            INSERT INTO hospital_profiles (
                user_id, institution, npi_number, cancer_types_json,
                team_size, research_interests, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                institution=excluded.institution,
                npi_number=excluded.npi_number,
                cancer_types_json=excluded.cancer_types_json,
                team_size=excluded.team_size,
                research_interests=excluded.research_interests,
                updated_at=excluded.updated_at
            """,
            (
                user_id,
                payload.institution,
                payload.npi_number,
                json.dumps(payload.cancer_types or []),
                payload.team_size,
                payload.research_interests,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM hospital_profiles WHERE user_id=?", (user_id,)).fetchone()
    finally:
        conn.close()

    return OnboardingResponse(
        ok=True,
        persona="hospital",
        redirect="/hospital/tumor-board",
        profile=_row_to_dict(row),
    )


@router.post("/pharma", response_model=OnboardingResponse)
async def onboard_pharma(
    payload: PharmaOnboardingIn,
    user=Depends(get_current_user),
):
    user_id = user.get("user_id") or user.get("id") or user.get("sub")
    if not user_id:
        raise HTTPException(status_code=400, detail="Authenticated user has no id")
    now = _now()

    conn = _get_db()
    try:
        conn.execute(
            """
            INSERT INTO pharma_profiles (
                user_id, company_name, user_role, therapeutic_area,
                asset_of_interest, use_case, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                company_name=excluded.company_name,
                user_role=excluded.user_role,
                therapeutic_area=excluded.therapeutic_area,
                asset_of_interest=excluded.asset_of_interest,
                use_case=excluded.use_case,
                updated_at=excluded.updated_at
            """,
            (
                user_id,
                payload.company_name,
                payload.user_role,
                payload.therapeutic_area,
                payload.asset_of_interest,
                payload.use_case,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM pharma_profiles WHERE user_id=?", (user_id,)).fetchone()
    finally:
        conn.close()

    return OnboardingResponse(
        ok=True,
        persona="pharma",
        redirect="/pharma/dashboard",
        profile=_row_to_dict(row),
    )


@router.get("/status")
async def onboarding_status(user=Depends(get_current_user)) -> Dict[str, Any]:
    user_id = user.get("user_id") or user.get("id") or user.get("sub")
    if not user_id:
        raise HTTPException(status_code=400, detail="Authenticated user has no id")

    conn = _get_db()
    try:
        p = conn.execute("SELECT * FROM patient_profiles WHERE user_id=?", (user_id,)).fetchone()
        h = conn.execute("SELECT * FROM hospital_profiles WHERE user_id=?", (user_id,)).fetchone()
        ph = conn.execute("SELECT * FROM pharma_profiles WHERE user_id=?", (user_id,)).fetchone()
    finally:
        conn.close()

    return {
        "user_id": user_id,
        "has_patient_profile": p is not None,
        "has_hospital_profile": h is not None,
        "has_pharma_profile": ph is not None,
        "patient_profile": _row_to_dict(p) if p else None,
        "hospital_profile": _row_to_dict(h) if h else None,
        "pharma_profile": _row_to_dict(ph) if ph else None,
    }


@router.get("/pharma/profile")
async def get_pharma_profile(user=Depends(get_current_user)) -> Dict[str, Any]:
    user_id = user.get("user_id") or user.get("id") or user.get("sub")
    conn = _get_db()
    try:
        row = conn.execute("SELECT * FROM pharma_profiles WHERE user_id=?", (user_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Pharma profile not found")
    return _row_to_dict(row)
