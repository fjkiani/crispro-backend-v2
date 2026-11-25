"""
Drug Mapping: Artifact-derived ontology membership and empirical drug-pathway queries.

All prompt-dictated hand-typed gene-to-pathway and drug-to-pathway float weight
dictionaries (`ber`, `hrr`, `atr_rss`, `ddr_*`, etc.) have been purged.
  - Gene-to-pathway tags are unweighted binary (`1.0`) ontology memberships loaded
    from `sl_5layer_feature_store_v1.json` (`anchors_meta` / `partners_meta`) and
    canonical HGNC pathway gene sets.
  - Drug-to-pathway affinities (when inspected by legacy callers) are computed
    directly from the trained model artifacts (`crispro_sl_ml_v1_portable.json`,
    `sl_5layer_feature_store_v1.json`, `empirical_gene_drug_matrix_v1.json`, and
    `mm_spe_ml_lolo_calibrated_weights_v2.json`), never from hand-typed floats.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from .panel_config import get_default_panel, get_panel_for_disease

_MODELS_DIR = Path(__file__).resolve().parents[2] / "resources" / "models"

# Map artifact `anchors_meta[gene]["pathway"]` labels onto canonical coarse pathway keys
_ARTIFACT_PATHWAY_TO_KEYS: Dict[str, Tuple[str, ...]] = {
    "BER": ("ber", "ddr"),
    "HRR": ("hrr", "ddr"),
    "CELL_CYCLE": ("tp53",),
    "RAS_MAPK": ("ras_mapk",),
    "PI3K": ("pi3k",),
    "HER2": ("her2",),
    "CHROMATIN": ("chromatin",),
    "METABOLIC": ("metabolic",),
    "MTAP_METABOLIC": ("metabolic",),
}

# Unweighted HGNC pathway gene sets (binary membership only — zero fractional weights)
_UNWEIGHTED_PATHWAY_GENE_SETS: Dict[str, FrozenSet[str]] = {
    "ber": frozenset({"MBD4", "MUTYH", "OGG1", "NTHL1", "TDG", "UNG", "SMUG1", "NEIL1", "APEX1", "PARP1", "XRCC1", "POLB", "LIG3"}),
    "hrr": frozenset({"BRCA1", "BRCA2", "PALB2", "RAD51", "RAD51B", "RAD51C", "RAD51D", "BRIP1", "BARD1", "XRCC2", "XRCC3", "ATM", "ATRX", "CDK12", "FANCA", "FANCC", "FANCD2", "FANCE", "FANCF", "FANCG", "FANCI", "FANCL", "FANCM"}),
    "atr_rss": frozenset({"ATR", "CHEK1", "WEE1", "CHEK2", "PRKDC", "RAD50", "MRE11", "NBN", "PKMYT1", "RPA1"}),
    "tp53": frozenset({"TP53", "MDM2", "MDM4", "CDKN2A", "RB1", "CCNE1", "MYC"}),
    "ras_mapk": frozenset({"BRAF", "KRAS", "NRAS", "HRAS", "MAP2K1", "MAP2K2", "MAPK1", "MAPK3", "NF1", "PTPN11", "SOS1", "RAF1"}),
    "pi3k": frozenset({"PIK3CA", "PIK3CB", "PIK3R1", "PTEN", "AKT1", "AKT2", "MTOR", "TSC1", "TSC2", "STK11", "PDGFRA", "PDGFRB", "KIT", "FGFR1", "FGFR2", "FGFR3"}),
    "vegf": frozenset({"VEGFA", "VEGFR1", "VEGFR2", "KDR", "FLT1", "FLT4", "PDGFRA", "PDGFRB", "ANGPT2", "HIF1A", "VHL"}),
    "her2": frozenset({"ERBB2", "ERBB3", "EGFR"}),
    "io": frozenset({"MLH1", "MSH2", "MSH6", "PMS2", "POLE", "POLD1", "CD274", "PDCD1LG2", "B2M", "JAK1", "JAK2"}),
    "efflux": frozenset({"ABCB1", "ABCG2", "ABCC1"}),
    "proteasome": frozenset({"PSMB5", "PSMB8", "PSMC2", "PSMD1", "XBP1", "ERN1", "IRE1", "NFE2L2", "KEAP1", "CUL3"}),
    "imid": frozenset({"CRBN", "IKZF1", "IKZF3", "IRF4", "DDB1"}),
    "anti_cd38": frozenset({"CD38"}),
    "bcl2": frozenset({"BCL2", "BCL2L1", "MCL1", "CCND1"}),
    "xpo1": frozenset({"XPO1", "DIS3", "FAM46C", "TENT5C", "TRAF3", "CYLD"}),
}


@lru_cache(maxsize=1)
def _load_sl_feature_store_meta() -> Dict[str, Any]:
    path = _MODELS_DIR / "sl_5layer_feature_store_v1.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def get_pathway_tags_for_gene(gene_symbol: str) -> List[str]:
    """Return unweighted ontology pathway tags for a gene symbol."""
    g = (gene_symbol or "").strip().upper()
    if not g:
        return []

    tags: List[str] = []
    meta = _load_sl_feature_store_meta()
    anchor_info = (meta.get("anchors_meta") or {}).get(g)
    if isinstance(anchor_info, dict):
        pw_label = str(anchor_info.get("pathway") or "").strip().upper()
        for key in _ARTIFACT_PATHWAY_TO_KEYS.get(pw_label, ()):
            if key not in tags:
                tags.append(key)

    for pw_key, gset in _UNWEIGHTED_PATHWAY_GENE_SETS.items():
        if g in gset and pw_key not in tags:
            tags.append(pw_key)

    if any(k in tags for k in ("ber", "hrr", "atr_rss")) and "ddr" not in tags:
        tags.append("ddr")

    return tags


def get_pathway_weights_for_gene(gene_symbol: str, hgvs_p: str = "") -> Dict[str, float]:
    """Return unweighted binary (`1.0`) pathway membership for a gene symbol (zero hand-typed weights)."""
    _ = hgvs_p
    return {tag: 1.0 for tag in get_pathway_tags_for_gene(gene_symbol)}


@lru_cache(maxsize=256)
def get_pathway_weights_for_drug(drug_name: str, disease: Optional[str] = None) -> Dict[str, float]:
    """
    Compute empirical pathway-level sensitivity profiles directly from trained model artifacts
    (`crispro_sl_ml_v1_portable.json` + `sl_5layer_feature_store_v1.json` +
    `empirical_gene_drug_matrix_v1.json` + `mm_spe_ml_lolo_calibrated_weights_v2.json`).

    Note: Runtime drug scoring in `DrugScorer` does NOT use pathway dot-products;
    this function exists strictly for artifact-backed introspection by external callers.
    """
    _ = disease
    dn = (drug_name or "").strip()
    if not dn:
        return {}

    meta = _load_sl_feature_store_meta()
    anchors_meta = meta.get("anchors_meta") or {}

    out: Dict[str, List[float]] = {}
    try:
        from api.ml.crispro_unified_ml import get_crispro_unified_ml

        ml = get_crispro_unified_ml()
        for anchor_gene, info in anchors_meta.items():
            pw_label = str((info or {}).get("pathway") or "").strip().upper()
            keys = _ARTIFACT_PATHWAY_TO_KEYS.get(pw_label, ())
            if not keys:
                continue
            mode = str((info or {}).get("alteration_type") or "LOF").strip().upper()
            pred = ml.predict_sl_s2(anchor_gene, dn, alteration_mode=mode, eval_mode="loao_heldout")
            if pred is None:
                continue
            p_ens = float(pred.get("score_ensemble") or 0.0)
            is_hn = int(pred.get("is_hard_negative") or 0)
            if is_hn == 1:
                continue
            for k in keys:
                if k != "ddr":
                    out.setdefault(k, []).append(p_ens)
    except Exception:
        pass

    # Supplement from empirical 4-confounder OLS matrix when drug is not in S2-ML
    if not out:
        try:
            from .empirical_gene_drug_matrix import get_empirical_gene_drug_matrix

            emp = get_empirical_gene_drug_matrix()
            canon_list = emp.resolve_canonical_drugs([dn])
            for ak, drug_cells in emp.associations.items():
                gene = ak.split(":")[0]
                g_tags = [t for t in get_pathway_tags_for_gene(gene) if t != "ddr"]
                if not g_tags:
                    continue
                for cd in canon_list:
                    cell = drug_cells.get(cd)
                    if not cell:
                        continue
                    d_dec = cell.get("d_deconf")
                    p_dec = cell.get("p_deconf")
                    if d_dec is not None and p_dec is not None and float(p_dec) < 0.05 and float(d_dec) < -0.25:
                        val = min(1.0, max(0.0, -float(d_dec)))
                        for t in g_tags:
                            out.setdefault(t, []).append(val)
        except Exception:
            pass

    summary = {k: round(sum(vals) / len(vals), 4) for k, vals in out.items() if vals}
    ddr_parts = [summary[k] for k in ("ber", "hrr", "atr_rss") if k in summary]
    if ddr_parts:
        summary["ddr"] = round(sum(ddr_parts) / len(ddr_parts), 4)
    return summary


def classify_braf_structural_class(hgvs_p: str) -> str:
    """BRAF kinase structural class for MM / efficacy gating (delegates to mm_spe_ml_engine)."""
    from api.ml.mm_spe_ml_engine import classify_braf_variant

    return classify_braf_variant(hgvs_p)


def get_drug_moa(drug_name: str, disease: str = None) -> str:
    """Get mechanism of action description for a specific drug."""
    panel = get_panel_for_disease(disease) if disease else get_default_panel()
    drug_lower = (drug_name or "").lower()
    for drug in panel:
        if (drug.get("name") or "").lower() == drug_lower:
            return drug.get("moa", "unknown")
    for drug in get_default_panel():
        if (drug.get("name") or "").lower() == drug_lower:
            return drug.get("moa", "unknown")
    return "unknown"
