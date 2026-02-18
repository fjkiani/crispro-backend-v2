#!/usr/bin/env python3
"""
Search PubMed for TIL (Tumor-Infiltrating Lymphocyte) studies in ovarian cancer.

Uses the direct API pattern from search_pubmed_pgx.py to search for:
- TIL density in ovarian cancer
- TIL counts (CD3+, CD8+, etc.)
- TIL location (intratumoral, stromal)
- TIL correlation with platinum response
"""

import asyncio
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime
import httpx

PUBMED_BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

# TIL search queries for ovarian cancer
TIL_QUERIES = [
    {
        "name": "TIL_density_ovarian",
        "query": '("tumor-infiltrating lymphocyte" OR "TIL" OR "tumor infiltrating lymphocyte") AND ("ovarian cancer" OR "ovarian carcinoma" OR "OC" OR "HGSOC") AND (density OR count OR "CD3" OR "CD8")',
        "description": "TIL density and counts in ovarian cancer"
    },
    {
        "name": "TIL_platinum_response",
        "query": '("tumor-infiltrating lymphocyte" OR "TIL") AND ("ovarian cancer" OR "ovarian carcinoma") AND ("platinum response" OR "platinum resistance" OR "platinum sensitive" OR "platinum resistant" OR "PFI" OR "progression-free interval")',
        "description": "TIL correlation with platinum response in ovarian cancer"
    },
    {
        "name": "TIL_TCGA_OV",
        "query": '("tumor-infiltrating lymphocyte" OR "TIL") AND ("TCGA-OV" OR "TCGA OV" OR "The Cancer Genome Atlas ovarian")',
        "description": "TIL data in TCGA-OV cohort"
    },
    {
        "name": "TIL_location_ovarian",
        "query": '("tumor-infiltrating lymphocyte" OR "TIL") AND ("ovarian cancer" OR "ovarian carcinoma") AND ("intratumoral" OR "stromal" OR "tumor stroma" OR "tumor microenvironment")',
        "description": "TIL location (intratumoral vs stromal) in ovarian cancer"
    },
    {
        "name": "TIL_CD3_CD8_ovarian",
        "query": '("CD3" OR "CD8" OR "CD4") AND ("tumor-infiltrating lymphocyte" OR "TIL") AND ("ovarian cancer" OR "ovarian carcinoma")',
        "description": "CD3+, CD8+, CD4+ TIL counts in ovarian cancer"
    }
]


def parse_pubmed_xml(xml_text: str) -> List[Dict[str, Any]]:
    """Parse PubMed XML response and extract study details."""
    try:
        root = ET.fromstring(xml_text)
        articles = []
        
        # Default namespace handling
        ns = {"": "http://www.ncbi.nlm.nih.gov"}
        
        # Find all PubmedArticle elements
        article_elements = root.findall(".//PubmedArticle", ns)
        if not article_elements:
            article_elements = root.findall(".//PubmedArticle")
        
        for article in article_elements:
            # Extract PMID
            pmid_elem = article.find(".//PMID", ns)
            if pmid_elem is None:
                pmid_elem = article.find(".//PMID")
            pmid = pmid_elem.text if pmid_elem is not None else None
            
            if not pmid:
                continue
            
            # Extract title
            title_elem = article.find(".//ArticleTitle", ns)
            if title_elem is None:
                title_elem = article.find(".//ArticleTitle")
            title = title_elem.text if title_elem is not None else "N/A"
            
            # Extract abstract
            abstract_elems = article.findall(".//AbstractText", ns)
            if not abstract_elems:
                abstract_elems = article.findall(".//AbstractText")
            abstract = " ".join([elem.text for elem in abstract_elems if elem.text])
            
            # Extract publication date
            pub_date_elem = article.find(".//PubDate", ns)
            if pub_date_elem is None:
                pub_date_elem = article.find(".//PubDate")
            pub_date = None
            if pub_date_elem is not None:
                year_elem = pub_date_elem.find("Year", ns)
                if year_elem is None:
                    year_elem = pub_date_elem.find("Year")
                month_elem = pub_date_elem.find("Month", ns)
                if month_elem is None:
                    month_elem = pub_date_elem.find("Month")
                if year_elem is not None:
                    year = year_elem.text
                    month = month_elem.text if month_elem is not None else "01"
                    pub_date = f"{year}-{month.zfill(2)}"
            
            # Extract journal
            journal_elem = article.find(".//Journal/Title", ns)
            if journal_elem is None:
                journal_elem = article.find(".//Journal/Title")
            journal = journal_elem.text if journal_elem is not None else "N/A"
            
            articles.append({
                "pmid": pmid,
                "title": title,
                "abstract": abstract,  # Keep full abstract for extraction
                "publication_date": pub_date,
                "journal": journal
            })
        
        return articles
        
    except ET.ParseError as e:
        print(f"⚠️ Error parsing PubMed XML: {e}")
        return []
    except Exception as e:
        print(f"⚠️ Unexpected error parsing PubMed XML: {e}")
        return []


async def search_pubmed_til(
    query_name: str,
    query_text: str,
    max_results: int = 100,
    retry_count: int = 3
) -> List[Dict[str, Any]]:
    """
    Search PubMed for TIL studies.
    
    Args:
        query_name: Name of the query (for logging)
        query_text: Search query text
        max_results: Maximum number of results to fetch
        retry_count: Number of retry attempts
    
    Returns:
        List of extracted study information
    """
    print(f"\n🔍 Searching PubMed: {query_name}")
    print(f"   Query: {query_text}")
    
    for attempt in range(retry_count):
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                # Step 1: Search for PMIDs
                search_url = f"{PUBMED_BASE_URL}/esearch.fcgi"
                search_params = {
                    "db": "pubmed",
                    "term": query_text,
                    "retmax": max_results,
                    "retmode": "json",
                    "sort": "pub_date",  # Most recent first
                    "datetype": "pdat",
                    "mindate": "2010",  # Last 15 years (TIL research more recent)
                    "maxdate": "2024"
                }
                
                search_response = await client.get(search_url, params=search_params)
                search_response.raise_for_status()
                search_data = search_response.json()
                
                pmids = search_data.get("esearchresult", {}).get("idlist", [])
                
                if not pmids:
                    print(f"   ⚠️ No results found")
                    return []
                
                print(f"   ✅ Found {len(pmids)} PMIDs")
                
                # Step 2: Fetch paper details (XML format)
                fetch_url = f"{PUBMED_BASE_URL}/efetch.fcgi"
                fetch_params = {
                    "db": "pubmed",
                    "id": ",".join(pmids),
                    "retmode": "xml"
                }
                
                fetch_response = await client.get(fetch_url, params=fetch_params)
                fetch_response.raise_for_status()
                
                # Parse XML
                articles = parse_pubmed_xml(fetch_response.text)
                
                print(f"   ✅ Extracted {len(articles)} studies")
                return articles
                
        except httpx.HTTPStatusError as e:
            if attempt < retry_count - 1:
                wait_time = 2.0 * (attempt + 1)
                print(f"   ⚠️ HTTP error (attempt {attempt + 1}/{retry_count}): {e.response.status_code}, retrying in {wait_time}s...")
                await asyncio.sleep(wait_time)
                continue
            else:
                print(f"   ❌ HTTP error after {retry_count} attempts: {e.response.status_code}")
                return []
                
        except Exception as e:
            if attempt < retry_count - 1:
                wait_time = 2.0 * (attempt + 1)
                print(f"   ⚠️ Error (attempt {attempt + 1}/{retry_count}): {e}, retrying in {wait_time}s...")
                await asyncio.sleep(wait_time)
                continue
            else:
                print(f"   ❌ Error after {retry_count} attempts: {e}")
                return []
    
    return []


async def main():
    """Main execution function."""
    print("=" * 80)
    print("PUBMED TIL SEARCH - OVARIAN CANCER")
    print("=" * 80)
    print(f"Timestamp: {datetime.now().isoformat()}")
    print(f"Queries: {len(TIL_QUERIES)}")
    
    all_results = {}
    
    # Search each query
    for query_config in TIL_QUERIES:
        query_name = query_config["name"]
        query_text = query_config["query"]
        
        studies = await search_pubmed_til(
            query_name=query_name,
            query_text=query_text,
            max_results=100
        )
        
        all_results[query_name] = {
            "query": query_text,
            "description": query_config["description"],
            "studies": studies,
            "count": len(studies)
        }
        
        # Rate limiting between queries (PubMed recommends 3 req/sec)
        await asyncio.sleep(0.4)
    
    # Summary
    total_studies = sum(r["count"] for r in all_results.values())
    print(f"\n{'=' * 80}")
    print(f"SUMMARY: Found {total_studies} total TIL studies across {len(TIL_QUERIES)} queries")
    print(f"{'=' * 80}")
    
    for query_name, result in all_results.items():
        print(f"  {query_name}: {result['count']} studies")
    
    # Save results
    script_dir = Path(__file__).parent
    output_file = script_dir / "til_pubmed_results.json"
    output_data = {
        "timestamp": datetime.now().isoformat(),
        "queries": all_results,
        "summary": {
            "total_studies": total_studies,
            "queries_searched": len(TIL_QUERIES)
        }
    }
    
    with open(output_file, "w") as f:
        json.dump(output_data, f, indent=2)
    
    print(f"\n✅ Results saved to: {output_file}")
    
    # Print sample studies (first 3 from each query)
    print(f"\n{'=' * 80}")
    print("SAMPLE STUDIES (First 3 from each query):")
    print(f"{'=' * 80}")
    
    for query_name, result in all_results.items():
        if result["studies"]:
            print(f"\n--- {query_name} ({result['count']} studies) ---")
            for study in result["studies"][:3]:
                print(f"  PMID: {study.get('pmid')}")
                print(f"  Title: {study.get('title', 'N/A')[:80]}...")
                print(f"  Journal: {study.get('journal', 'N/A')}")
                print(f"  Date: {study.get('publication_date', 'N/A')}")
                if study.get('abstract'):
                    print(f"  Abstract preview: {study['abstract'][:150]}...")
                print()


if __name__ == "__main__":
    asyncio.run(main())
