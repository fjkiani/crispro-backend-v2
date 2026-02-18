
import asyncio
import json
import logging
from datetime import datetime, date
from api.services.resistance_prophet.spine import ResistanceDataSpine, SpineRegimenEntry, SpineCA125Entry, SpineImagingEntry, SpineProvenance
from api.services.resistance_prophet_service import ResistanceProphetService

# Setup Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("SpineVerifier")

# 1. User Verification Payload (Mars Rules High-Fidelity)
USER_PAYLOAD = {
  "patient_id": "P001",
  "regimen_history": [
    {
      "drug_names": ["carboplatin", "paclitaxel"],
      "start_date": "2024-01-15",
      "end_date": "2024-06-30",
      "cycles": 6,
      "provenance": {
        "source": "EHR",
        "recorded_at": "2024-07-01T12:00:00Z",
        "verified_by": "system"
      }
    }
  ],
  "ca125_series": [
    {
      "value": 520.0,
      "date": "2024-01-10",
      "assay_method": "Roche Elecsys (if known)",
      "provenance": {
        "source": "EHR",
        "recorded_at": "2024-01-10T18:00:00Z",
        "verified_by": "system"
      }
    },
    {
      "value": 310.0,
      "date": "2024-02-01",
      "assay_method": None,
      "provenance": { "source": "EHR", "recorded_at": "2024-02-01T18:00:00Z", "verified_by": "system" }
    },
     {
      "value": 150.0,
      "date": "2024-03-01",
      "assay_method": None,
      "provenance": { "source": "EHR", "recorded_at": "2024-03-01T18:00:00Z", "verified_by": "system" }
    }
  ],
  "imaging_history": [
    {
      "scan_date": "2024-03-05",
      "conclusion": "Partial Response",
      "report_text": None,
      "provenance": {
        "source": "EHR",
        "recorded_at": "2024-03-06T14:00:00Z",
        "verified_by": "system"
      }
    }
  ]
}

def clean_date(d_str):
    if not d_str: return None
    try:
        if "T" in d_str: return datetime.strptime(d_str.split("T")[0], "%Y-%m-%d").date()
        return datetime.strptime(d_str, "%Y-%m-%d").date()
    except:
        return None

def adapt_payload_to_spine(payload) -> ResistanceDataSpine:
    """
    Adapter: User JSON Schema -> ResistanceDataSpine
    """
    patient_id = payload.get("patient_id", "P001")
    
    # Map Regimens
    regimens = []
    for r in payload["regimen_history"]:
        entry = SpineRegimenEntry(
            drug_names=r["drug_names"],
            start_date=clean_date(r["start_date"]),
            end_date=clean_date(r["end_date"]),
            cycles=r.get("cycles"),
            provenance=SpineProvenance(**r["provenance"])
        )
        regimens.append(entry)

    # Map CA125
    ca125s = []
    for c in payload["ca125_series"]:
        entry = SpineCA125Entry(
            value=c["value"],
            date=clean_date(c["date"]),
            assay_method=c.get("assay_method"),
            provenance=SpineProvenance(**c["provenance"])
        )
        ca125s.append(entry)

    # Map Imaging
    imagings = []
    for i in payload["imaging_history"]:
        entry = SpineImagingEntry(
            scan_date=clean_date(i["scan_date"]),
            conclusion=i["conclusion"],
            report_text=i.get("report_text"),
            provenance=SpineProvenance(**i["provenance"])
        )
        imagings.append(entry)

    return ResistanceDataSpine(
        patient_id=patient_id,
        regimen_history=regimens,
        ca125_series=ca125s,
        imaging_history=imagings
    )

async def run_verification():
    print(">>> 1. Adapting User Payload to Spine...")
    spine = adapt_payload_to_spine(USER_PAYLOAD)
    print(f"Spine Created: {spine.model_dump_json(indent=2)}")
    
    print("\n>>> 2. Initializing ResistanceProphetService...")
    service = ResistanceProphetService()
    
    print("\n>>> 3. Running Prediction with Spine...")
    # Mock inputs usually required by heuristic engine, but we focus on timing context hydration check
    result = await service.predict_resistance(
        patient_id=spine.patient_id,
        disease_type="ovarian_cancer", # from clinicaltable
        current_sae_features={}, 
        baseline_sae_features={},
        treatment_history=[], # Legacy param, verified to be ignored/superseded if logic allows (or we pass empty)
        current_drug_class="parp_inhibitor",
        spine=spine, # <--- THE KEY
        return_object=False
    )
    
    print("\n>>> 4. Verification Result:")
    print(json.dumps(result, indent=2,  default=str))

if __name__ == "__main__":
    asyncio.run(run_verification())
