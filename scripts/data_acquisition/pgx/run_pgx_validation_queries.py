from typing import Optional
#!/usr/bin/env python3
"""
Run PGx validation queries using BioMed-MCP

This script runs comprehensive PGx validation queries to find:
1. Prevention rates and sensitivity/specificity metrics
2. Cost-effectiveness data
3. Clinical trial outcomes
4. Real-world evidence
"""
import os
import sys
import asyncio
import json
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any

# Add current directory to path
SCRIPT_DIR = Path(__file__).parent
sys.path.insert(0, str(SCRIPT_DIR))

# Load environment variables
from dotenv import load_dotenv
env_file = SCRIPT_DIR / ".env.biomed_mcp"
if env_file.exists():
    load_dotenv(env_file)
    print(f"✅ Loaded environment from {env_file}")
else:
    print(f"⚠️  No environment file found at {env_file}")
    print("   Please run: ./setup_biomed_mcp.sh")

try:
    from biomed_mcp_integration import PGxDataAcquisition
except ImportError as e:
    print(f"❌ Error importing PGxDataAcquisition: {e}")
    print("   Please ensure BioMed-MCP is set up: ./setup_biomed_mcp.sh")
    sys.exit(1)


# PGx validation queries based on PHARMA_CLAIMS_VALIDATION_STATUS.md
PGX_VALIDATION_QUERIES = [
    # Prevention rates and sensitivity
    {
        "type": "literature",
        "query": "pharmacogenomics DPYD toxicity prevention sensitivity specificity",
        "description": "DPYD toxicity prevention rates"
    },
    {
        "type": "literature",
        "query": "TPMT pharmacogenomics thiopurine toxicity prevention",
        "description": "TPMT toxicity prevention"
    },
    {
        "type": "literature",
        "query": "CYP2D6 pharmacogenomics drug metabolism prevention adverse events",
        "description": "CYP2D6 prevention rates"
    },
    {
        "type": "literature",
        "query": "pharmacogenomics cost-effectiveness healthcare savings",
        "description": "Cost-effectiveness studies"
    },
    {
        "type": "literature",
        "query": "pharmacogenomics clinical implementation real-world evidence",
        "description": "Real-world evidence"
    },
    # Clinical trials
    {
        "type": "trials",
        "condition": "cancer",
        "intervention": "pharmacogenomic testing",
        "description": "PGx trials in cancer"
    },
    {
        "type": "trials",
        "condition": "cardiovascular disease",
        "intervention": "pharmacogenomics",
        "description": "PGx trials in cardiovascular disease"
    },
    {
        "type": "trials",
        "condition": "psychiatric disorders",
        "intervention": "pharmacogenomic testing",
        "description": "PGx trials in psychiatry"
    }
]


async def run_validation_queries(
    output_dir: Path,
    max_queries: Optional[int] = None
) -> List[Dict[str, Any]]:
    """
    Run all PGx validation queries
    
    Args:
        output_dir: Directory to save results
        max_queries: Maximum number of queries to run (None = all)
        
    Returns:
        List of results
    """
    print("🚀 Starting PGx validation queries using BioMed-MCP...")
    print(f"📁 Output directory: {output_dir}")
    print(f"📊 Total queries: {len(PGX_VALIDATION_QUERIES)}")
    if max_queries:
        print(f"⚠️  Limiting to first {max_queries} queries")
    print()
    
    # Initialize acquisition
    print("🔧 Initializing BioMed-MCP agents...")
    acquisition = PGxDataAcquisition()
    print("✅ Agents initialized")
    print()
    
    results = []
    queries_to_run = PGX_VALIDATION_QUERIES[:max_queries] if max_queries else PGX_VALIDATION_QUERIES
    
    for i, query_config in enumerate(queries_to_run, 1):
        print(f"[{i}/{len(queries_to_run)}] Running: {query_config['description']}")
        
        try:
            if query_config["type"] == "literature":
                result = await acquisition.search_pgx_literature(
                    query=query_config["query"],
                    max_papers=20,
                    include_fulltext=True
                )
                result["query_config"] = query_config
                results.append(result)
                
            elif query_config["type"] == "trials":
                result = await acquisition.search_pgx_trials(
                    condition=query_config["condition"],
                    intervention=query_config.get("intervention"),
                    max_studies=20,
                    analyze_patterns=True
                )
                result["query_config"] = query_config
                results.append(result)
            
            print(f"   ✅ Completed")
            
        except Exception as e:
            print(f"   ❌ Error: {e}")
            results.append({
                "query_config": query_config,
                "error": str(e),
                "status": "error",
                "timestamp": datetime.now().isoformat()
            })
        
        # Small delay to avoid rate limits
        await asyncio.sleep(2)
        print()
    
    # Save results
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = output_dir / f"pgx_validation_results_{timestamp}.json"
    
    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2)
    
    print(f"✅ Results saved to: {output_file}")
    print(f"📊 Total results: {len(results)}")
    
    # Summary
    successful = sum(1 for r in results if r.get("status") == "success")
    failed = len(results) - successful
    print(f"   ✅ Successful: {successful}")
    print(f"   ❌ Failed: {failed}")
    
    return results


async def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Run PGx validation queries using BioMed-MCP"
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="biomed_mcp_output",
        help="Output directory for results"
    )
    parser.add_argument(
        "--max-queries",
        type=int,
        default=None,
        help="Maximum number of queries to run (for testing)"
    )
    
    args = parser.parse_args()
    
    # Create output directory
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Run queries
    results = await run_validation_queries(
        output_dir=output_dir,
        max_queries=args.max_queries
    )
    
    print("\n✅ All queries completed!")


if __name__ == "__main__":
    asyncio.run(main())















