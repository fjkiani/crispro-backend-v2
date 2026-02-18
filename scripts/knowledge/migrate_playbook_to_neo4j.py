"""
Migrate Resistance Playbook (Python Dicts) to Neo4j Graph.

This script reads the hardcoded playbooks in `api.services.resistance_playbook_service`
and instantiates them as a Knowledge Graph.

Graph Schema:
(Gene)-[:ASSOCIATED_WITH]->(Disease)
(Gene)-[:CONFERS_RESISTANCE_TO]->(DrugClass)
(Gene)-[:VULNERABLE_TO]->(Drug) {rationale, evidence_level, priority}
(Gene)-[:IN_PATHWAY]->(Pathway)
"""

import sys
import os
from pathlib import Path
import asyncio

# Add project root to path
project_root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(project_root))

from api.services.neo4j_connection import get_neo4j_driver
from api.services.resistance_playbook_service import OV_RESISTANCE_PLAYBOOK, MM_RESISTANCE_PLAYBOOK

import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def migrate_playbook():
    driver = get_neo4j_driver()
    if not driver:
        logger.error("Neo4j driver not available")
        return

    database = os.getenv("NEO4J_DATABASE", "neo4j")
    
    logger.info(f"Connected to Neo4j. Database: {database}")
    
    with driver.session(database=database) as session:
        # 1. Clear existing biological knowledge (optional - be careful)
        # session.run("MATCH (g:Gene) DETACH DELETE g") 
        
        # 2. Iterate Ovarian Playbook
        logger.info("Migrating Ovarian Cancer Playbook...")
        for gene, info in OV_RESISTANCE_PLAYBOOK.items():
            _migrate_gene_logic(session, gene, info, "Ovarian Cancer")

        # 3. Iterate MM Playbook
        logger.info("Migrating Multiple Myeloma Playbook...")
        for gene, info in MM_RESISTANCE_PLAYBOOK.items():
            _migrate_gene_logic(session, gene, info, "Multiple Myeloma")
            
    logger.info("Migration complete.")
    driver.close()

def _migrate_gene_logic(session, gene_symbol, info, disease_name):
    """Create graph structure for a single gene entry."""
    
    # Create Disease Node
    session.run(
        "MERGE (d:Disease {name: $name})",
        name=disease_name
    )
    
    # Create Gene Node & Disease Association
    session.run("""
        MERGE (g:Gene {symbol: $symbol})
        MERGE (d:Disease {name: $disease})
        MERGE (g)-[:ASSOCIATED_WITH]->(d)
        SET g.mechanism = $mechanism
    """, symbol=gene_symbol, disease=disease_name, mechanism=info.get("mechanism", ""))

    # Pathway Association
    if "pathway" in info:
        session.run("""
            MERGE (g:Gene {symbol: $symbol})
            MERGE (p:Pathway {name: $pathway})
            MERGE (g)-[:IN_PATHWAY]->(p)
        """, symbol=gene_symbol, pathway=info["pathway"])

    # Resistance Relationships (Gene -> DrugClass)
    for drug_class in info.get("resistance_to", []):
        session.run("""
            MERGE (g:Gene {symbol: $symbol})
            MERGE (dc:DrugClass {name: $drug_class})
            MERGE (g)-[:CONFERS_RESISTANCE_TO {
                evidence_level: $evidence,
                validation_source: $source
            }]->(dc)
        """, 
        symbol=gene_symbol, 
        drug_class=drug_class,
        evidence=str(info.get("evidence_level", "unknown")),
        source=info.get("validation_source", "unknown")
        )

    # Vulnerability Relationships (Gene -> Drug [Alternative])
    for alt in info.get("alternatives", []):
        # Handle string format (MM playbook has simple strings list sometimes? No, checked file, it uses dicts. 
        # But MM_CYTOGENETICS uses list of strings. Wait.
        # OV Playbook uses dictionaries. MM Playbook "alternatives" is list of dicts.
        # MM_CYTOGENETICS is separate.
        
        if isinstance(alt, dict):
            session.run("""
                MERGE (g:Gene {symbol: $symbol})
                MERGE (d:Drug {name: $drug})
                MERGE (dc:DrugClass {name: $drug_class})
                MERGE (d)-[:BELONGS_TO]->(dc)
                MERGE (g)-[:VULNERABLE_TO {
                    rationale: $rationale,
                    priority: $priority,
                    evidence_level: $evidence
                }]->(d)
            """,
            symbol=gene_symbol,
            drug=alt["drug"],
            drug_class=alt["drug_class"],
            rationale=alt["rationale"],
            priority=alt.get("priority", 5),
            evidence=str(alt.get("evidence_level", "EXPERT_OPINION"))
            )
        elif isinstance(alt, str):
            # Fallback for simple string lists (like in MM Cytogenetics if we processed that)
            session.run("""
                MERGE (g:Gene {symbol: $symbol})
                MERGE (d:Drug {name: $drug})
                MERGE (g)-[:VULNERABLE_TO]->(d)
            """, symbol=gene_symbol, drug=alt)

if __name__ == "__main__":
    import asyncio
    asyncio.run(migrate_playbook())
