
import pytest
from httpx import AsyncClient
from main import app

@pytest.mark.asyncio
async def test_inference_as_weapon():
    """
    Test that MBD4 germline + No Tumor Context triggers the Resistance Playbook via inference.
    """
    async with AsyncClient(app=app, base_url="http://test") as ac:
        # Payload representing Ayesha Scenario:
        # Germline MBD4 Present, but Somatic Mutations Empty (no biopsy).
        payload = {
            "disease": "ovarian_cancer",
            "tumor_context": {
                "somatic_mutations": [],  # Empty!
                "germline_variants": [
                    {"gene": "MBD4", "variant": "Loss", "classification": "Pathogenic"}
                ],
                "biomarkers": {
                    "p53_status": "MUTANT_TYPE" # Inferred HGSOC
                }
            },
            "treatment_history": {
                "prior_therapies": ["platinum", "taxane"],
                "current_line": 1
            }
        }
        
        response = await ac.post("/api/care/resistance_playbook_v2", json=payload)
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify MBD4 was detected and used
        provenance = data.get("provenance", {})
        detected_genes = provenance.get("detected_genes", [])
        assert "MBD4" in detected_genes
        assert "TP53" in detected_genes # From biomarker inference
        
        # Verify MBD4 triggered specific recommendations
        next_line = data.get("next_line_switches", [])
        
        # Check for Olaparib (Priority 1 for MBD4)
        olaparib = next((x for x in next_line if x["drug"] == "olaparib"), None)
        assert olaparib is not None
        assert "MBD4" in olaparib["rationale"]
        
        # Check for ATR/WEE1 (Priority 2 for MBD4)
        ceralasertib = next((x for x in next_line if x["drug"] == "ceralasertib"), None)
        assert ceralasertib is not None
        assert "Replication stress" in ceralasertib["rationale"]
