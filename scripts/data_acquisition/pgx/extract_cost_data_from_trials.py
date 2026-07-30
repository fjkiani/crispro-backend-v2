#!/usr/bin/env python3
"""
Extract cost-effectiveness data from ClinicalTrials.gov PGx results.

This script identifies trials with cost-effectiveness outcomes and extracts:
- Cost savings per patient
- Total cost savings
- Hospitalization costs
- Cost-effectiveness ratios

Note: ClinicalTrials.gov typically doesn't publish results, so this script
identifies trials that MEASURED cost outcomes (not necessarily published them).
"""

import json
import sys
from typing import Dict, List, Any
from pathlib import Path

def extract_cost_data_from_trials(input_file: str, output_file: str):
    """Extract cost data from ClinicalTrials.gov PGx results."""
    
    print(f"📊 Loading ClinicalTrials.gov results from: {input_file}")
    with open(input_file, 'r') as f:
        data = json.load(f)
    
    results = {
        "timestamp": data.get("timestamp"),
        "trials_with_cost_outcomes": [],
        "trials_with_cost_keywords": [],
        "summary": {
            "n_trials_with_cost_outcomes": 0,
            "n_trials_with_cost_keywords": 0,
            "completed_trials": []
        }
    }
    
    # Process each query
    for query_name, query_data in data.get("queries", {}).items():
        trials = query_data.get("trials", [])
        
        for trial in trials:
            nct_id = trial.get("nct_id", "N/A")
            title = trial.get("title", "")
            status = trial.get("status", "")
            outcomes = trial.get("outcome_measures", [])
            
            # Check if trial has cost-related outcomes
            has_cost_outcome = False
            cost_outcomes = []
            
            for outcome in outcomes:
                measure = outcome.get("measure", "").lower()
                description = outcome.get("description", "").lower() if outcome.get("description") else ""
                
                cost_keywords = ["cost", "economic", "saving", "hospitalization", "qaly", "cost-effectiveness"]
                if any(keyword in measure or keyword in description for keyword in cost_keywords):
                    has_cost_outcome = True
                    cost_outcomes.append(outcome)
            
            # Check title/description for cost keywords
            title_lower = title.lower()
            cost_keywords_in_title = any(keyword in title_lower for keyword in ["cost", "economic", "saving", "cost-saving", "cost-effectiveness"])
            
            trial_data = {
                "nct_id": nct_id,
                "title": title,
                "status": status,
                "phase": trial.get("phase", []),
                "start_date": trial.get("start_date", "N/A"),
                "completion_date": trial.get("completion_date", "N/A"),
                "principal_investigator": trial.get("principal_investigator", {}),
                "has_cost_outcome": has_cost_outcome,
                "cost_outcomes": cost_outcomes,
                "has_cost_keywords_in_title": cost_keywords_in_title
            }
            
            if has_cost_outcome:
                results["trials_with_cost_outcomes"].append(trial_data)
                print(f"   ✅ {nct_id}: Has cost-related outcome measures")
            elif cost_keywords_in_title:
                results["trials_with_cost_keywords"].append(trial_data)
                print(f"   ⚠️  {nct_id}: Mentions cost in title but no explicit cost outcome")
            
            # Track completed trials (these are more likely to have published results)
            if status == "COMPLETED" and (has_cost_outcome or cost_keywords_in_title):
                results["summary"]["completed_trials"].append({
                    "nct_id": nct_id,
                    "title": title,
                    "completion_date": trial.get("completion_date", "N/A"),
                    "pi": trial.get("principal_investigator", {}).get("name", "N/A")
                })
    
    # Calculate summary
    results["summary"]["n_trials_with_cost_outcomes"] = len(results["trials_with_cost_outcomes"])
    results["summary"]["n_trials_with_cost_keywords"] = len(results["trials_with_cost_keywords"])
    
    # Save results
    print(f"\n💾 Saving extracted data to: {output_file}")
    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2)
    
    # Print summary
    print("\n" + "=" * 80)
    print("COST DATA EXTRACTION SUMMARY")
    print("=" * 80)
    print(f"\nTrials with cost-related outcome measures: {results['summary']['n_trials_with_cost_outcomes']}")
    print(f"Trials with cost keywords in title: {results['summary']['n_trials_with_cost_keywords']}")
    print(f"Completed trials (may have published results): {len(results['summary']['completed_trials'])}")
    
    if results["summary"]["completed_trials"]:
        print("\n📋 Completed Trials to Investigate for Cost Data:")
        for trial in results["summary"]["completed_trials"]:
            print(f"  - {trial['nct_id']}: {trial['title']}")
            print(f"    Completed: {trial['completion_date']}, PI: {trial['pi']}")
    
    return results

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Extract cost data from ClinicalTrials.gov PGx results")
    parser.add_argument("--input", default="clinicaltrials_pgx_results.json", help="Input ClinicalTrials.gov results JSON file")
    parser.add_argument("--output", default="pgx_cost_data.json", help="Output JSON file")
    
    args = parser.parse_args()
    
    # Resolve paths relative to script directory
    script_dir = Path(__file__).parent
    input_path = script_dir / args.input
    output_path = script_dir / args.output
    
    if not input_path.exists():
        print(f"❌ Error: Input file not found: {input_path}")
        sys.exit(1)
    
    try:
        extract_cost_data_from_trials(str(input_path), str(output_path))
        print(f"\n✅ Extraction complete! Results saved to: {output_path}")
        print("\n⚠️  Note: ClinicalTrials.gov typically doesn't publish results.")
        print("   To get actual cost data, you may need to:")
        print("   1. Contact Principal Investigators of completed trials")
        print("   2. Search for published papers from these trials")
        print("   3. Check trial results on ClinicalTrials.gov (if available)")
    except Exception as e:
        print(f"\n❌ Error during extraction: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)















