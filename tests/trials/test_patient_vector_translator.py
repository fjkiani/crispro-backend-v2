"""
Patient vector translator — real pytest module (W3 conversion).

Converted from a print/sys.exit harness to real pytest so that:
  (a) pytest collection no longer crashes with INTERNALERROR (sys.exit at import), and
  (b) these biology invariants become part of the regression gate.

Every assertion from the original harness is preserved 1:1 (plan acceptance §1).
Module is loaded by file path to bypass the package __init__ side-effects.
"""
import importlib.util
import sys

import pytest


def _load_translator():
    from pathlib import Path
    repo_root = str(Path(__file__).resolve().parents[2])
    spec = importlib.util.spec_from_file_location(
        "patient_vector_translator",
        repo_root + "/api/services/trials/patient_vector_translator.py",
    )
    m = importlib.util.module_from_spec(spec)
    sys.modules["patient_vector_translator"] = m
    spec.loader.exec_module(m)
    return m


_M = _load_translator()
translate_profile, AXES = _M.translate_profile, _M.AXES


def approx(a, b, tol=1e-9):
    return abs(a - b) <= tol


# --- single-axis mutation / biomarker mappings ---------------------------------
def test_kras_g12d_mapk_high():
    assert translate_profile(mutations=["KRAS G12D"]).vector["mapk"] >= 0.9


def test_kras_g12d_others_zero():
    r = translate_profile(mutations=["KRAS G12D"])
    assert all(r.vector[a] == 0 for a in AXES if a != "mapk")


def test_kras_g12d_parsed_gene():
    assert translate_profile(mutations=["KRAS G12D"]).parsed_genes == ["KRAS"]


def test_tp53_rss_positive():
    assert translate_profile(mutations=["TP53"]).vector["rss"] > 0


def test_brca1_ddr_high():
    assert translate_profile(mutations=["BRCA1"]).vector["ddr"] >= 0.9


def test_pik3ca_pi3k_positive():
    assert translate_profile(mutations=["PIK3CA H1047R"]).vector["pi3k"] > 0


def test_her2_amplified_high():
    assert translate_profile(biomarkers={"HER2": "amplified"}).vector["her2"] >= 0.9


# --- IO / immune biomarker logic (the lineage-safety-critical axis) -------------
def test_msi_high_io_high():
    assert translate_profile(biomarkers={"MSI": "MSI-H"}).vector["io"] >= 0.9


def test_mss_io_zero():
    assert translate_profile(biomarkers={"MSI": "MSS"}).vector["io"] == 0.0


def test_pdl1_negative_io_zero():
    assert translate_profile(biomarkers={"PD_L1": "<1%"}).vector["io"] == 0.0


def test_pdl1_high_io_high():
    assert translate_profile(biomarkers={"PD_L1": "50%"}).vector["io"] >= 0.8


def test_pdl1_20pct_io_midpoint():
    assert approx(translate_profile(biomarkers={"PD_L1": "20%"}).vector["io"], 0.4)


# --- unknown / empty conservatism ----------------------------------------------
def test_unknown_gene_all_zero():
    assert translate_profile(mutations=["FOOBAR1 X99Y"]).is_zero


def test_unknown_gene_tracked_unmapped():
    r = translate_profile(mutations=["FOOBAR1 X99Y"])
    assert "FOOBAR1 X99Y" in r.unmapped_tokens


def test_empty_profile_is_zero():
    assert translate_profile().is_zero


def test_mss_pdl1_negative_is_zero():
    assert translate_profile(biomarkers={"MSI": "MSS", "PD_L1": "<1%"}).is_zero


# --- canonical CRC MSS profile (KRAS/TP53, MSS, PD-L1<1%) -----------------------
@pytest.fixture(scope="module")
def canonical():
    return translate_profile(
        mutations=["KRAS G12D", "TP53"],
        biomarkers={"MSI": "MSS", "PD_L1": "<1%"},
    )


def test_canonical_mapk_high(canonical):
    assert canonical.vector["mapk"] >= 0.9


def test_canonical_rss_positive(canonical):
    assert canonical.vector["rss"] > 0


def test_canonical_io_zero(canonical):
    # MSS + PD-L1<1% must NOT produce any io signal — lineage-safety invariant.
    assert canonical.vector["io"] == 0.0


def test_canonical_not_zero(canonical):
    assert not canonical.is_zero
