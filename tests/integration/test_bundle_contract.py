import logging
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from api.routers.ayesha_therapy_fit import ayesha_analysis_bundle

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@pytest.mark.asyncio
async def test_bundle_contract_strict():
    """
    Acceptance Test for Ayesha Bundle Contract.
    Asserts:
    1. L1 inputs used excludes filtered somatic mutations (e.g. TP53 IHC default)
    2. L2/L3 are flagged specifically as previews
    3. tests_needed is derived from L1 completeness
    """
    
    # Mocking downstream service calls to focus on contract structure
    with patch("api.routers.ayesha_therapy_fit.run_therapy_fit_analysis", new_callable=AsyncMock) as mock_run:
        with patch("api.routers.ayesha_therapy_fit._run_sl_bundle", new_callable=AsyncMock) as mock_sl:
            
            # Setup mock to behave like the real service (echoing inputs from profile)
            # The real service extracts mutations from profile and returns them in 'mutations_used'
            from api.services.ayesha_fit.builder import build_mutations_for_api, build_tumor_context_for_api
            
            async def mock_run_impl(profile, level, is_preview=False):
                # Mimic service logic: extract inputs used
                muts = build_mutations_for_api(profile)
                tc = build_tumor_context_for_api(profile)
                return {
                    "mutations_used": muts,
                    "tumor_context_used": tc,
                    "drugs": [], 
                    "pathway_scores": {}, 
                    "provenance": {"model": "mock"}, 
                    "completeness": profile.get("tumor_context", {}).get("completeness_score", 0.5)
                }
            
            mock_run.side_effect = mock_run_impl
            mock_sl.return_value = {}

            # Call handler with EXPLICIT None for Query params to avoid default objects
            response = await ayesha_analysis_bundle(
                level="all",
                scenario_id=None,
                l3_scenario_id=None, 
                include_synthetic_lethality=False
            )
            
            # --- Check 1: L1 Inputs Purity ---
            l1 = response["levels"]["L1"]
            muts = l1["inputs_used"]["mutations"]
            
            # Check for TP53 (Somatic without HGVSp should be filtered out)
            tp53_present = any(m["gene"] == "TP53" for m in muts)
            assert not tp53_present, f"L1 Inputs should NOT include TP53. Found: {[m['gene'] for m in muts]}"
            
            # Check for Germline (MBD4)
            mbd4_present = any(m["gene"] == "MBD4" for m in muts)
            assert mbd4_present, "L1 Inputs MUST include MBD4 (Germline has HGVS_P)"

            # --- Check 2: Preview Flags ---
            assert l1["is_preview"] is False, "L1 should NOT be a preview"
            assert response["levels"]["L2"]["is_preview"] is True, "L2 MUST be a preview"
            assert response["levels"]["L3"]["is_preview"] is True, "L3 MUST be a preview"

            # --- Check 3: Tests Needed derived from L1 ---
            tests = response["tests_needed"]
            test_names = [t["test"] for t in tests]
            
            # L1 is missing HRD, TMB, Expression, CA125.
            # So tests_needed must recommend them.
            assert "HRD Assay (Myriad MyChoice or similar)" in test_names
            assert "Comprehensive Genomic Profiling (CGP) for TMB" in test_names
            
            # Crucially, ensure we are NOT using L2 context (which has HRD) to calc need
            # If we used L2 context, "HRD Assay" would NOT be in tests_needed.
            # So presence of HRD Assay proves we used L1.
            
            print("\n✅ CONTRACT VERIFIED:")
            print(f"  - Version: {response.get('contract_version')}")
            print("  - L1 Clean (No TP53 Ghost)")
            print("  - Preview Flags Correct")
            print("  - Tests Needed correctly derived from Baseline (L1)")
            
            assert response.get("contract_version") == "v2.0", "Contract version mismatch"

if __name__ == "__main__":
    import asyncio
    asyncio.run(test_bundle_contract_strict())
