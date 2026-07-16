#!/usr/bin/env python3
"""
Merge RNA expression data into cohort JSON.

Since the cohort uses synthetic patient IDs (TCGAOV_ROW_XXXX) and expression
data uses real TCGA IDs (TCGA-XX-XXXX), we'll add expression data where we
can match or create a mapping file.

For now, this script:
1. Loads expression data
2. Creates a mapping file for manual/automated matching
3. Optionally adds expression to cohort if TCGA IDs are found in original data
"""

import argparse
import json
from pathlib import Path
from typing import Dict, List, Any, Optional

def load_expression_data(expr_path: Path) -> Dict[str, Dict[str, float]]:
    """Load expression data from JSON file."""
    with open(expr_path) as f:
        return json.load(f)

def load_cohort(cohort_path: Path) -> List[Dict[str, Any]]:
    """Load cohort JSON."""
    with open(cohort_path) as f:
        return json.load(f)

def create_patient_mapping(
    cohort: List[Dict[str, Any]],
    expression_data: Dict[str, Dict[str, float]]
) -> Dict[str, str]:
    """
    Try to create a mapping from cohort patient IDs to TCGA patient IDs.
    
    Returns:
        Dict mapping cohort_patient_id -> tcga_patient_id
    """
    mapping = {}
    
    # Strategy 1: Check if original data has TCGA IDs
    # (This would require checking the original data source)
    
    # Strategy 2: For now, create a placeholder mapping
    # In production, this would match by mutations or other criteria
    
    tcga_patients = list(expression_data.keys())
    cohort_patients = [p.get("patient_id") for p in cohort]
    
    print(f"Cohort patients: {len(cohort_patients)}")
    print(f"TCGA patients with expression: {len(tcga_patients)}")
    print(f"\nNote: Manual matching needed between:")
    print(f"  Cohort IDs: {cohort_patients[:5]}...")
    print(f"  TCGA IDs: {tcga_patients[:5]}...")
    
    return mapping

def add_expression_to_cohort(
    cohort: List[Dict[str, Any]],
    expression_data: Dict[str, Dict[str, float]],
    mapping: Optional[Dict[str, str]] = None
) -> List[Dict[str, Any]]:
    """
    Add expression data to cohort patients.
    
    If mapping is provided, uses it. Otherwise, tries to match by patient ID patterns.
    """
    updated_cohort = []
    
    for patient in cohort:
        updated_patient = dict(patient)
        
        # Initialize biomarkers if missing
        if "biomarkers" not in updated_patient:
            updated_patient["biomarkers"] = {}
        
        # Try to find matching TCGA patient
        cohort_id = patient.get("patient_id", "")
        tcga_id = None
        
        if mapping and cohort_id in mapping:
            tcga_id = mapping[cohort_id]
        else:
            # Try to extract TCGA ID from cohort ID or other fields
            # For now, we'll leave expression empty and create a mapping file
            pass
        
        # Add expression if we found a match
        if tcga_id and tcga_id in expression_data:
            updated_patient["biomarkers"]["expression"] = expression_data[tcga_id]
        else:
            # Initialize empty expression dict (will be filled later)
            updated_patient["biomarkers"]["expression"] = {}
        
        updated_cohort.append(updated_patient)
    
    return updated_cohort

def main():
    parser = argparse.ArgumentParser(description="Merge RNA expression data into cohort")
    parser.add_argument(
        "--cohort",
        type=str,
        default="oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/data/tcga_ov_469_runner_contract.json",
        help="Path to cohort JSON file"
    )
    parser.add_argument(
        "--expression",
        type=str,
        default="oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/data/tcga_ov_expression_data.json",
        help="Path to expression data JSON file"
    )
    parser.add_argument(
        "--output",
        type=str,
        default="oncology-coPilot/oncology-backend-minimal/therapy_fit_validation/data/tcga_ov_469_runner_contract_with_expression.json",
        help="Output path for cohort with expression"
    )
    parser.add_argument(
        "--mapping",
        type=str,
        help="Optional mapping file (JSON: {cohort_id: tcga_id})"
    )
    args = parser.parse_args()
    
    # Load data
    print(f"Loading cohort from {args.cohort}...")
    cohort = load_cohort(Path(args.cohort))
    print(f"  Loaded {len(cohort)} patients")
    
    print(f"\nLoading expression data from {args.expression}...")
    expression_data = load_expression_data(Path(args.expression))
    print(f"  Loaded expression for {len(expression_data)} TCGA patients")
    
    # Load mapping if provided
    mapping = None
    if args.mapping:
        with open(args.mapping) as f:
            mapping = json.load(f)
        print(f"\nLoaded mapping: {len(mapping)} patient pairs")
    
    # Create mapping if not provided
    if not mapping:
        print("\nCreating patient mapping...")
        mapping = create_patient_mapping(cohort, expression_data)
        
        # Save mapping for manual review
        mapping_path = Path(args.output).parent / "patient_id_mapping.json"
        with open(mapping_path, "w") as f:
            json.dump({
                "cohort_patients": len(cohort),
                "tcga_patients": len(expression_data),
                "mapping": mapping,
                "note": "Manual matching needed between cohort IDs and TCGA IDs"
            }, f, indent=2)
        print(f"  Saved mapping template to {mapping_path}")
    
    # Add expression to cohort
    print("\nAdding expression data to cohort...")
    updated_cohort = add_expression_to_cohort(cohort, expression_data, mapping)
    
    # Count patients with expression
    with_expr = sum(1 for p in updated_cohort if p.get("biomarkers", {}).get("expression"))
    print(f"  Patients with expression data: {with_expr}/{len(updated_cohort)}")
    
    # Save updated cohort
    print(f"\nSaving updated cohort to {args.output}...")
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w") as f:
        json.dump(updated_cohort, f, indent=2)
    print(f"  Saved {len(updated_cohort)} patients")
    
    print("\n✅ Done!")
    print(f"\nNext steps:")
    print(f"  1. Review {Path(args.output).parent / 'patient_id_mapping.json'}")
    print(f"  2. Create proper mapping between cohort IDs and TCGA IDs")
    print(f"  3. Rerun this script with --mapping to merge expression data")

if __name__ == "__main__":
    main()
