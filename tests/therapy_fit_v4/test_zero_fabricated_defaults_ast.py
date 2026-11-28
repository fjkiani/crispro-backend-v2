"""Meter M3 — AST gate banning fabricated RNA defaults and legacy slop in v14_subgates (RUO)."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
SUBGATES = _ROOT / "api/services/therapy_fit_v4/v14_subgates.py"
SUBGATE_MODULES = [
    _ROOT / "api/services/therapy_fit_v4/v14_subgates.py",
    _ROOT / "api/services/therapy_fit_v4/v14_artifact_loaders.py",
    _ROOT / "api/services/therapy_fit_v4/v14_evo2_tier1_dosage.py",
    _ROOT / "api/services/therapy_fit_v4/v14_orthogonal_subgates.py",
    _ROOT / "api/services/therapy_fit_v4/v14_door1_scorer.py",
    _ROOT / "api/services/therapy_fit_v4/v14_door2_scorer.py",
]


def _combined_subgates_source() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in SUBGATE_MODULES if p.exists())

FORBIDDEN_SUBSTRINGS = [
    "has_depmap_triad",
    "drv_tw37",
    "0.52 + 0.46",
    "post_H_clean, -0.80",
    "post_S_sen, -0.40",
    "z_ccne1=2.2",
    "z_myc=1.5",
    "op4_subgate",
]

FORBIDDEN_AST_NAMES = {
    "has_depmap_triad",
    "drv_tw37",
    "drv_navitoclax",
    "drv_dasatinib",
    "drv_paricalcitol",
    "op4_subgate",
}

FORBIDDEN_IMPORT_MODULES = {
    "patent_falsification_tensors",
    "run_8d_patent_falsification_additive_dilution",
}

REQUIRED_SUBSTRINGS = [
    "_door2_composite_from_ml",
    "get_statistical_admissibility_operator",
    "calibrated_response_prob",
    "ASSAY_DISCORDANT_PRISM_DOOR2_VS_CTRPV2_DDR",
    '"or_high_risk_clinical_in_molecular_rule": False',
    "UNMEASURED_RNA_BIOMARKER",
    "BH3_ESCAPE_BCL2A1_HIGH",
]


def test_m3_ast_walk_zero_legacy_nodes_and_imports() -> None:
    for mod_path in SUBGATE_MODULES:
        text = mod_path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(mod_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id not in FORBIDDEN_AST_NAMES, (
                    f"Forbidden AST variable/callable {node.id!r} in {mod_path.name} at line {node.lineno}"
                )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    for banned in FORBIDDEN_IMPORT_MODULES:
                        assert banned not in alias.name, (
                            f"Forbidden import {alias.name!r} in {mod_path.name} at line {node.lineno}"
                        )
            elif isinstance(node, ast.ImportFrom) and node.module:
                for banned in FORBIDDEN_IMPORT_MODULES:
                    assert banned not in node.module, (
                        f"Forbidden from-import {node.module!r} in {mod_path.name} at line {node.lineno}"
                    )


@pytest.mark.parametrize("needle", FORBIDDEN_SUBSTRINGS)
def test_m3_forbidden_patterns_absent(needle: str) -> None:
    text = _combined_subgates_source()
    assert needle not in text, f"forbidden pattern {needle!r} found in v14_subgates modules"


@pytest.mark.parametrize("needle", REQUIRED_SUBSTRINGS)
def test_m3_required_patterns_present(needle: str) -> None:
    text = _combined_subgates_source()
    assert needle in text, f"required pattern {needle!r} missing from v14_subgates modules"