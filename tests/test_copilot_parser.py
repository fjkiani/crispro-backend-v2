import pytest
import asyncio
import sys
import os

# Fix path to prioritize root 'api' package over 'tests/api'
cwd = os.getcwd()
script_dir = os.path.dirname(os.path.abspath(__file__))
if cwd not in sys.path:
    sys.path.insert(0, cwd)
if script_dir in sys.path:
    sys.path.remove(script_dir)

from unittest.mock import AsyncMock, patch
from api.services.clinical_parser import ClinicalParserService
from api.routers.patient import PatientProfileUpdate

@pytest.mark.asyncio
async def test_clinical_parser_service():
    # Mock GPT Service
    mock_gpt = AsyncMock()
    mock_gpt.chat.return_value = """{
        "disease": "ovarian_cancer_hgs",
        "stage": "IVB",
        "treatment_line": 2,
        "biomarkers": {
            "hrd_score": 55.0,
            "brca_status": "mutated"
        },
        "reasoning": "Found Stage IVB and HRD score 55 in the text."
    }"""
    
    with patch('api.services.clinical_parser.get_gpt_service', return_value=mock_gpt):
        parser = ClinicalParserService()
        
        sample_text = "Patient has Stage IVB HGSOC. recent labs show HRD score of 55."
        result = await parser.parse_text(sample_text)
        
        # Verify GPT was called
        mock_gpt.chat.assert_called_once()
        args, kwargs = mock_gpt.chat.call_args
        assert "Stage IVB HGSOC" in kwargs['prompt']
        
        # Verify result structure
        assert result['profile_update']['disease'] == "ovarian_cancer_hgs"
        assert result['profile_update']['biomarkers']['hrd_score'] == 55.0
        assert result['reasoning'] == "Found Stage IVB and HRD score 55 in the text."
        
        print("✅ ClinicalParserService test passed!")

if __name__ == "__main__":
    asyncio.run(test_clinical_parser_service())
