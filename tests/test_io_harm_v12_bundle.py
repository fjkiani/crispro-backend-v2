"""IO harm v12 fields on live bundle_io_harm path."""

from __future__ import annotations

from api.services.ayesha_fit.bundle_io_harm import compute_io_harm_prevention


def test_io_harm_v12_expression_fields_on_bundle_path() -> None:
    profile = {
        "disease": "ovarian_cancer_hgs",
        "tumor_context": {"cancer_type": "hgsoc", "msi_status": "MSS", "tmb_score": 5},
        "io_v12_context": "Gide_PRJEB23709|pretreatment",
    }
    v3 = __import__(
        "api.services.immunotherapy.cart_ici_v3",
        fromlist=["load_v3_contract"],
    ).load_v3_contract()
    row = next(
        r
        for r in v3["v12"]["patient_inputs"]["melanoma"]
        if r["patient_id"] == "PD1_35" and r["timepoint"] == "pretreatment"
    )
    genes = ["TCF7", "ZNF683", "GNLY", "CD8A", "CD8B", "CD4", "IL7R", "FOXP3", "IL2RA"]
    expression = {g: row[f"expr_{g}"] for g in genes}
    expression.update(
        {
            "HLA-DRA": 2.0,
            "CD74": 2.0,
            "FAP": 2.0,
            "CD80": 0.1,
            "CD86": 0.1,
            "MFAP4": 1.5,
        }
    )
    profile["expression_data"] = expression
    efficacy_stub = {"pathway_scores": {"io": 0.1}, "drugs": []}
    out = compute_io_harm_prevention(profile, efficacy_stub)

    assert "io_harm_v12" in out
    assert out.get("e_effector_hobit_gnly") is not None
    assert out.get("s_triad_helper_treg") is not None
    assert isinstance(out.get("post_nact_cxcl10_mfap4_barrier"), dict)
    assert out.get("post_nact_cxcl10_mfap4_barrier", {}).get("apCAF_Trap_linear", 0) > 0
