import logging
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from api.routers.ayesha_therapy_fit import ayesha_analysis_bundle
from api.schemas.ayesha_therapy_fit_bundle import BundleRequest

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@pytest.mark.asyncio
async def test_bundle_contract_strict():
    """
    Acceptance Test for Ayesha Bundle Contract.
    Asserts:
    1. L1 inputs_used reflects scorable mutations (germline + IHC-proxy TP53 with HGVS)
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
                include_synthetic_lethality=False,
                ctdna_status_override=None,
                efficacy_mode="fast",
                body=BundleRequest(),
            )
            
            # --- Check 1: L1 Inputs Purity ---
            l1 = response["levels"]["L1"]
            muts = l1["inputs_used"]["mutations"]
            
            # Base L1 profile: TP53 IHC proxy ships with canonical p.R175H + GRCh38 (scorable)
            tp53 = next((m for m in muts if m.get("gene") == "TP53"), None)
            assert tp53 is not None, "L1 must include TP53 IHC-proxy with HGVS for Evo2 wiring"
            assert tp53.get("hgvs_p"), "TP53 proxy must carry hgvs_p"
            assert str(tp53.get("origin") or "").lower() == "somatic"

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
            print("  - L1 inputs include scorable TP53 proxy")
            print("  - Preview Flags Correct")
            print("  - Tests Needed correctly derived from Baseline (L1)")
            
            assert response.get("contract_version") == "v2.0", "Contract version mismatch"

if __name__ == "__main__":
    import asyncio
    asyncio.run(test_bundle_contract_strict())
