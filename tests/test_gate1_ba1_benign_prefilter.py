"""Gate-1 BA1 / ClinVar / synonymous pre-filter (RUO).

Pre-filter runs after the consequence-first LOF bypass and before Evo2 missense
band gating. Missing gnomAD/ClinVar fields fail open to the existing Evo2 gate.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from api.services.synthetic_lethality.models import (
    EssentialityLevel,
    GeneEssentialityScore,
    MutationInput,
    SyntheticLethalityRequest,
)
from api.services.synthetic_lethality.v3_contract.merge import (
    ANCHOR_GATE_BA1_SUPPRESSED,
    ANCHOR_GATE_CLINVAR_SUPPRESSED,
    ANCHOR_GATE_PASS,
    ANCHOR_GATE_SUPPRESSED,
    ANCHOR_GATE_SYNONYMOUS_SUPPRESSED,
    evaluate_anchor_gate,
    variant_passes_anchor_gate,
)


def _score(
    gene: str,
    *,
    nats: Optional[float],
    band: Optional[str],
    evo2_called: bool = True,
    truncation: bool = False,
    frameshift: bool = False,
    splice: bool = False,
) -> GeneEssentialityScore:
    flags: Dict[str, Any] = {
        "evo2_called": evo2_called,
        "truncation": truncation,
        "frameshift": frameshift,
        "splice": splice,
        "evo2_disabled": False,
    }
    if nats is not None:
        flags["evo2_delta_nats"] = nats
    if band is not None:
        flags["evo2_disruption_band"] = band
    return GeneEssentialityScore(
        gene=gene,
        essentiality_score=0.4,
        essentiality_level=EssentialityLevel.LOW,
        sequence_disruption=0.9 if (nats or 0) >= 12 else 0.05,
        pathway_impact="",
        functional_consequence="",
        flags=flags,
        evo2_raw_delta=0.0,
        evo2_window_used=4096 if evo2_called else 0,
        confidence=0.8,
    )


def _with_af(mutation: MutationInput, af: Optional[float]) -> MutationInput:
    object.__setattr__(mutation, "gnomad_af", af)
    return mutation


def test_atm_pro1054arg_common_missense_ba1_suppressed():
    mutation = _with_af(
        MutationInput(
            gene="ATM",
            hgvs_p="p.Pro1054Arg",
            hgvs_c="c.3161C>G",
            consequence="missense_variant",
        ),
        0.0226,
    )
    score = _score("ATM", nats=55.39, band="HIGH_CONFIDENCE")
    assert variant_passes_anchor_gate(mutation, score, evo2_disabled=False) is False
    gate = evaluate_anchor_gate(
        SyntheticLethalityRequest(mutations=[mutation], disease="ovarian"),
        [score],
        evo2_disabled=False,
    )
    assert gate["anchor_gate"] == ANCHOR_GATE_BA1_SUPPRESSED
    assert gate["details"][0]["suppress_reason"] == ANCHOR_GATE_BA1_SUPPRESSED
    assert "ATM" in gate["suppressed_genes"]


def test_atm_gly392_synonymous_suppressed_despite_high_nats():
    mutation = MutationInput(
        gene="ATM",
        hgvs_p="p.Gly392=",
        hgvs_c="c.1176C>G",
        consequence="synonymous_variant",
    )
    score = _score("ATM", nats=15.77, band="HIGH_CONFIDENCE")
    assert variant_passes_anchor_gate(mutation, score, evo2_disabled=False) is False
    gate = evaluate_anchor_gate(
        SyntheticLethalityRequest(mutations=[mutation], disease="ovarian"),
        [score],
        evo2_disabled=False,
    )
    assert gate["anchor_gate"] == ANCHOR_GATE_SYNONYMOUS_SUPPRESSED
    assert gate["details"][0]["suppress_reason"] == ANCHOR_GATE_SYNONYMOUS_SUPPRESSED


def test_mbd4_and_brca1_frameshift_still_pass_lof_rescue():
    mbd4 = MutationInput(
        gene="MBD4",
        hgvs_c="c.939dup",
        hgvs_p="p.Lys314*",
        consequence="frameshift_variant",
    )
    brca1 = MutationInput(
        gene="BRCA1",
        hgvs_p="p.Glu1683fs",
        consequence="frameshift_variant",
    )
    s_mbd4 = _score("MBD4", nats=5.92, band="LOW_OR_BENIGN_RANGE", frameshift=True, truncation=True)
    s_brca1 = _score("BRCA1", nats=3.81, band="LOW_OR_BENIGN_RANGE", frameshift=True, truncation=True)
    assert variant_passes_anchor_gate(mbd4, s_mbd4, evo2_disabled=False) is True
    assert variant_passes_anchor_gate(brca1, s_brca1, evo2_disabled=False) is True
    # Common AF must not override truncating LOF rescue.
    _with_af(mbd4, 0.05)
    assert variant_passes_anchor_gate(mbd4, s_mbd4, evo2_disabled=False) is True


def test_tp53_rare_missense_still_passes_evo2_band():
    mutation = MutationInput(
        gene="TP53",
        hgvs_p="p.Arg175His",
        consequence="missense_variant",
    )
    object.__setattr__(mutation, "gnomad_af", 0.0)
    score = _score("TP53", nats=12.19, band="HIGH_CONFIDENCE")
    assert variant_passes_anchor_gate(mutation, score, evo2_disabled=False) is True
    gate = evaluate_anchor_gate(
        SyntheticLethalityRequest(mutations=[mutation], disease="ovarian"),
        [score],
        evo2_disabled=False,
    )
    assert gate["anchor_gate"] == ANCHOR_GATE_PASS
    assert "TP53" in gate["passing_genes"]


def test_brca1_e1038g_no_af_still_evo2_subthreshold_suppressed():
    mutation = MutationInput(
        gene="BRCA1",
        hgvs_p="p.E1038G",
        consequence="missense_variant",
    )
    score = _score("BRCA1", nats=0.61, band="LOW_OR_BENIGN_RANGE")
    assert variant_passes_anchor_gate(mutation, score, evo2_disabled=False) is False
    gate = evaluate_anchor_gate(
        SyntheticLethalityRequest(mutations=[mutation], disease="ovarian"),
        [score],
        evo2_disabled=False,
    )
    assert gate["anchor_gate"] == ANCHOR_GATE_SUPPRESSED
    assert gate["details"][0]["suppress_reason"] == ANCHOR_GATE_SUPPRESSED


def test_clinvar_two_star_benign_suppressed_one_star_not():
    score = _score("BRCA1", nats=18.0, band="HIGH_CONFIDENCE")
    two_star_benign = MutationInput(
        gene="BRCA1",
        hgvs_p="p.E1038G",
        consequence="missense_variant",
        clinvar_significance="Benign",
        clinvar_review_stars=2,
    )
    two_star_likely = MutationInput(
        gene="BRCA1",
        hgvs_p="p.E1038G",
        consequence="missense_variant",
        clinvar_significance="Likely_benign",
        clinvar_review_stars=2,
    )
    one_star_benign = MutationInput(
        gene="BRCA1",
        hgvs_p="p.E1038G",
        consequence="missense_variant",
        clinvar_significance="Benign",
        clinvar_review_stars=1,
    )
    assert variant_passes_anchor_gate(two_star_benign, score, evo2_disabled=False) is False
    assert variant_passes_anchor_gate(two_star_likely, score, evo2_disabled=False) is False
    gate = evaluate_anchor_gate(
        SyntheticLethalityRequest(mutations=[two_star_benign], disease="ovarian"),
        [score],
        evo2_disabled=False,
    )
    assert gate["anchor_gate"] == ANCHOR_GATE_CLINVAR_SUPPRESSED
    assert gate["details"][0]["suppress_reason"] == ANCHOR_GATE_CLINVAR_SUPPRESSED
    assert variant_passes_anchor_gate(one_star_benign, score, evo2_disabled=False) is True


def test_missing_af_and_clinvar_fail_open_to_existing_evo2_gate():
    mutation = MutationInput(
        gene="TP53",
        hgvs_p="p.Arg175His",
        consequence="missense_variant",
    )
    score = _score("TP53", nats=12.19, band="HIGH_CONFIDENCE")
    assert mutation.gnomad_af is None
    assert mutation.clinvar_significance is None
    assert mutation.clinvar_review_stars is None
    assert variant_passes_anchor_gate(mutation, score, evo2_disabled=False) is True
