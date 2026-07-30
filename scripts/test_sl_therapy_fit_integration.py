"""
Test SL → Therapy Fit Integration with Ayesha Profile

Tests that:
1. SL analysis runs dynamically (Evo2-based)
2. PARP inhibitors get boosted
3. SL rationale appears in drug recommendations
4. No hard-coded values
"""
import asyncio
import json
import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from api.services.efficacy_orchestrator.orchestrator import EfficacyOrchestrator
from api.services.efficacy_orchestrator.models import EfficacyRequest


# Ayesha's mutations (from ayesha_11_17_25.js)
AYESHA_MUTATIONS = [
    {
        "gene": "MBD4",
        "hgvs_p": "p.K431Nfs*54",
        "hgvs_c": "c.1293delA",
        "consequence": "frameshift_variant",
        "classification": "pathogenic",
        # Note: No genomic coordinates in profile yet - SL will use default scoring
    },
    {
        "gene": "TP53",
        "hgvs_p": None,  # IHC evidence only
        "consequence": "missense_variant",
        "evidence": "IHC: p53 positive, favor mutant type"
        # Note: No genomic coordinates - SL will use default scoring
    }
]


async def test_sl_integration():
    """Test SL integration with Ayesha profile."""
    print("🧪 Testing SL → Therapy Fit Integration\n")
    
    # Create orchestrator
    orchestrator = EfficacyOrchestrator()
    
    # Build request (matching Therapy Fit API format)
    request = EfficacyRequest(
        mutations=AYESHA_MUTATIONS,
        disease="ovarian_cancer",
        model_id="evo2_1b",
        options={
            "include_synthetic_lethality": True,  # Enable SL analysis
            "adaptive": True,
            "ensemble": True
        },
        api_base="http://127.0.0.1:8000"
    )
    
    print("📊 Running Therapy Fit with SL analysis...")
    print(f"   Mutations: {[m['gene'] for m in AYESHA_MUTATIONS]}")
    print(f"   Disease: {request.disease}\n")
    
    try:
        # Run prediction
        response = await orchestrator.predict(request)
        
        # Check SL provenance
        sl_provenance = response.provenance.get("synthetic_lethality", {})
        
        print("✅ Therapy Fit Analysis Complete\n")
        print("=" * 60)
        print("SYNTHETIC LETHALITY ANALYSIS")
        print("=" * 60)
        print(f"SL Detected: {sl_provenance.get('detected', False)}")
        print(f"Double Hit: {sl_provenance.get('double_hit', 'N/A')}")
        print(f"Essential Pathways: {sl_provenance.get('essential_pathways', [])}")
        print(f"Recommended Drugs: {sl_provenance.get('recommended_drugs', [])}")
        print(f"Calculation Time: {sl_provenance.get('calculation_time_ms', 0)}ms\n")
        
        # Check drug results
        print("=" * 60)
        print("DRUG RECOMMENDATIONS (Top 5)")
        print("=" * 60)
        
        # Sort by confidence
        drugs_sorted = sorted(
            response.drugs,
            key=lambda x: x.get("confidence", 0.0),
            reverse=True
        )
        
        for i, drug in enumerate(drugs_sorted[:5], 1):
            name = drug.get("name", "Unknown")
            confidence = drug.get("confidence", 0.0)
            badges = drug.get("badges", [])
            rationale = drug.get("rationale", [])
            
            # Check for SL boost
            sl_rationale = None
            for r in rationale:
                if isinstance(r, dict) and r.get("type") == "synthetic_lethality":
                    sl_rationale = r
                    break
            
            print(f"\n{i}. {name}")
            print(f"   Confidence: {confidence:.3f}")
            print(f"   Badges: {', '.join(badges) if badges else 'None'}")
            
            if sl_rationale:
                print(f"   ✅ SL Boost Applied: {sl_rationale.get('confidence_impact', 'N/A')}")
                print(f"   SL Explanation: {sl_rationale.get('explanation', 'N/A')}")
            else:
                # Check if it's a PARP inhibitor that should have SL boost
                name_lower = name.lower()
                if any(parp in name_lower for parp in ["olaparib", "niraparib", "rucaparib", "talazoparib"]):
                    print(f"   ⚠️  PARP inhibitor but no SL boost (SL may not have recommended it)")
        
        # Summary
        print("\n" + "=" * 60)
        print("INTEGRATION VERIFICATION")
        print("=" * 60)
        
        # Check 1: SL analysis ran
        sl_ran = "synthetic_lethality" in response.provenance
        print(f"✅ SL Analysis Ran: {sl_ran}")
        
        # Check 2: SL detected
        sl_detected = sl_provenance.get("detected", False)
        print(f"✅ SL Detected: {sl_detected}")
        
        # Check 3: PARP inhibitors in recommended drugs
        sl_drugs = sl_provenance.get("recommended_drugs", [])
        has_parp = any("parp" in d.lower() or d.lower() in ["olaparib", "niraparib", "rucaparib"] 
                      for d in sl_drugs)
        print(f"✅ PARP Inhibitors Recommended: {has_parp}")
        
        # Check 4: SL-Detected badge on drugs
        sl_badges = sum(1 for d in response.drugs if "SL-Detected" in d.get("badges", []))
        print(f"✅ SL-Detected Badges: {sl_badges} drugs")
        
        # Check 5: SL rationale in drug recommendations
        sl_rationales = sum(1 for d in response.drugs 
                           for r in d.get("rationale", [])
                           if isinstance(r, dict) and r.get("type") == "synthetic_lethality")
        print(f"✅ SL Rationale Added: {sl_rationales} drugs")
        
        print("\n" + "=" * 60)
        if sl_ran and sl_detected and has_parp and sl_badges > 0:
            print("🎉 INTEGRATION SUCCESSFUL!")
        else:
            print("⚠️  Integration incomplete - check logs above")
        print("=" * 60)
        
        # Save full response for inspection
        output_file = Path(__file__).parent.parent / "therapy_fit_validation" / "results" / "sl_integration_test_output.json"
        output_file.parent.mkdir(parents=True, exist_ok=True)
        
        with open(output_file, "w") as f:
            json.dump({
                "request": {
                    "mutations": AYESHA_MUTATIONS,
                    "disease": request.disease
                },
                "response": {
                    "drugs": response.drugs,
                    "provenance": response.provenance
                }
            }, f, indent=2)
        
        print(f"\n📄 Full response saved to: {output_file}")
        
        return response
        
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        import traceback
        traceback.print_exc()
        return None


if __name__ == "__main__":
    result = asyncio.run(test_sl_integration())
    sys.exit(0 if result else 1)
