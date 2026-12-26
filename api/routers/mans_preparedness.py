"""MANS / MBD4 preparedness receipts — fail-closed manifest gate."""
from __future__ import annotations

from fastapi import APIRouter

from api.services.mans_preparedness_receipts import (
    ReceiptIntegrityError,
    build_preparedness_payload,
)

router = APIRouter(tags=["mans-preparedness"])


@router.get("/api/v1/patients/{patient_id}/mans-preparedness")
async def get_mans_preparedness(patient_id: str):
    """Unified MANS preparedness bundle (receipt-backed; patient_id reserved for future scoping)."""
    try:
        payload = build_preparedness_payload()
    except ReceiptIntegrityError:
        raise
    payload["patient_id"] = patient_id
    return payload