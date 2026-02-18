"""
BioMed-MCP Integration for PGx Validation Data Acquisition

This module provides a unified interface to BioMed-MCP agents for PGx validation,
supporting both Azure OpenAI and standard OpenAI API.
"""
import os
import sys
import asyncio
import json
from pathlib import Path
from typing import Dict, Any, List, Optional
from datetime import datetime
from dotenv import load_dotenv

# Add BioMed-MCP to path
biomed_mcp_path = Path(__file__).parent.parent / "mcp_servers" / "BioMed-MCP"
sys.path.insert(0, str(biomed_mcp_path))

# Load environment variables from BioMed-MCP .env file (if it exists)
biomed_env_file = biomed_mcp_path / ".env"
if biomed_env_file.exists():
    load_dotenv(biomed_env_file)
    print(f"✅ Loaded environment from: {biomed_env_file}")
else:
    # Also try loading from pgx directory .env.biomed_mcp
    pgx_env_file = Path(__file__).parent / ".env.biomed_mcp"
    if pgx_env_file.exists():
        load_dotenv(pgx_env_file)
        print(f"✅ Loaded environment from: {pgx_env_file}")
    else:
        print("⚠️  No .env file found. Please configure environment variables.")
        print(f"   Expected locations:")
        print(f"   - {biomed_env_file}")
        print(f"   - {pgx_env_file}")

try:
    from biomed_agents import PubMedAgent, ClinicalTrialsAgent
    print("✅ Successfully imported BioMed-MCP agents")
except ImportError as e:
    print(f"❌ Error importing BioMed-MCP agents: {e}")
    print("Please ensure BioMed-MCP is installed and dependencies are met.")
    print(f"BioMed-MCP path: {biomed_mcp_path}")
    sys.exit(1)


class PGxDataAcquisition:
    """
    PGx-specific data acquisition using BioMed-MCP agents
    
    This class provides a simplified interface to BioMed-MCP for PGx validation queries.
    Supports both standard OpenAI and Azure OpenAI.
    """
    
    def __init__(self):
        """Initialize PGx data acquisition with BioMed-MCP agents"""
        # Check for required environment variables
        if not os.getenv("AZURE_OPENAI_ENDPOINT") and not os.getenv("OPENAI_API_KEY"):
            raise ValueError(
                "OpenAI/Azure configuration required. Please set OPENAI_API_KEY or "
                "AZURE_OPENAI_API_KEY in the .env file."
            )
        
        # Initialize agents
        print("Initializing BioMed-MCP agents...")
        self.pubmed_agent = PubMedAgent()
        self.clinical_agent = ClinicalTrialsAgent()
        print("✅ BioMed-MCP agents initialized")
    
    async def search_pgx_literature(
        self,
        query: str,
        max_papers: int = 20,
        include_fulltext: bool = True
    ) -> Dict[str, Any]:
        """
        Search PubMed for PGx-related literature
        """
        print(f"Searching PubMed for: {query}")
        
        try:
            result = await self.pubmed_agent.search_literature(
                query=query,
                max_papers=max_papers,
                include_fulltext=include_fulltext,
                thread_id=f"pgx_lit_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            )
            
            return {
                "query": query,
                "timestamp": datetime.now().isoformat(),
                "result": result,
                "status": "success"
            }
        except Exception as e:
            return {
                "query": query,
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
                "status": "error"
            }
    
    async def search_pgx_trials(
        self,
        condition: str,
        intervention: Optional[str] = None,
        max_studies: int = 20,
        analyze_patterns: bool = True
    ) -> Dict[str, Any]:
        """
        Search ClinicalTrials.gov for PGx-related trials
        """
        # Build condition query
        if intervention:
            condition_query = f"{condition} AND {intervention}"
        else:
            condition_query = f"{condition} AND (pharmacogenomics OR pharmacogenetics OR PGx)"
        
        print(f"Searching ClinicalTrials.gov for: {condition_query}")
        
        try:
            result = await self.clinical_agent.research_condition(
                condition=condition_query,
                max_studies=max_studies,
                analyze_patterns=analyze_patterns,
                thread_id=f"pgx_trials_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            )
            
            return {
                "condition": condition,
                "intervention": intervention,
                "timestamp": datetime.now().isoformat(),
                "result": result,
                "status": "success"
            }
        except Exception as e:
            return {
                "condition": condition,
                "intervention": intervention,
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
                "status": "error"
            }
    
    async def get_paper_insights(
        self,
        pmid: str
    ) -> Dict[str, Any]:
        """
        Get detailed insights from a specific paper
        """
        print(f"Analyzing paper: {pmid}")
        
        try:
            result = await self.pubmed_agent.get_paper_insights(
                pmid=pmid,
                thread_id=f"paper_{pmid}"
            )
            
            return {
                "pmid": pmid,
                "timestamp": datetime.now().isoformat(),
                "result": result,
                "status": "success"
            }
        except Exception as e:
            return {
                "pmid": pmid,
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
                "status": "error"
            }
    
    async def analyze_trial_details(
        self,
        nct_id: str
    ) -> Dict[str, Any]:
        """
        Analyze a specific clinical trial in detail
        """
        print(f"Analyzing trial: {nct_id}")
        
        try:
            result = await self.clinical_agent.analyze_trial_details(
                nct_id=nct_id,
                thread_id=f"trial_{nct_id}"
            )
            
            return {
                "nct_id": nct_id,
                "timestamp": datetime.now().isoformat(),
                "result": result,
                "status": "success"
            }
        except Exception as e:
            return {
                "nct_id": nct_id,
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
                "status": "error"
            }


async def main():
    """Example usage of PGx data acquisition"""
    import argparse
    
    parser = argparse.ArgumentParser(description="PGx Data Acquisition using BioMed-MCP")
    parser.add_argument("--query", type=str, help="PubMed search query")
    parser.add_argument("--condition", type=str, help="ClinicalTrials.gov condition")
    parser.add_argument("--intervention", type=str, help="ClinicalTrials.gov intervention")
    parser.add_argument("--pmid", type=str, help="PubMed ID for paper analysis")
    parser.add_argument("--nct-id", type=str, help="NCT ID for trial analysis")
    parser.add_argument("--output", type=str, default="pgx_mcp_results.json", help="Output file")
    
    args = parser.parse_args()
    
    # Initialize acquisition
    acquisition = PGxDataAcquisition()
    
    results = []
    
    # Run searches based on arguments
    if args.query:
        result = await acquisition.search_pgx_literature(
            query=args.query,
            max_papers=20,
            include_fulltext=True
        )
        results.append(result)
    
    if args.condition:
        result = await acquisition.search_pgx_trials(
            condition=args.condition,
            intervention=args.intervention,
            max_studies=20,
            analyze_patterns=True
        )
        results.append(result)
    
    if args.pmid:
        result = await acquisition.get_paper_insights(pmid=args.pmid)
        results.append(result)
    
    if args.nct_id:
        result = await acquisition.analyze_trial_details(nct_id=args.nct_id)
        results.append(result)
    
    # Save results
    if results:
        output_path = Path(args.output)
        with open(output_path, 'w') as f:
            json.dump(results, f, indent=2)
        print(f"\nResults saved to: {output_path}")
    
    print(f"Total results: {len(results)}")


if __name__ == "__main__":
    asyncio.run(main())
