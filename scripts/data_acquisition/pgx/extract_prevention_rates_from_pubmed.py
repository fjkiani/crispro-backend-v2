#!/usr/bin/env python3
"""
Extract prevention rates and toxicity reduction data from PubMed PGx results.

This script parses PubMed abstracts and extracts:
- Prevention rates (% of toxicities prevented)
- Toxicity reduction rates (% reduction in severe toxicities)
- Hospitalization reduction rates (% reduction in hospitalizations)
- Sample sizes (N)

Output: JSON file with extracted prevention rates for DPYD, TPMT, UGT1A1.
"""

import json
import re
import sys
from typing import Dict, List, Any, Optional
from pathlib import Path

def extract_percentage(text: str, pattern: str) -> Optional[float]:
    """Extract percentage value from text using regex pattern."""
    match = re.search(pattern, text, re.IGNORECASE)
    if match:
        try:
            return float(match.group(1))
        except (ValueError, IndexError):
            return None
    return None

def extract_number(text: str, pattern: str) -> Optional[int]:
    """Extract number value from text using regex pattern."""
    match = re.search(pattern, text, re.IGNORECASE)
    if match:
        try:
            return int(match.group(1).replace(',', ''))
        except (ValueError, IndexError):
            return None
    return None

def extract_prevention_data(abstract: str, title: str) -> Dict[str, Any]:
    """
    Extract prevention rates, toxicity reduction, and sample size from abstract/title.
    
    Returns dict with extracted values or None if not found.
    """
    if not abstract or abstract == 'N/A':
        return {}
    
    text = f"{title} {abstract}".lower()
    
    extracted = {}
    
    # Extract prevention rate (% prevented)
    prevention_patterns = [
        r'prevent[ed|ion|ing].*?(\d+(?:\.\d+)?)\s*%',
        r'(\d+(?:\.\d+)?)\s*%.*?prevent[ed|ion|ing]',
        r'reduction.*?(\d+(?:\.\d+)?)\s*%.*?toxicit',
        r'toxicit.*?(\d+(?:\.\d+)?)\s*%.*?reduction',
    ]
    
    for pattern in prevention_patterns:
        value = extract_percentage(text, pattern)
        if value:
            extracted['prevention_rate'] = value / 100.0  # Convert to 0-1 scale
            break
    
    # Extract toxicity reduction (% reduction)
    toxicity_reduction_patterns = [
        r'toxicit.*?reduction.*?(\d+(?:\.\d+)?)\s*%',
        r'reduction.*?(\d+(?:\.\d+)?)\s*%.*?severe.*?toxicit',
        r'(\d+(?:\.\d+)?)\s*%.*?reduction.*?toxicit',
    ]
    
    for pattern in toxicity_reduction_patterns:
        value = extract_percentage(text, pattern)
        if value:
            extracted['toxicity_reduction_percent'] = value
            break
    
    # Extract hospitalization reduction
    hospitalization_patterns = [
        r'hospitali[zs]ation.*?reduction.*?(\d+(?:\.\d+)?)\s*%',
        r'reduction.*?(\d+(?:\.\d+)?)\s*%.*?hospitali[zs]ation',
        r'(\d+(?:\.\d+)?)\s*%.*?reduction.*?hospitali[zs]ation',
    ]
    
    for pattern in hospitalization_patterns:
        value = extract_percentage(text, pattern)
        if value:
            extracted['hospitalization_reduction_percent'] = value
            break
    
    # Extract sample size (N)
    sample_size_patterns = [
        r'\bn\s*=\s*(\d+(?:,\d+)?)',
        r'(\d+(?:,\d+)?)\s*patient',
        r'enrolled.*?(\d+(?:,\d+)?)',
    ]
    
    for pattern in sample_size_patterns:
        value = extract_number(text, pattern)
        if value:
            extracted['sample_size'] = value
            break
    
    # Extract sensitivity/specificity if mentioned
    sensitivity_pattern = r'sensitivit[yi].*?(\d+(?:\.\d+)?)\s*%'
    specificity_pattern = r'specificit[yi].*?(\d+(?:\.\d+)?)\s*%'
    
    sens_value = extract_percentage(text, sensitivity_pattern)
    if sens_value:
        extracted['sensitivity_percent'] = sens_value
    
    spec_value = extract_percentage(text, specificity_pattern)
    if spec_value:
        extracted['specificity_percent'] = spec_value
    
    return extracted

def extract_from_pubmed_results(input_file: str, output_file: str):
    """Extract prevention rates from PubMed PGx results."""
    
    print(f"📊 Loading PubMed results from: {input_file}")
    with open(input_file, 'r') as f:
        data = json.load(f)
    
    results = {
        "timestamp": data.get("timestamp"),
        "extracted_data": {
            "dpyd": [],
            "tpmt": [],
            "ugt1a1": []
        },
        "summary": {
            "dpyd": {"n_studies": 0, "n_patients_total": 0},
            "tpmt": {"n_studies": 0, "n_patients_total": 0},
            "ugt1a1": {"n_studies": 0, "n_patients_total": 0}
        }
    }
    
    # Process each query
    for query_name, query_data in data.get("queries", {}).items():
        gene = None
        if "dpyd" in query_name.lower():
            gene = "dpyd"
        elif "tpmt" in query_name.lower():
            gene = "tpmt"
        elif "ugt1a1" in query_name.lower() or "ugt" in query_name.lower():
            gene = "ugt1a1"
        
        if not gene:
            continue
        
        print(f"\n🔍 Processing {gene.upper()} studies...")
        
        studies = query_data.get("studies", [])
        for study in studies:
            pmid = study.get("pmid", "N/A")
            title = study.get("title", "")
            abstract = study.get("abstract", "")
            
            extracted = extract_prevention_data(abstract, title)
            
            if extracted:
                extracted_data = {
                    "pmid": pmid,
                    "title": title,
                    **extracted
                }
                results["extracted_data"][gene].append(extracted_data)
                print(f"   ✅ {pmid}: Extracted {len(extracted)} metrics")
            else:
                print(f"   ⚠️  {pmid}: No extractable metrics found")
    
    # Calculate summary statistics
    for gene in ["dpyd", "tpmt", "ugt1a1"]:
        studies = results["extracted_data"][gene]
        results["summary"][gene]["n_studies"] = len(studies)
        
        sample_sizes = [s.get("sample_size") for s in studies if s.get("sample_size")]
        if sample_sizes:
            results["summary"][gene]["n_patients_total"] = sum(sample_sizes)
        
        # Calculate mean prevention rates
        prevention_rates = [s.get("prevention_rate") for s in studies if s.get("prevention_rate")]
        if prevention_rates:
            results["summary"][gene]["prevention_rate_mean"] = sum(prevention_rates) / len(prevention_rates)
            results["summary"][gene]["prevention_rate_min"] = min(prevention_rates)
            results["summary"][gene]["prevention_rate_max"] = max(prevention_rates)
        
        toxicity_reductions = [s.get("toxicity_reduction_percent") for s in studies if s.get("toxicity_reduction_percent")]
        if toxicity_reductions:
            results["summary"][gene]["toxicity_reduction_mean"] = sum(toxicity_reductions) / len(toxicity_reductions)
    
    # Save results
    print(f"\n💾 Saving extracted data to: {output_file}")
    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2)
    
    # Print summary
    print("\n" + "=" * 80)
    print("EXTRACTION SUMMARY")
    print("=" * 80)
    for gene in ["dpyd", "tpmt", "ugt1a1"]:
        summary = results["summary"][gene]
        print(f"\n{gene.upper()}:")
        print(f"  Studies with extractable data: {summary['n_studies']}")
        print(f"  Total patients: {summary.get('n_patients_total', 'N/A')}")
        if 'prevention_rate_mean' in summary:
            print(f"  Mean prevention rate: {summary['prevention_rate_mean']:.1%}")
        if 'toxicity_reduction_mean' in summary:
            print(f"  Mean toxicity reduction: {summary['toxicity_reduction_mean']:.1f}%")
    
    return results

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="Extract prevention rates from PubMed PGx results")
    parser.add_argument("--input", default="pubmed_pgx_results.json", help="Input PubMed results JSON file")
    parser.add_argument("--output", default="pgx_prevention_rates.json", help="Output JSON file")
    
    args = parser.parse_args()
    
    # Resolve paths relative to script directory
    script_dir = Path(__file__).parent
    input_path = script_dir / args.input
    output_path = script_dir / args.output
    
    if not input_path.exists():
        print(f"❌ Error: Input file not found: {input_path}")
        sys.exit(1)
    
    try:
        extract_from_pubmed_results(str(input_path), str(output_path))
        print(f"\n✅ Extraction complete! Results saved to: {output_path}")
    except Exception as e:
        print(f"\n❌ Error during extraction: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)















