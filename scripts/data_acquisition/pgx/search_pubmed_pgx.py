#!/usr/bin/env python3
"""
Search PubMed for pharmacogenomics (PGx) studies.

Implements the search strategies documented in PGX_VALIDATION_EXECUTION_RESULTS.md
for finding PGx validation data (DPYD, TPMT, UGT1A1).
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


# PGx search queries from PGX_VALIDATION_EXECUTION_RESULTS.md
PGX_QUERIES = [
    {
        "name": "DPYD_fluoropyrimidine",
        "query": '(pharmacogenomics OR "PGx") AND (DPYD OR dihydropyrimidine dehydrogenase) AND (fluoropyrimidine OR 5-fluorouracil OR capecitabine) AND (toxicity OR adverse OR "dose adjustment")',
        "description": "DPYD pharmacogenomics for fluoropyrimidines with toxicity outcomes"
    },
    {
        "name": "TPMT_thiopurine",
        "query": '(pharmacogenomics OR "PGx") AND (TPMT OR thiopurine methyltransferase) AND (thiopurine OR 6-mercaptopurine OR azathioprine) AND (toxicity OR adverse)',
        "description": "TPMT pharmacogenomics for thiopurines with toxicity outcomes"
    },
    {
        "name": "UGT1A1_irinotecan",
        "query": '(pharmacogenomics OR "PGx") AND (UGT1A1 OR "UDP-glucuronosyltransferase") AND (irinotecan OR camptosar) AND (toxicity OR adverse)',
        "description": "UGT1A1 pharmacogenomics for irinotecan with toxicity outcomes"
    },
    {
        "name": "pre_treatment_screening",
        "query": '("pre-treatment screening" OR "prospective screening") AND (pharmacogenomics OR "PGx") AND (cancer OR oncology)',
        "description": "Pre-treatment PGx screening in oncology"
    }
]


def parse_pubmed_xml(xml_text: str) -> List[Dict[str, Any]]:
    """Parse PubMed XML response and extract study details."""
    try:
        root = ET.fromstring(xml_text)
        articles = []
        
        # PubMed XML uses default namespace, need to register it
        # The namespace is typically http://www.ncbi.nlm.nih.gov
        # But we'll search for common namespace patterns
        ns_map = {}
        for prefix, uri in root.attrib.items():
            if prefix.startswith('xmlns'):
                ns_map[prefix.replace('xmlns:', '')] = uri
        
        # Default namespace handling - PubMed XML typically uses no prefix
        # Try both with and without namespace
        ns = {"": "http://www.ncbi.nlm.nih.gov"}
        
        # Find all PubmedArticle elements (try both with and without namespace)
        article_elements = root.findall(".//PubmedArticle", ns)
        if not article_elements:
            # Try without namespace
            article_elements = root.findall(".//PubmedArticle")
        
        for article in article_elements:
            # Extract PMID (try both with and without namespace)
            pmid_elem = article.find(".//PMID", ns)
            if pmid_elem is None:
                pmid_elem = article.find(".//PMID")
            pmid = pmid_elem.text if pmid_elem is not None else None
            
            if not pmid:
                continue  # Skip articles without PMID
            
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
            
            # Extract publication types
            pub_types = []
            pub_type_elems = article.findall(".//PublicationType", ns)
            if not pub_type_elems:
                pub_type_elems = article.findall(".//PublicationType")
            for pub_type_elem in pub_type_elems:
                pub_type = pub_type_elem.text
                if pub_type:
                    pub_types.append(pub_type)
            
            # Extract authors
            authors = []
            author_list = article.find(".//AuthorList", ns)
            if author_list is None:
                author_list = article.find(".//AuthorList")
            if author_list is not None:
                author_elems = author_list.findall(".//Author", ns)
                if not author_elems:
                    author_elems = author_list.findall(".//Author")
                for author_elem in author_elems:
                    last_name_elem = author_elem.find("LastName", ns)
                    if last_name_elem is None:
                        last_name_elem = author_elem.find("LastName")
                    first_name_elem = author_elem.find("FirstName", ns)
                    if first_name_elem is None:
                        first_name_elem = author_elem.find("FirstName")
                    if last_name_elem is not None and first_name_elem is not None:
                        authors.append(f"{first_name_elem.text} {last_name_elem.text}")
            
            # Extract corresponding author email (from affiliation)
            corresponding_email = None
            affiliations = article.findall(".//Affiliation", ns)
            if not affiliations:
                affiliations = article.findall(".//Affiliation")
            for aff in affiliations:
                if aff.text and "@" in aff.text:
                    # Try to extract email from affiliation text
                    import re
                    emails = re.findall(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', aff.text)
                    if emails:
                        corresponding_email = emails[0]
                        break
            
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
                "abstract": abstract[:500] if abstract else None,  # Truncate for readability
                "publication_types": pub_types,
                "authors": authors,
                "corresponding_author_email": corresponding_email,
                "publication_date": pub_date,
                "journal": journal
            })
        
        return articles
        
    except ET.ParseError as e:
        print(f"⚠️ Error parsing PubMed XML: {e}")
        import traceback
        traceback.print_exc()
        return []
    except Exception as e:
        print(f"⚠️ Unexpected error parsing PubMed XML: {e}")
        import traceback
        traceback.print_exc()
        return []


async def search_pubmed_pgx(
    query_name: str,
    query_text: str,
    max_results: int = 100,
    retry_count: int = 3
) -> List[Dict[str, Any]]:
    """
    Search PubMed for PGx studies.
    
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
                    "datetype": "pdat",  # Publication date
                    "mindate": "2014",  # Last 10 years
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
    print("PUBMED PGX SEARCH")
    print("=" * 80)
    print(f"Timestamp: {datetime.now().isoformat()}")
    print(f"Queries: {len(PGX_QUERIES)}")
    
    all_results = {}
    
    # Search each query
    for query_config in PGX_QUERIES:
        query_name = query_config["name"]
        query_text = query_config["query"]
        
        studies = await search_pubmed_pgx(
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
    print(f"SUMMARY: Found {total_studies} total PGx studies across {len(PGX_QUERIES)} queries")
    print(f"{'=' * 80}")
    
    for query_name, result in all_results.items():
        print(f"  {query_name}: {result['count']} studies")
    
    # Save results
    output_file = Path(__file__).parent / "pubmed_pgx_results.json"
    output_data = {
        "timestamp": datetime.now().isoformat(),
        "queries": all_results,
        "summary": {
            "total_studies": total_studies,
            "queries_searched": len(PGX_QUERIES)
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
                print(f"  Types: {', '.join(study.get('publication_types', [])[:3])}")
                if study.get("corresponding_author_email"):
                    print(f"  Email: {study['corresponding_author_email']}")
                print()


if __name__ == "__main__":
    asyncio.run(main())

