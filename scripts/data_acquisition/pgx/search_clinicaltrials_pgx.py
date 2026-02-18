#!/usr/bin/env python3
"""
Search ClinicalTrials.gov for pharmacogenomics (PGx) studies.

Implements the search strategies documented in PGX_VALIDATION_EXECUTION_RESULTS.md
for finding PGx validation data (DPYD, TPMT, UGT1A1).
"""

import asyncio
import json
import sys
from pathlib import Path
from typing import List, Dict, Any, Optional
import httpx
from datetime import datetime

CLINICAL_TRIALS_BASE_URL = "https://clinicaltrials.gov/api/v2/studies"


# PGx search queries from PGX_VALIDATION_EXECUTION_RESULTS.md
PGX_QUERIES = [
    {
        "name": "DPYD_fluoropyrimidine",
        "query": '"pharmacogenomics" AND "DPYD" AND (fluoropyrimidine OR "5-FU" OR capecitabine)',
        "description": "DPYD pharmacogenomics for fluoropyrimidines (5-FU, capecitabine)"
    },
    {
        "name": "TPMT_thiopurine",
        "query": '"pharmacogenomics" AND "TPMT" AND (thiopurine OR "6-MP" OR azathioprine)',
        "description": "TPMT pharmacogenomics for thiopurines (6-MP, azathioprine)"
    },
    {
        "name": "UGT1A1_irinotecan",
        "query": '"pharmacogenomics" AND "UGT1A1" AND (irinotecan OR camptosar)',
        "description": "UGT1A1 pharmacogenomics for irinotecan"
    },
    {
        "name": "pre_treatment_screening",
        "query": '"pre-treatment screening" AND ("DPYD" OR "TPMT" OR "UGT1A1")',
        "description": "Pre-treatment PGx screening studies"
    }
]


def extract_trial_info(study: Dict[str, Any]) -> Dict[str, Any]:
    """Extract relevant information from a ClinicalTrials.gov study object."""
    protocol = study.get("protocolSection", {})
    identification = protocol.get("identificationModule", {})
    status = protocol.get("statusModule", {})
    design = protocol.get("designModule", {})
    contacts = protocol.get("contactsLocationsModule", {})
    
    # Extract PI information
    pi_info = None
    if contacts:
        central_contacts = contacts.get("centralContacts", [])
        for contact in central_contacts:
            if isinstance(contact, dict):
                if contact.get("role") == "PRINCIPAL_INVESTIGATOR" or "principal" in contact.get("role", "").lower():
                    pi_info = {
                        "name": contact.get("name"),
                        "email": contact.get("email"),
                        "phone": contact.get("phone")
                    }
                    break
        # Also check overallOfficials
        if not pi_info:
            overall_officials = contacts.get("overallOfficials", [])
            for official in overall_officials:
                if isinstance(official, dict):
                    if official.get("role") == "PRINCIPAL_INVESTIGATOR" or "principal" in official.get("role", "").lower():
                        pi_info = {
                            "name": official.get("name"),
                            "email": official.get("email"),
                            "phone": official.get("phone")
                        }
                        break
    
    # Extract outcome measures
    outcomes = []
    outcomes_module = protocol.get("outcomesModule", {})
    if outcomes_module:
        primary_outcomes = outcomes_module.get("primaryOutcomes", [])
        secondary_outcomes = outcomes_module.get("secondaryOutcomes", [])
        for outcome in primary_outcomes + secondary_outcomes:
            if isinstance(outcome, dict):
                outcomes.append({
                    "measure": outcome.get("measure"),
                    "description": outcome.get("description"),
                    "type": "primary" if outcome in primary_outcomes else "secondary"
                })
    
    # Extract conditions (handle both string and dict formats)
    conditions = []
    conditions_module = protocol.get("conditionsModule", {})
    if conditions_module:
        conditions_list = conditions_module.get("conditions", [])
        for c in conditions_list:
            if isinstance(c, str):
                conditions.append(c)
            elif isinstance(c, dict):
                conditions.append(c.get("name", ""))
    
    # Extract interventions (handle both string and dict formats)
    interventions = []
    arms_interventions = protocol.get("armsInterventionsModule", {})
    if arms_interventions:
        interventions_list = arms_interventions.get("interventions", [])
        for i in interventions_list:
            if isinstance(i, str):
                interventions.append({"name": i, "type": "Unknown"})
            elif isinstance(i, dict):
                interventions.append({
                    "name": i.get("name", ""),
                    "type": i.get("type", "Unknown")
                })
    
    return {
        "nct_id": identification.get("nctId"),
        "title": identification.get("briefTitle"),
        "official_title": identification.get("officialTitle"),
        "status": status.get("overallStatus"),
        "phase": design.get("phases", []),
        "study_type": design.get("studyType"),
        "start_date": status.get("startDateStruct", {}).get("date") if isinstance(status.get("startDateStruct"), dict) else None,
        "completion_date": status.get("completionDateStruct", {}).get("date") if isinstance(status.get("completionDateStruct"), dict) else None,
        "principal_investigator": pi_info,
        "outcome_measures": outcomes,
        "conditions": conditions,
        "interventions": interventions
    }


async def search_pgx_trials(
    query_name: str,
    query_text: str,
    max_results: int = 100,
    status_filter: Optional[List[str]] = None
) -> List[Dict[str, Any]]:
    """
    Search ClinicalTrials.gov for PGx studies.
    
    Args:
        query_name: Name of the query (for logging)
        query_text: Search query text
        max_results: Maximum number of trials to fetch
        status_filter: Filter by status (e.g., ["COMPLETED"])
    
    Returns:
        List of extracted trial information
    """
    print(f"\n🔍 Searching ClinicalTrials.gov: {query_name}")
    print(f"   Query: {query_text}")
    
    # Build query parameters
    params = {
        "query.term": query_text,
        "format": "json",
        "pageSize": 100  # Max per request
    }
    
    if status_filter:
        params["filter.overallStatus"] = ",".join(status_filter)
    
    trials: List[Dict[str, Any]] = []
    page_token: Optional[str] = None
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            while len(trials) < max_results:
                if page_token:
                    params["pageToken"] = page_token
                
                response = await client.get(CLINICAL_TRIALS_BASE_URL, params=params)
                response.raise_for_status()
                data = response.json()
                
                studies = data.get("studies", [])
                
                if not studies:
                    break
                
                # Deduplicate by NCT ID
                nct_ids_seen = {
                    s.get("protocolSection", {}).get("identificationModule", {}).get("nctId")
                    for s in trials
                }
                new_studies = [
                    s for s in studies
                    if s.get("protocolSection", {}).get("identificationModule", {}).get("nctId") not in nct_ids_seen
                ]
                
                trials.extend(new_studies)
                
                # Check for next page
                next_page_token = data.get("nextPageToken")
                if not next_page_token:
                    break
                page_token = next_page_token
                
                # Rate limiting: 2 req/sec
                await asyncio.sleep(0.5)
        
        print(f"   ✅ Found {len(trials)} trials")
        
        # Extract relevant information
        extracted_trials = [extract_trial_info(s) for s in trials]
        
        # Filter out None NCT IDs (invalid studies)
        extracted_trials = [t for t in extracted_trials if t.get("nct_id")]
        
        print(f"   ✅ Extracted {len(extracted_trials)} valid trials")
        return extracted_trials[:max_results]
        
    except Exception as e:
        print(f"   ❌ Error searching ClinicalTrials.gov: {e}")
        import traceback
        traceback.print_exc()
        return []


async def main():
    """Main execution function."""
    print("=" * 80)
    print("CLINICALTRIALS.GOV PGX SEARCH")
    print("=" * 80)
    print(f"Timestamp: {datetime.now().isoformat()}")
    print(f"Queries: {len(PGX_QUERIES)}")
    
    all_results = {}
    
    # Search each query
    for query_config in PGX_QUERIES:
        query_name = query_config["name"]
        query_text = query_config["query"]
        
        # Focus on COMPLETED studies for validation data
        trials = await search_pgx_trials(
            query_name=query_name,
            query_text=query_text,
            max_results=100,
            status_filter=["COMPLETED"]  # Focus on completed studies
        )
        
        all_results[query_name] = {
            "query": query_text,
            "description": query_config["description"],
            "trials": trials,
            "count": len(trials)
        }
        
        # Rate limiting between queries
        await asyncio.sleep(1.0)
    
    # Summary
    total_trials = sum(r["count"] for r in all_results.values())
    print(f"\n{'=' * 80}")
    print(f"SUMMARY: Found {total_trials} total PGx trials across {len(PGX_QUERIES)} queries")
    print(f"{'=' * 80}")
    
    for query_name, result in all_results.items():
        print(f"  {query_name}: {result['count']} trials")
    
    # Save results
    output_file = Path(__file__).parent / "clinicaltrials_pgx_results.json"
    output_data = {
        "timestamp": datetime.now().isoformat(),
        "queries": all_results,
        "summary": {
            "total_trials": total_trials,
            "queries_searched": len(PGX_QUERIES)
        }
    }
    
    with open(output_file, "w") as f:
        json.dump(output_data, f, indent=2)
    
    print(f"\n✅ Results saved to: {output_file}")
    
    # Print sample trials (first 3 from each query)
    print(f"\n{'=' * 80}")
    print("SAMPLE TRIALS (First 3 from each query):")
    print(f"{'=' * 80}")
    
    for query_name, result in all_results.items():
        if result["trials"]:
            print(f"\n--- {query_name} ({result['count']} trials) ---")
            for trial in result["trials"][:3]:
                print(f"  NCT: {trial.get('nct_id')}")
                print(f"  Title: {trial.get('title', 'N/A')[:80]}...")
                print(f"  Status: {trial.get('status')}")
                if trial.get("principal_investigator"):
                    pi = trial["principal_investigator"]
                    print(f"  PI: {pi.get('name', 'N/A')} ({pi.get('email', 'N/A')})")
                print()


if __name__ == "__main__":
    asyncio.run(main())

