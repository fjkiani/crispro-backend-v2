"""
Resistance Metadata Router
--------------------------
GET /api/resistance/metadata

Serves static Kill Chain resistance class metadata directly from
existing Python source constants — zero duplication.

Sources:
  - models.py     → ResistanceClass enum (12 classes)
  - vectors.py    → BASE_STRIKE_VECTOR, RESISTANCE_VECTOR_DELTAS
  - policy.py     → RESISTANCE_CLASS_PRIORITY (severity ordering)

Frontend consumers:
  - useResistanceMetadata() hook (sessionStorage cache)
  - resistanceDisplayHelpers.js (buildResistanceClassProps, buildActiveAxes, buildConcordanceStatus)
  - MultiMechanismPanel, KillChainAxisMap, ConcordanceStatusBanner

This endpoint is static — no patient context, safe to cache aggressively.
A code deploy is the only thing that changes this data.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from api.services.kill_chain.models import ResistanceClass
from api.services.kill_chain.vectors import (
    BASE_STRIKE_VECTOR,
    RESISTANCE_VECTOR_DELTAS,
    GENE_TO_RESISTANCE_CLASS,
)
from api.services.kill_chain.policy import KillChainPolicy

router = APIRouter(prefix="/api/resistance", tags=["Resistance Metadata"])

# ── Human-readable display metadata (not available as Python constants) ─────────
# Descriptions derived from the comments in vectors.py and clinical literature.
_CLASS_DISPLAY: dict = {
    "BRCA_REVERSION": {
        "name": "BRCA Reversion",
        "icon": "🧬",
        "whatHappens": "DDR pathway restored — PARPi loses its target. Shift to PI3K + IO strategies.",
        "treatmentShift": "Deprioritize PARPi. Consider PI3K inhibitors or immunotherapy augmentation.",
    },
    "CCNE1_AMPLIFICATION": {
        "name": "CCNE1 Amplification",
        "icon": "📈",
        "whatHappens": "Cyclin E1 drives CDK2-mediated cell cycle entry, bypassing DDR dependency.",
        "treatmentShift": "Shift away from DDR. Consider CDK2 inhibitors, MAPK pathway agents, anti-angiogenics.",
    },
    "PTEN_LOSS_BYPASS": {
        "name": "PTEN Loss / PI3K Bypass",
        "icon": "🔓",
        "whatHappens": "PTEN loss activates PI3K/AKT hyperactivation, creating drug bypass.",
        "treatmentShift": "PI3K/AKT/mTOR inhibitors become primary targets.",
    },
    "CDK12_TDP": {
        "name": "CDK12 Tandem Duplicator",
        "icon": "🔁",
        "whatHappens": "CDK12 LOF creates tandem duplicator phenotype (TDP). High IO potential but PARPi-ambiguous in HGSOC.",
        "treatmentShift": "IO checkpoint inhibitors preferred. PARPi benefit uncertain.",
    },
    "HR_RESTORATION_NON_REVERSION": {
        "name": "HR Restoration (Non-Reversion)",
        "icon": "🛡️",
        "whatHappens": "53BP1/Shieldin loss restores HR without BRCA reversion. Same phenotype, different genotype.",
        "treatmentShift": "Same as BRCA Reversion playbook: shift to PI3K + IO.",
    },
    "LINEAGE_PLASTICITY": {
        "name": "Lineage Plasticity",
        "icon": "🔄",
        "whatHappens": "RB1 + TP53 co-loss enables neuroendocrine-like transformation. Standard chemo and PARPi lose efficacy.",
        "treatmentShift": "IO becomes primary. Consider clinical trials targeting lineage plasticity.",
        "compound_rule": "Requires RB1 + TP53 co-loss. Single RB1 mutation alone is insufficient for classification.",
    },
    "DRUG_EFFLUX": {
        "name": "Drug Efflux (MDR1)",
        "icon": "🚰",
        "whatHappens": "ABCB1/MDR1 fusion or overexpression — drug physically pumped out of cell.",
        "treatmentShift": "Deprioritize substrates that are pumped (PARPi). Shift to efflux-insensitive agents.",
    },
    "ANTIGEN_PRESENTATION_LOSS": {
        "name": "Antigen Presentation Loss",
        "icon": "🕶️",
        "whatHappens": "B2M/HLA LOF makes tumor invisible to CD8+ T cells. IO activity blocked.",
        "treatmentShift": "IO strategies to restore antigen recognition. Novel immunotherapy targets.",
    },
    "SLFN11_SILENCING": {
        "name": "SLFN11 Silencing",
        "icon": "🔇",
        "whatHappens": "SLFN11 promoter methylation → dual PARPi + platinum resistance.",
        "treatmentShift": "Shift away from DDR + platinum. VEGF and PI3K alt pathways.",
    },
    "NRF2_ACTIVATION": {
        "name": "NRF2 Activation",
        "icon": "⚡",
        "whatHappens": "KEAP1/CUL3/RBX1 loss activates NRF2 → broad platinum/chemo resistance via oxidative stress defense.",
        "treatmentShift": "Shift to MAPK + PI3K. NRF2 inhibition being investigated.",
    },
    "DRUG_UPTAKE_LOSS": {
        "name": "Drug Uptake Loss (CTR1)",
        "icon": "🚫",
        "whatHappens": "SLC31A1 (CTR1) loss impairs platinum influx — drug can't get in.",
        "treatmentShift": "Deprioritize platinum. Consider VEGF axis + efflux-insensitive agents.",
    },
    "UNKNOWN": {
        "name": "Unknown Mechanism",
        "icon": "❓",
        "whatHappens": "Resistance mechanism not classifiable from available genomic data.",
        "treatmentShift": "Broad multi-pathway strategy. Prioritize comprehensive genomic profiling.",
    },
}

# ── Invert GENE_TO_RESISTANCE_CLASS → class → [genes] ────────────────────────
def _build_class_gene_map() -> dict:
    result: dict = {rc.value: [] for rc in ResistanceClass}
    for gene, rc in GENE_TO_RESISTANCE_CLASS.items():
        result[rc.value].append(gene)
    return result

_CLASS_GENE_MAP = _build_class_gene_map()

# ── Build priority list from policy class attribute ───────────────────────────
def _build_priority() -> list:
    """Extract RESISTANCE_CLASS_PRIORITY from the policy class definition."""
    try:
        return [rc.value for rc in KillChainPolicy.RESISTANCE_CLASS_PRIORITY]
    except Exception:
        # Fallback: use enum order (still useful for display ordering)
        return [rc.value for rc in ResistanceClass]


@router.get("/metadata")
def get_resistance_metadata():
    """
    Serve Kill Chain resistance class metadata for frontend consumption.

    Returns all constants needed by:
      - MultiMechanismPanel (classes + priority → severity labels)
      - KillChainAxisMap (vectors.deltas → active axes)
      - ConcordanceStatusBanner (vectors.deltas → concordance check)

    Cache-Control: public, max-age=3600 (1 hour — data only changes on deploy).
    """
    priority = _build_priority()

    classes = {}
    for rc in ResistanceClass:
        display = _CLASS_DISPLAY.get(rc.value, {})
        classes[rc.value] = {
            "id": rc.value,
            "name": display.get("name", rc.value),
            "icon": display.get("icon", "🔬"),
            "genes": _CLASS_GENE_MAP.get(rc.value, []),
            "whatHappens": display.get("whatHappens", ""),
            "treatmentShift": display.get("treatmentShift", ""),
            "compound_rule": display.get("compound_rule", None),  # None = single-gene match is sufficient
        }

    vectors = {
        "axes": list(BASE_STRIKE_VECTOR.keys()),
        "baseline": BASE_STRIKE_VECTOR,
        "deltas": {
            rc.value: weights
            for rc, weights in RESISTANCE_VECTOR_DELTAS.items()
        },
    }

    # Gene → class map (for frontend patient somatic gene matching)
    gene_map = {
        gene: rc.value
        for gene, rc in GENE_TO_RESISTANCE_CLASS.items()
    }

    payload = {
        "classes": classes,
        "vectors": vectors,
        "priority": priority,
        "gene_map": gene_map,
        "meta": {
            "version": "1.0.0",
            "class_count": len(classes),
            "gene_count": len(gene_map),
            "axis_count": len(vectors["axes"]),
        },
    }

    return JSONResponse(
        content=payload,
        headers={"Cache-Control": "public, max-age=3600"},
    )
