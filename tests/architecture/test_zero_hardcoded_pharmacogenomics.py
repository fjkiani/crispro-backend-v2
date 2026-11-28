"""Meters M2 & M3: AST Zero-Hardcoded Pharmacogenomics & Architectural Locks (RUO).

Enforces:
  1. Zero hardcoded gene-name or drug-name conditional branches in runtime matrix,
     universal admissibility, patent falsification tensor engine, and SPE drug scorer.
  2. Zero Op4 cookbook leakage (`op4_subgate`, `patent_falsification_tensors`) into
     production Therapy Fit (`api/services/therapy_fit_v4/`).
  3. Zero runtime `pickle.load` / `joblib.load` deserialization in unified ML loaders
     + hard `QuarantinedArtifactError` on `prophet_learned_ml_weights_v1.json`.
  4. Zero clone `(confidence, efficacy_score)` tuples across disease drug panels.
  5. Zero fabricated missing-RNA defaults in `v14_subgates.py` + unclamped signed
     8Dx24 bilinear contraindication propagation (`b_score < 0` lowers score).
"""
from __future__ import annotations

import ast
from pathlib import Path
from typing import Set

import pytest

from api.ml.crispro_unified_ml import QuarantinedArtifactError, verify_not_quarantined
from api.services.pathway.empirical_gene_drug_matrix import (
    get_empirical_gene_drug_matrix,
    resolve_gene_drug_empirical_signal,
)
from api.services.pathway.panel_config import (
    DEFAULT_BREAST_PANEL,
    DEFAULT_PROSTATE_PANEL,
    DEFAULT_SL_PUBLICATION_PANEL,
)
from api.services.therapy_fit_v4.empirical_admissibility import (
    get_universal_admissibility_operator,
)
from api.services.therapy_fit_v4.schemas import (
    PARP1FalsificationReceipt,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from api.services.therapy_fit_v4.v14_subgates import (
    build_door1_dynamic_ranked_drugs,
    build_door2_dynamic_ranked_drugs,
    compute_v14_orthogonal_subgates,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = BACKEND_ROOT / "api"

BANNED_GENE_LITERALS: Set[str] = {
    "brca1",
    "brca2",
    "arid1a",
    "mbd4",
    "rb1",
    "atm",
    "palb2",
    "rad51c",
    "rad51d",
    "smarca4",
    "kras",
    "braf",
    "nras",
    "pik3ca",
}

BANNED_DRUG_LITERALS: Set[str] = {
    "olaparib",
    "niraparib",
    "rucaparib",
    "talazoparib",
    "ceralasertib",
    "adavosertib",
    "gemcitabine",
    "cisplatin",
    "carboplatin",
    "paclitaxel",
    "topotecan",
    "venetoclax",
    "vorinostat",
    "vismodegib",
    "atorvastatin",
    "tw-37",
    "tw_37",
    "navitoclax",
    "wehi-539",
}


def _string_literals_in_conditionals(py_path: Path) -> Set[str]:
    """Extract lowercase string constants appearing inside `if` test expressions."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    found: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.IfExp)):
            for sub in ast.walk(node.test):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    val = sub.value.strip().lower()
                    if val:
                        found.add(val)
    return found


@pytest.mark.parametrize(
    "rel_path",
    [
        "services/pathway/empirical_gene_drug_matrix.py",
        "services/pathway/aggregation.py",
        "services/therapy_fit_v4/empirical_admissibility.py",
        "services/therapy_fit_v4/v14_subgates.py",
        "services/therapy_fit_v4/v14_artifact_loaders.py",
        "services/therapy_fit_v4/v14_evo2_tier1_dosage.py",
        "services/therapy_fit_v4/v14_orthogonal_subgates.py",
        "services/therapy_fit_v4/v14_door1_scorer.py",
        "services/therapy_fit_v4/v14_door2_scorer.py",
        "ml/universal_admissibility.py",
        "ml/patent_falsification_tensors.py",
        "services/efficacy_orchestrator/drug_scorer.py",
    ],
)
def test_zero_hardcoded_gene_or_drug_conditionals(rel_path: str) -> None:
    target = API_ROOT / rel_path
    cond_literals = _string_literals_in_conditionals(target)
    leaked_genes = cond_literals & BANNED_GENE_LITERALS
    leaked_drugs = cond_literals & BANNED_DRUG_LITERALS
    assert not leaked_genes, f"Hardcoded gene literals in conditionals of {rel_path}: {sorted(leaked_genes)}"
    assert not leaked_drugs, f"Hardcoded drug literals in conditionals of {rel_path}: {sorted(leaked_drugs)}"


def test_zero_op4_leakage_into_production_therapy_fit_v4() -> None:
    tf_dir = API_ROOT / "services" / "therapy_fit_v4"
    for py_file in sorted(tf_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "patent_falsification_tensors" not in alias.name
                    assert "op4_subgate" not in alias.name
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert "patent_falsification_tensors" not in mod, f"{py_file} imports {mod}"
                for alias in node.names:
                    assert alias.name != "op4_subgate", f"{py_file} imports op4_subgate"


def test_zero_runtime_pickle_or_joblib_in_unified_ml() -> None:
    for rel in ("ml/crispro_unified_ml.py", "ml/unified_ml_bundle_stages.py"):
        p = API_ROOT / rel
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in {"pickle", "joblib", "cloudpickle", "dill"}
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] not in {"pickle", "joblib", "cloudpickle", "dill"}

    with pytest.raises(QuarantinedArtifactError):
        verify_not_quarantined("api/resources/models/prophet_learned_ml_weights_v1.json")


def test_universal_admissibility_4_inequalities_rejects_decoys_without_blocklists() -> None:
    adm = get_universal_admissibility_operator()
    assert len(adm.authorized_compounds()) == 41
    for decoy in ("venetoclax", "vorinostat", "vismodegib", "atorvastatin"):
        verdict = adm.evaluate_compound(decoy)
        assert verdict.admissible_door2 is False, f"Decoy {decoy} must fail I1-I4"
        assert len(verdict.failed_gates) >= 1
    tw = adm.evaluate_compound("tw-37")
    assert tw.admissible_door2 is False
    assert "I3_ORTHOGONAL_NON_PROLIFERATIVE_SELECTIVITY" in tw.failed_gates


def test_empirical_matrix_bilateral_mbd4_and_arid1a_from_data() -> None:
    mat = get_empirical_gene_drug_matrix()
    assert len(mat.drug_registry) >= 200
    mbd4_var = [{"gene": "MBD4", "hgvs_c": "c.1293delA", "consequence": "frameshift_variant", "classification": "pathogenic"}]
    # MBD4 LOF: gemcitabine + ceralasertib supported; olaparib contradicted
    gem = resolve_gene_drug_empirical_signal(variants=mbd4_var, seq_scores=[], drug={"name": "gemcitabine"}, use_sequence_signal=False)
    cer = resolve_gene_drug_empirical_signal(variants=mbd4_var, seq_scores=[], drug={"name": "ceralasertib"}, use_sequence_signal=False)
    ola = resolve_gene_drug_empirical_signal(variants=mbd4_var, seq_scores=[], drug={"name": "olaparib"}, use_sequence_signal=False)
    assert gem["support_score"] > 0.70 and gem["contradiction_score"] == 0.0
    assert cer["support_score"] > 0.70 and cer["contradiction_score"] == 0.0
    assert ola["contradiction_score"] >= 0.30

    # ARID1A LOF: ATRi ceralasertib exceeds olaparib purely from matrix contrasts
    arid_var = [{"gene": "ARID1A", "hgvs_p": "p.Q1334*", "consequence": "stop_gained", "classification": "pathogenic"}]
    arid_cer = resolve_gene_drug_empirical_signal(variants=arid_var, seq_scores=[], drug={"name": "ceralasertib"}, use_sequence_signal=False)
    arid_ola = resolve_gene_drug_empirical_signal(variants=arid_var, seq_scores=[], drug={"name": "olaparib"}, use_sequence_signal=False)
    assert (arid_cer["support_score"] - arid_cer["contradiction_score"]) > (
        arid_ola["support_score"] - arid_ola["contradiction_score"]
    )


def test_zero_clone_pathway_vectors_across_panels() -> None:
    # 1. Zero hand-typed static pathway_weights clone dicts (`{"ddr": 1.0}`) in panels
    for panel_name, panel in (
        ("sl_publication", DEFAULT_SL_PUBLICATION_PANEL),
        ("breast", DEFAULT_BREAST_PANEL),
        ("prostate", DEFAULT_PROSTATE_PANEL),
    ):
        for d in panel:
            assert "pathway_weights" not in d, f"Hand-typed pathway_weights left in {panel_name}: {d}"

    # 2. Artifact-backed empirical resolution yields 6/6 distinct signal tuples across SL publication panel on BRCA1 LOF
    brca1_var = [{"gene": "BRCA1", "hgvs_p": "p.C61G", "consequence": "missense_variant", "classification": "pathogenic"}]
    sl_sigs = [
        (
            round(float(sig["support_score"]), 6),
            round(float(sig["contradiction_score"]), 6),
        )
        for d in DEFAULT_SL_PUBLICATION_PANEL
        for sig in [resolve_gene_drug_empirical_signal(variants=brca1_var, seq_scores=[], drug=d, use_sequence_signal=False)]
    ]
    assert len(set(sl_sigs)) == len(DEFAULT_SL_PUBLICATION_PANEL), f"Clone signals on SL panel: {sl_sigs}"


def test_zero_fake_rna_defaults_and_unclamped_signed_8d_bilinear() -> None:
    # Empty transcriptomics -> all unmeasured RNA biomarkers resolve to None + NOT_ASSESSABLE_MISSING_INPUT
    t1 = Tier1GenomicInput(brca1_mut=True, brca_wt=False, hrd_score=55.0)
    t2_empty = Tier2TranscriptomicInput()
    t3 = Tier3KineticsInput()
    sg = compute_v14_orthogonal_subgates(t1, t2_empty, t3, ber_active=False)
    assert sg["status"] == "NOT_ASSESSABLE_MISSING_INPUT"
    assert sg["H_clean"] is None
    assert sg["S_sen"] is None
    assert sg["z_FOLR1"] is None
    assert sg["z_TACSTD2"] is None
    assert sg["z_CDH6"] is None
    assert "FOLR1" in sg["unmeasured_biomarkers"]
    assert "SLFN11" in sg["unmeasured_biomarkers"]

    parp_gate = PARP1FalsificationReceipt(
        status="BRCA_MUT_ELIGIBLE",
        falsified=False,
        reason="BRCA1 pathogenic alteration",
    )
    # Pure surface ADC with missing FOLR1 RNA -> NOT_ASSESSABLE_MISSING_INPUT (0.0) + UNMEASURED_RNA_BIOMARKER warning
    d1_zero, _ = build_door1_dynamic_ranked_drugs(
        patient_8d={},
        bilinear_contract={},
        t1=t1,
        t2=t2_empty,
        t3=t3,
        parp_gate=parp_gate,
        ber_active=False,
        immuno_flagged=False,
        pgx_flag="CLEAR",
        score_moa_bilinear_fn=lambda _p, _m, _c: 0.0,
    )
    mirv = next(d for d in d1_zero if "mirvetuximab" in d.drug_name.lower())
    assert mirv.composite_score == 0.0
    assert mirv.gate_status == "NOT_ASSESSABLE_MISSING_INPUT"
    assert "NOT_ASSESSABLE_MISSING_INPUT" in (mirv.statistical_receipts.get("warnings") or [])
    assert "UNMEASURED_RNA_BIOMARKER" in (mirv.statistical_receipts.get("warnings") or [])

    # Unclamped signed 8Dx24 bilinear: negative b_score must strictly lower composite_score vs 0.0
    d1_neg, _ = build_door1_dynamic_ranked_drugs(
        patient_8d={},
        bilinear_contract={},
        t1=t1,
        t2=t2_empty,
        t3=t3,
        parp_gate=parp_gate,
        ber_active=False,
        immuno_flagged=False,
        pgx_flag="CLEAR",
        score_moa_bilinear_fn=lambda _p, _m, _c: -0.30,
    )
    ola_zero = next(d for d in d1_zero if "olaparib" in d.drug_name.lower())
    ola_neg = next(d for d in d1_neg if "olaparib" in d.drug_name.lower())
    assert ola_neg.composite_score < ola_zero.composite_score
    assert ola_neg.statistical_receipts["signed_bilinear_contribution"] < 0.0

    t2_hib = Tier2TranscriptomicInput(post_H_clean=1.2, post_S_sen=1.4, z_BCL2L1=1.1, z_MCL1=-0.5)
    d2_zero, _ = build_door2_dynamic_ranked_drugs(
        patient_8d={},
        bilinear_contract={},
        t1=t1,
        t2=t2_hib,
        t3=t3,
        pgx_flag="CLEAR",
        score_moa_bilinear_fn=lambda _p, _m, _c: 0.0,
    )
    d2_neg, _ = build_door2_dynamic_ranked_drugs(
        patient_8d={},
        bilinear_contract={},
        t1=t1,
        t2=t2_hib,
        t3=t3,
        pgx_flag="CLEAR",
        score_moa_bilinear_fn=lambda _p, _m, _c: -0.30,
    )
    nav_zero = next(d for d in d2_zero if "navitoclax" in d.drug_name.lower())
    nav_neg = next(d for d in d2_neg if "navitoclax" in d.drug_name.lower())
    assert nav_neg.composite_score < nav_zero.composite_score
    assert nav_neg.statistical_receipts["signed_bilinear_contribution"] < 0.0
