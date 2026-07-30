#!/usr/bin/env python3
"""
End-to-End Test for Personalized Outreach System

Tests the complete workflow:
1. Search trials
2. Extract intelligence
3. Generate email

Usage:
    python test_personalized_outreach_e2e.py
"""

import asyncio
import sys
import os
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import httpx
from typing import Dict, Any

API_ROOT = os.getenv("API_ROOT", "http://localhost:8000")


async def test_search_trials() -> Dict[str, Any]:
    """Test trial search endpoint."""
    print("🔍 Testing trial search...")
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{API_ROOT}/api/personalized-outreach/search-trials",
            json={
                "conditions": ["ovarian cancer"],
                "interventions": ["platinum"],
                "keywords": ["CA-125"],
                "phases": ["PHASE2", "PHASE3"],
                "status": ["RECRUITING"],
                "max_results": 5
            }
        )
        
        if response.status_code != 200:
            print(f"❌ Search failed: {response.status_code}")
            print(response.text)
            return None
        
        data = response.json()
        print(f"✅ Found {data.get('count', 0)} trials")
        
        if data.get('trials'):
            print(f"   First trial: {data['trials'][0].get('nct_id', 'N/A')}")
            return data['trials'][0]
        
        return None


async def test_extract_intelligence(nct_id: str) -> Dict[str, Any]:
    """Test intelligence extraction endpoint."""
    print(f"\n🧠 Testing intelligence extraction for {nct_id}...")
    
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{API_ROOT}/api/personalized-outreach/extract-intelligence",
            json={
                "nct_id": nct_id,
                "extract_research": True,
                "extract_biomarker": True
            }
        )
        
        if response.status_code != 200:
            print(f"❌ Extraction failed: {response.status_code}")
            print(response.text)
            return None
        
        data = response.json()
        print("✅ Intelligence extracted")
        print(f"   Trial: {data.get('trial_intelligence', {}).get('title', 'N/A')}")
        print(f"   PI: {data.get('trial_intelligence', {}).get('pi_info', {}).get('name', 'N/A')}")
        print(f"   Publications: {len(data.get('research_intelligence', {}).get('publications', []))}")
        
        return data


async def test_generate_email(profile: Dict[str, Any]) -> Dict[str, Any]:
    """Test email generation endpoint."""
    print("\n📧 Testing email generation...")
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{API_ROOT}/api/personalized-outreach/generate-email",
            json={
                "profile": profile,
                "outreach_config": {
                    "tone": "professional",
                    "include_trial_reference": True,
                    "include_research_reference": True,
                    "include_value_proposition": True
                }
            }
        )
        
        if response.status_code != 200:
            print(f"❌ Email generation failed: {response.status_code}")
            print(response.text)
            return None
        
        data = response.json()
        print("✅ Email generated")
        print(f"   Subject: {data.get('subject', 'N/A')[:50]}...")
        print(f"   Quality Score: {data.get('quality_score', 0):.2f}")
        print(f"   Personalization Depth: {data.get('personalization_depth', 'N/A')}")
        
        return data


async def main():
    """Run end-to-end test."""
    print("=" * 60)
    print("PERSONALIZED OUTREACH SYSTEM - END-TO-END TEST")
    print("=" * 60)
    
    # Step 1: Search trials
    trial = await test_search_trials()
    if not trial:
        print("\n❌ Test failed at search step")
        return 1
    
    nct_id = trial.get('nct_id')
    if not nct_id:
        print("\n❌ No NCT ID found in trial data")
        return 1
    
    # Step 2: Extract intelligence
    profile = await test_extract_intelligence(nct_id)
    if not profile:
        print("\n❌ Test failed at extraction step")
        return 1
    
    # Step 3: Generate email
    email = await test_generate_email(profile)
    if not email:
        print("\n❌ Test failed at email generation step")
        return 1
    
    print("\n" + "=" * 60)
    print("✅ ALL TESTS PASSED")
    print("=" * 60)
    print("\nWorkflow Summary:")
    print(f"  1. ✅ Searched trials (found {trial.get('nct_id', 'N/A')})")
    print(f"  2. ✅ Extracted intelligence (PI: {profile.get('trial_intelligence', {}).get('pi_info', {}).get('name', 'N/A')})")
    print(f"  3. ✅ Generated email (Quality: {email.get('quality_score', 0):.2f})")
    
    return 0


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)



















