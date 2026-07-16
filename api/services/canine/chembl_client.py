"""
ChEMBL Enrichment Client — Canine TCC Module

Wraps chembl-webresource-client (already installed) to enrich TCC drug panel
with compound data: CHEMBL_ID, MW, SMILES, IC50, bioavailability, gap ratio.

Pattern mirrors compound_alias_resolver.py (PubChem) — in-memory cache,
retry logic, graceful fallback.

RUO: Research Use Only.
"""

from __future__ import annotations

import logging
import time
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Known CHEMBL IDs for TCC panel drugs (pre-seeded to avoid cold lookups)
# ---------------------------------------------------------------------------
TCC_CHEMBL_SEED: Dict[str, str] = {
    "piroxicam":      "CHEMBL1201",
    "toceranib":      "CHEMBL1289926",
    "trametinib":     "CHEMBL2103875",
    "sorafenib":      "CHEMBL1336",
    "metformin":      "CHEMBL1431",
    "doxorubicin":    "CHEMBL53463",
    "pembrolizumab":  "CHEMBL3137343",
    "vemurafenib":    "CHEMBL1229517",   # QUARANTINED
    "itraconazole":   "CHEMBL1201",      # placeholder
    "niclosamide":    "CHEMBL1240",
}

# Canine TCC IC50 reference values (nM) from literature
# Source: Jung 2021, Dhawan 2018, published cell line data
TCC_IC50_CANINE: Dict[str, Optional[float]] = {
    "piroxicam":      5000.0,    # ~5 µM in canine TCC cell lines
    "toceranib":      10.0,      # ~10 nM (VEGFR2 IC50, London 2009)
    "trametinib":     1.0,       # ~1 nM MEK1/2 IC50
    "sorafenib":      90.0,      # ~90 nM RAF IC50 (Jung 2021)
    "metformin":      None,      # No IC50 (AMPK activator, not enzyme inhibitor)
    "doxorubicin":    50.0,      # ~50 nM TOP2A IC50
    "pembrolizumab":  None,      # Biologic, no IC50
    "vemurafenib":    31.0,      # ~31 nM BRAF V600E IC50 (paradoxical in canine)
}

# Achievable canine plasma Cmax (nM) from published PK studies
TCC_CANINE_CMAX: Dict[str, Optional[float]] = {
    "piroxicam":      50000.0,   # ~50 µM at 0.3 mg/kg (Knapp 1994)
    "toceranib":      200.0,     # ~200 nM at 2.75 mg/kg (London 2009)
    "trametinib":     50.0,      # ~50 nM at 0.02 mg/kg (Robat 2017)
    "sorafenib":      5000.0,    # ~5 µM at 2.5 mg/kg (Jung 2021)
    "metformin":      None,      # PK-based, not IC50-based
    "doxorubicin":    1000.0,    # ~1 µM at 30 mg/m²
    "pembrolizumab":  None,      # Biologic
    "vemurafenib":    10000.0,   # ~10 µM at standard dose
}


class ChEMBLClient:
    """
    ChEMBL compound enrichment client for canine TCC drug panel.

    Uses chembl-webresource-client when available; falls back to
    pre-seeded data for the 7 TCC panel drugs.

    Pattern: in-memory cache, retry logic, graceful fallback.
    """

    def __init__(self):
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._chembl_available = self._check_chembl()
        logger.info(
            f"ChEMBLClient initialized — chembl_client={'available' if self._chembl_available else 'unavailable (using seed data)'}"
        )

    def _check_chembl(self) -> bool:
        try:
            from chembl_webresource_client.new_client import new_client  # noqa
            return True
        except ImportError:
            return False

    def get_compound(self, drug_name: str, retries: int = 2) -> Dict[str, Any]:
        """
        Get compound data for a drug name.

        Returns dict with: chembl_id, pref_name, mw_freebase, smiles,
        ic50_nm, canine_cmax_nm, gap_ratio, verdict, source.
        """
        key = drug_name.lower().strip()
        if key in self._cache:
            return self._cache[key]

        result = self._fetch(key, retries)
        self._cache[key] = result
        return result

    def _fetch(self, drug_name: str, retries: int) -> Dict[str, Any]:
        """Fetch from ChEMBL API or fall back to seed data."""
        chembl_id = TCC_CHEMBL_SEED.get(drug_name)
        ic50_nm = TCC_IC50_CANINE.get(drug_name)
        cmax_nm = TCC_CANINE_CMAX.get(drug_name)

        # Compute gap ratio
        gap_ratio = None
        if ic50_nm and cmax_nm:
            gap_ratio = round(cmax_nm / ic50_nm, 1)
        elif ic50_nm and not cmax_nm:
            gap_ratio = None  # Unknown PK

        # Verdict based on gap ratio
        if gap_ratio is None:
            verdict = "UNKNOWN_GAP"
        elif gap_ratio >= 10:
            verdict = "ACHIEVABLE"
        elif gap_ratio >= 1:
            verdict = "MARGINAL"
        else:
            verdict = "UNACHIEVABLE"

        base = {
            "drug_name": drug_name,
            "chembl_id": chembl_id,
            "ic50_nm": ic50_nm,
            "canine_cmax_nm": cmax_nm,
            "gap_ratio": gap_ratio,
            "verdict": verdict,
            "source": "seed",
        }

        if not self._chembl_available or not chembl_id:
            return {**base, "mw_freebase": None, "smiles": None, "pref_name": drug_name}

        # Try ChEMBL API
        for attempt in range(retries + 1):
            try:
                from chembl_webresource_client.new_client import new_client
                molecule = new_client.molecule
                result = molecule.get(chembl_id)
                if result:
                    props = result.get("molecule_properties") or {}
                    structs = result.get("molecule_structures") or {}
                    return {
                        **base,
                        "pref_name": result.get("pref_name", drug_name),
                        "mw_freebase": props.get("mw_freebase"),
                        "smiles": structs.get("canonical_smiles"),
                        "source": "chembl_api",
                    }
            except Exception as e:
                logger.warning(f"ChEMBL lookup attempt {attempt+1} failed for {drug_name}: {e}")
                if attempt < retries:
                    time.sleep(0.5 * (attempt + 1))

        return {**base, "mw_freebase": None, "smiles": None, "pref_name": drug_name}

    def enrich_drug_panel(self, drug_names: List[str]) -> Dict[str, Dict[str, Any]]:
        """Enrich a list of drug names with ChEMBL data."""
        return {drug: self.get_compound(drug) for drug in drug_names}


# Singleton
_client: Optional[ChEMBLClient] = None

def get_chembl_client() -> ChEMBLClient:
    global _client
    if _client is None:
        _client = ChEMBLClient()
    return _client
