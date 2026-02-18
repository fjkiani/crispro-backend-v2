#!/usr/bin/env python3
"""
End-to-End Test for Personalized Outreach System

Tests the complete workflow:
1. Search trials
2. Extract intelligence
3. Generate email
4. Validate output quality

Usage:
    python test_personalized_outreach_e2e.py
"""

import asyncio
import sys
import os
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent.parent.parent.parent
sys.path.insert(0, str(project_root))

import httpx
from typing import Dict, Any

API_ROOT = os.getenv("API_ROOT", "http://localhost:8000")


async def test_search_trials() -> Dict[str, Any]:
    """Test trial search endpoint."""
    print("\n🔍 Step 1: Testing Trial Search...")
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{API_ROOT}/api/personalized-outreach/search-trials",
            json={
                "conditions": ["ovarian cancer"],
                "interventions": ["platinum"],
                "keywords": ["CA-125"],
                "phases": ["PHASE2", "PHASE3"],
                "status": ["RECRUITING"],
                "max_results": 10
            }
        )
        
        if response.status_code != 200:
            print(f"❌ Search failed: {response.status_code}")
            print(f"Response: {response.text}")
            return None
        
        data = response.json()
        trials = data.get("trials", [])
        
        print(f"✅ Found {len(trials)} trials")
        
        if trials:
            print(f"   First trial: {trials[0].get('nct_id', 'N/A')} - {trials[0].get('title', 'N/A')[:60]}...")
            return trials[0]
        
        return None


async def test_extract_intelligence(nct_id: str) -> Dict[str, Any]:
    """Test intelligence extraction endpoint."""
    print(f"\n🧠 Step 2: Extracting Intelligence for {nct_id}...")
    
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
            print(f"❌ Intelligence extraction failed: {response.status_code}")
            print(f"Response: {response.text}")
            return None
        
        data = response.json()
        
        print(f"✅ Intelligence extracted")
        print(f"   Trial: {data.get('trial_intelligence', {}).get('title', 'N/A')[:60]}...")
        print(f"   PI: {data.get('pi_info', {}).get('name', 'N/A')}")
        print(f"   Publications: {len(data.get('research_intelligence', {}).get('publications', []))}")
        
        return data


async def test_generate_email(intelligence_profile: Dict[str, Any]) -> Dict[str, Any]:
    """Test email generation endpoint."""
    print(f"\n✉️  Step 3: Generating Personalized Email...")
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{API_ROOT}/api/personalized-outreach/generate-email",
            json={
                "intelligence_profile": intelligence_profile,
                "outreach_config": {
                    "tone": "professional",
                    "focus": "data_sharing",
                    "include_trial_reference": True,
                    "include_research_reference": True
                }
            }
        )
        
        if response.status_code != 200:
            print(f"❌ Email generation failed: {response.status_code}")
            print(f"Response: {response.text}")
            return None
        
        data = response.json()
        
        email = data.get("email", {})
        subject = email.get("subject", "")
        body = email.get("body", "")
        
        print(f"✅ Email generated")
        print(f"   Subject: {subject[:60]}...")
        print(f"   Body length: {len(body)} characters")
        print(f"   Personalization score: {data.get('personalization_score', 0):.2f}")
        
        return data


async def main():
    """Run end-to-end test."""
    print("=" * 70)
    print("🧪 PERSONALIZED OUTREACH SYSTEM - END-TO-END TEST")
    print("=" * 70)
    
    # Step 1: Search trials
    trial = await test_search_trials()
    if not trial:
        print("\n❌ Test failed at Step 1: Trial search")
        return 1
    
    nct_id = trial.get("nct_id")
    if not nct_id:
        print("\n❌ Test failed: No NCT ID found in trial")
        return 1
    
    # Step 2: Extract intelligence
    intelligence = await test_extract_intelligence(nct_id)
    if not intelligence:
        print("\n❌ Test failed at Step 2: Intelligence extraction")
        return 1
    
    # Step 3: Generate email
    email_result = await test_generate_email(intelligence)
    if not email_result:
        print("\n❌ Test failed at Step 3: Email generation")
        return 1
    
    # Summary
    print("\n" + "=" * 70)
    print("✅ END-TO-END TEST PASSED")
    print("=" * 70)
    print(f"\n📊 Summary:")
    print(f"   Trial: {nct_id}")
    print(f"   PI: {intelligence.get('pi_info', {}).get('name', 'N/A')}")
    print(f"   Email Subject: {email_result.get('email', {}).get('subject', 'N/A')[:60]}...")
    print(f"   Personalization Score: {email_result.get('personalization_score', 0):.2f}")
    
    return 0


if __name__ == "__main__":
    exit_code = asyncio.run(main())
    sys.exit(exit_code)



















