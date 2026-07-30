#!/usr/bin/env python3
"""
Therapy Fit Analysis for Ayesha (AK)

This script:
1. Analyzes Ayesha's profile using Therapy Fit
2. Shows completeness levels (L0/L1/L2/L3) and what's missing
3. Provides drug recommendations
4. Allows querying specific drugs (e.g., Ivermectin)
5. Shows what additional data would unlock better predictions

Usage:
    python analyze_ayesha_therapy_fit.py
    python analyze_ayesha_therapy_fit.py --drug "ivermectin"
"""

import argparse
import asyncio
import json
import httpx
from pathlib import Path
from typing import Dict, List, Any, Optional
from datetime import datetime

API_BASE_URL = "http://127.0.0.1:8000"
TIMEOUT_SECONDS = 300.0

# Ayesha's profile data (from ayesha_11_17_25.js)
AYESHA_PROFILE = {
    "patient_id": "AK",
    "disease": "ovarian_cancer",
    "germline_status": "positive",  # MBD4 homozygous pathogenic
    "germline_mutations": [
        {
            "gene": "MBD4",
            "hgvs_p": "p.K431Nfs*54",
            "hgvs_c": "c.1293delA",
            "consequence": "frameshift_variant",
            "classification": "pathogenic",
            "zygosity": "homozygous"
        },
        {
            "gene": "PDGFRA",
            "hgvs_p": "p.S755P",
            "hgvs_c": "c.2263T>C",
            "consequence": "missense_variant",
            "classification": "VUS",
            "zygosity": "heterozygous"
        }
    ],
    "somatic_mutations": [
        {
            "gene": "TP53",
            "hgvs_p": None,  # IHC evidence only, no genomic coordinates yet
            "consequence": "missense_variant",  # Inferred from IHC
            "evidence": "IHC: p53 positive, favor mutant type"
        }
    ],
    "tumor_context": {
        "completeness_score": 0.55,  # L1: Has IHC + germline, missing NGS/CA-125
        "hrd_score": None,  # Missing
        "hrd_status": None,  # Missing
        "tmb": None,  # Missing
        "msi_status": "MSS",  # Preserved MMR
        "pd_l1_status": "POSITIVE",
        "pd_l1_cps": 10,
        "er_status": "WEAKLY_POSITIVE",
        "er_percent": 50,
        "pr_status": "NEGATIVE",
        # Missing: expression data
        "expression": None
    }
}


def calculate_completeness_level(tumor_context: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calculate completeness level (L0/L1/L2/L3) and what's missing.
    
    Levels:
    - L0 (<0.3): Minimal data (basic demographics only)
    - L1 (0.3-0.7): Partial data (IHC + germline, missing NGS/expression)
    - L2 (0.7-0.9): Good data (NGS mutations + biomarkers, missing expression)
    - L3 (≥0.9): Complete data (NGS + expression + all biomarkers)
    """
    completeness = tumor_context.get("completeness_score", 0.0)
    
    has_germline = bool(tumor_context.get("germline_mutations") or [])
    has_somatic_ngs = any(
        m.get("hgvs_p") is not None and m.get("hgvs_p") != ""
        for m in tumor_context.get("somatic_mutations", [])
    )
    has_ihc = bool(tumor_context.get("pd_l1_status") or tumor_context.get("er_status"))
    has_hrd = tumor_context.get("hrd_score") is not None
    has_tmb = tumor_context.get("tmb") is not None
    has_expression = bool(tumor_context.get("expression"))
    has_ca125 = tumor_context.get("ca125_value") is not None
    
    if completeness >= 0.9:
        level = "L3"
        level_name = "Complete"
    elif completeness >= 0.7:
        level = "L2"
        level_name = "Good"
    elif completeness >= 0.3:
        level = "L1"
        level_name = "Partial"
    else:
        level = "L0"
        level_name = "Minimal"
    
    missing = []
    if not has_somatic_ngs:
        missing.append("NGS somatic mutations (genomic coordinates)")
    if not has_hrd:
        missing.append("HRD score")
    if not has_tmb:
        missing.append("TMB score")
    if not has_expression:
        missing.append("RNA expression data")
    if not has_ca125:
        missing.append("CA-125 lab values")
    
    unlocks_l2 = []
    if has_somatic_ngs and has_hrd:
        unlocks_l2.append("Pathway-based resistance prediction")
    if has_expression:
        unlocks_l2.append("Ovarian pathway gates (GSE165897 model)")
    
    unlocks_l3 = []
    if has_expression and has_ca125:
        unlocks_l3.append("Full pathway-based resistance prediction")
        unlocks_l3.append("CA-125 kinetics monitoring")
    
    return {
        "level": level,
        "level_name": level_name,
        "completeness_score": completeness,
        "has_germline": has_germline,
        "has_somatic_ngs": has_somatic_ngs,
        "has_ihc": has_ihc,
        "has_hrd": has_hrd,
        "has_tmb": has_tmb,
        "has_expression": has_expression,
        "has_ca125": has_ca125,
        "missing": missing,
        "unlocks_l2": unlocks_l2,
        "unlocks_l3": unlocks_l3,
        "confidence_cap": {
            "L0": 0.4,
            "L1": 0.6,
            "L2": None,  # No cap
            "L3": None
        }.get(level, 0.4)
    }


async def call_therapy_fit(
    client: httpx.AsyncClient,
    mutations: List[Dict[str, Any]],
    disease: str = "ovarian_cancer",
    germline_status: str = "unknown",
    tumor_context: Optional[Dict[str, Any]] = None,
    drug_filter: Optional[str] = None,
    api_base: str = "http://127.0.0.1:8000"
) -> Dict[str, Any]:
    """Call Therapy Fit API for drug efficacy prediction."""
    url = f"{api_base}/api/efficacy/predict"
    
    payload = {
        "model_id": "evo2_1b",
        "mutations": mutations,
        "disease": disease,
        "germline_status": germline_status,
        "tumor_context": tumor_context or {},
        "options": {
            "adaptive": True,
            "ensemble": False,
            "include_low_confidence": True,  # Show all drugs
        }
    }
    
    try:
        r = await client.post(url, json=payload, timeout=TIMEOUT_SECONDS)
        r.raise_for_status()
        response = r.json()
        
        # Filter by drug name if specified
        if drug_filter:
            drug_filter_lower = drug_filter.lower()
            drugs = response.get("drugs", [])
            filtered = [
                d for d in drugs
                if drug_filter_lower in str(d.get("name", "")).lower()
            ]
            response["drugs"] = filtered
            response["drug_filter_applied"] = drug_filter
        
        return response
    except Exception as e:
        return {"error": str(e)}


def format_mutations_for_api(profile: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Format mutations from Ayesha's profile for Therapy Fit API."""
    mutations = []
    
    # Add germline mutations
    for mut in profile.get("germline_mutations", []):
        if mut.get("hgvs_p"):
            mutations.append({
                "gene": mut["gene"],
                "hgvs_p": mut["hgvs_p"],
                "hgvs_c": mut.get("hgvs_c"),
                "consequence": mut.get("consequence"),
                "classification": mut.get("classification")
            })
    
    # Add somatic mutations (only if we have genomic coordinates)
    for mut in profile.get("somatic_mutations", []):
        if mut.get("hgvs_p"):
            mutations.append({
                "gene": mut["gene"],
                "hgvs_p": mut["hgvs_p"],
                "consequence": mut.get("consequence")
            })
        elif mut.get("gene") == "TP53":
            # For TP53, we only have IHC evidence - note this limitation
            mutations.append({
                "gene": "TP53",
                "hgvs_p": None,  # Missing genomic coordinates
                "consequence": "missense_variant",  # Inferred
                "note": "IHC evidence only - genomic coordinates needed for full analysis"
            })
    
    return mutations


def format_tumor_context_for_api(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Format tumor context for Therapy Fit API."""
    tc = profile.get("tumor_context", {})
    
    # Build tumor context with available data
    tumor_context = {
        "completeness_score": tc.get("completeness_score", 0.55),
        "somatic_mutations": [
            {
                "gene": m["gene"],
                "hgvs_p": m.get("hgvs_p"),
                "consequence": m.get("consequence")
            }
            for m in profile.get("somatic_mutations", [])
            if m.get("hgvs_p")  # Only include if we have genomic coordinates
        ]
    }
    
    # Add biomarkers if available
    if tc.get("hrd_score") is not None:
        tumor_context["hrd_score"] = tc["hrd_score"]
    if tc.get("hrd_status"):
        tumor_context["hrd_status"] = tc["hrd_status"]
    if tc.get("tmb") is not None:
        tumor_context["tmb"] = tc["tmb"]
    if tc.get("msi_status"):
        tumor_context["msi_status"] = tc["msi_status"]
    if tc.get("pd_l1_status"):
        tumor_context["pd_l1_status"] = tc["pd_l1_status"]
        tumor_context["pd_l1_cps"] = tc.get("pd_l1_cps")
    
    # Add expression if available
    if tc.get("expression"):
        tumor_context["expression"] = tc["expression"]
    
    return tumor_context


def print_completeness_analysis(completeness: Dict[str, Any]):
    """Print completeness level analysis."""
    print("\n" + "="*80)
    print("COMPLETENESS LEVEL ANALYSIS")
    print("="*80)
    print(f"\nCurrent Level: {completeness['level']} ({completeness['level_name']})")
    print(f"Completeness Score: {completeness['completeness_score']:.2f}")
    print(f"Confidence Cap: {completeness['confidence_cap'] or 'None (no cap)'}")
    
    print(f"\n✅ Available Data:")
    if completeness['has_germline']:
        print("  ✓ Germline mutations (MBD4, PDGFRA)")
    if completeness['has_ihc']:
        print("  ✓ IHC biomarkers (PD-L1, ER, PR, p53)")
    if completeness['has_somatic_ngs']:
        print("  ✓ NGS somatic mutations")
    else:
        print("  ⚠ Somatic mutations (IHC evidence only, missing genomic coordinates)")
    
    if completeness['missing']:
        print(f"\n❌ Missing Data:")
        for item in completeness['missing']:
            print(f"  ✗ {item}")
    
    if completeness['unlocks_l2']:
        print(f"\n🔓 Unlocks with L2 (add NGS + HRD):")
        for item in completeness['unlocks_l2']:
            print(f"  → {item}")
    
    if completeness['unlocks_l3']:
        print(f"\n🔓 Unlocks with L3 (add expression + CA-125):")
        for item in completeness['unlocks_l3']:
            print(f"  → {item}")


def print_drug_recommendations(response: Dict[str, Any], drug_filter: Optional[str] = None):
    """Print drug recommendations from Therapy Fit."""
    print("\n" + "="*80)
    if drug_filter:
        print(f"DRUG ANALYSIS: {drug_filter.upper()}")
    else:
        print("TOP DRUG RECOMMENDATIONS")
    print("="*80)
    
    if "error" in response:
        print(f"\n❌ Error: {response['error']}")
        return
    
    drugs = response.get("drugs", [])
    if not drugs:
        print("\n⚠ No drugs found")
        if drug_filter:
            print(f"  Note: '{drug_filter}' not found in drug panel")
        return
    
    print(f"\nFound {len(drugs)} drug(s):\n")
    
    for i, drug in enumerate(drugs[:20], 1):  # Top 20
        name = drug.get("name", "Unknown")
        efficacy = drug.get("efficacy_score", 0.0)
        confidence = drug.get("confidence", 0.0)
        tier = drug.get("evidence_tier", "unknown")
        
        print(f"{i}. {name}")
        print(f"   Efficacy: {efficacy:.3f} | Confidence: {confidence:.3f} | Tier: {tier}")
        
        # Show rationale if available
        rationale = drug.get("rationale", [])
        if rationale:
            print(f"   Rationale: {rationale[0] if rationale else 'N/A'}")
        
        # Show badges
        badges = drug.get("badges", [])
        if badges:
            print(f"   Badges: {', '.join(badges)}")
        
        print()


async def main():
    parser = argparse.ArgumentParser(description="Analyze Ayesha's profile with Therapy Fit")
    parser.add_argument(
        "--drug",
        type=str,
        help="Query specific drug (e.g., 'ivermectin', 'carboplatin')"
    )
    parser.add_argument(
        "--api-base",
        type=str,
        default="http://127.0.0.1:8000",
        help="API base URL"
    )
    args = parser.parse_args()
    
    api_base = args.api_base
    
    print("="*80)
    print("THERAPY FIT ANALYSIS FOR AYESHA (AK)")
    print("="*80)
    print(f"\nPatient: AK (Ayesha)")
    print(f"Disease: Ovarian Cancer (HGSOC, Stage IVB)")
    print(f"Germline: MBD4 homozygous pathogenic (p.K431Nfs*54)")
    print(f"Somatic: TP53 mutant (IHC evidence)")
    print(f"Biomarkers: PD-L1+ (CPS=10), ER weakly+ (50%), PR-")
    
    # Calculate completeness
    completeness = calculate_completeness_level(AYESHA_PROFILE["tumor_context"])
    print_completeness_analysis(completeness)
    
    # Format data for API
    mutations = format_mutations_for_api(AYESHA_PROFILE)
    tumor_context = format_tumor_context_for_api(AYESHA_PROFILE)
    
    print(f"\n📊 Mutations for Analysis:")
    print(f"  Germline: {len([m for m in mutations if m.get('gene') in ['MBD4', 'PDGFRA']])} mutations")
    print(f"  Somatic: {len([m for m in mutations if m.get('gene') == 'TP53'])} mutations")
    if any(m.get('hgvs_p') is None for m in mutations):
        print(f"  ⚠ Note: Some mutations missing genomic coordinates (IHC evidence only)")
    
    # Call Therapy Fit API
    print(f"\n🔬 Calling Therapy Fit API...")
    async with httpx.AsyncClient() as client:
        response = await call_therapy_fit(
            client,
            mutations=mutations,
            disease=AYESHA_PROFILE["disease"],
            germline_status=AYESHA_PROFILE["germline_status"],
            tumor_context=tumor_context,
            drug_filter=args.drug,
            api_base=api_base
        )
    
    # Print recommendations
    print_drug_recommendations(response, args.drug)
    
    # Save full response
    output_path = Path("oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/receipts/ayesha_therapy_fit_analysis.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w") as f:
        json.dump({
            "patient_id": "AK",
            "analysis_date": datetime.now().isoformat(),
            "completeness": completeness,
            "mutations_used": mutations,
            "tumor_context_used": tumor_context,
            "therapy_fit_response": response
        }, f, indent=2)
    
    print(f"\n💾 Full analysis saved to: {output_path}")
    print("\n" + "="*80)
    print("ANALYSIS COMPLETE")
    print("="*80)


if __name__ == "__main__":
    asyncio.run(main())
