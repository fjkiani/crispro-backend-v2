"""
test_mbd4_atr_promotion.py — locks down the MBD4 × ATR/WEE1 tier promotion patch.

Source of truth for every assertion below:
  /mnt/results/tumor_board_evidence_chain.json  (manuscript_repo_sha_at_audit =
  d33f6403fb11b314c86fa74d9c56e07b7ac3d7b1).

Coverage (per PLAN.md "Test cases"):
  1. Tier flip       — ATR/WEE1 row reaches "Strong candidate dependency axis".
  2. Schema bugs     — GDSC override cell now uses GDSC2 / delta_ln_ic50 /
                       manuscript-artifact pmid (NOT GDSC1 / delta_ic50_log2 /
                       internal:crispro-mbd4-atr-gdsc-v1).
  3. Claim-type     — ATR=primary_new_candidate_axis, PARP=falsified_mechanism,
                       CYTIDINE=validated_benchmark, untouched axes = None.
  4. Modality enum  — STRESS_TEST, AXIS_PARTNER, FALSIFICATION_ARM all exist
                       and 6 aux cells of those types are attached to the row.
  5. Regression     — MBD4 × CYTIDINE_ANALOGS still "Validated SL therapeutic
                       lever" (gold-standard axis unchanged).
  6. Drug-bridge    — Strong tier still passes tier_allows_drug_recommendation
                       (the three ATR/WEE1 inhibitors continue to be eligible).
  7. Effect-size    — GDSC override carries the locked LN_IC50 Cohen's d
                       (-0.5032867186922607). Catches accidental drift to the
                       AUC d (-0.557).

Locked decision (PLAN.md "Schema-bug regression"): the GDSC override's
`effect_size` field holds the LN_IC50 d (the primary endpoint), NOT the AUC d.
Option A from the prior session.
"""

from __future__ import annotations

import pytest

from api.services.synthetic_lethality.v3.multimodal.literature_receipts import (
    get_auxiliary_evidence,
    get_falsification_narrative,
    get_literature_receipts,
    get_manuscript_claim_type,
)
from api.services.synthetic_lethality.v3.multimodal.matrix_builder import (
    build_evidence_matrix,
)
from api.services.synthetic_lethality.v3.multimodal.models import (
    CandidateAxis,
    Modality,
    ModalityStatus,
    MultiModalQueryInput,
)
from api.services.synthetic_lethality.v3_contract.matrix import (
    tier_allows_drug_recommendation,
)

# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

# Acceptable rule IDs for the tier flip. Either rule indicates a legitimate
# promotion to Strong: the base rule fires when n_positive ≥ 2 AND a pharma
# cell is POSITIVE (true here because we added aux cells AND the GDSC override
# cell is POSITIVE); the manuscript rule is the typed fallback that fires when
# the base ladder cannot reach Strong on its own.
ACCEPTABLE_STRONG_RULES = {
    "base_strong_crispr_or_pharma_multi_positive",
    "manuscript_primary_candidate_with_stress_test_confirmation",
}


@pytest.fixture(scope="module")
def mbd4_matrix():
    """Build the MBD4 evidence matrix with literature receipts ON.

    No live CRISPR / PRISM / GDSC caches are loaded — every standard
    cell starts MISSING, then the receipt override layer (Step 4 in
    matrix_builder) supplies the manuscript GDSC2 POSITIVE cell plus
    the 6 auxiliary cells.
    """
    query = MultiModalQueryInput(
        gene="MBD4",
        cancer_type=None,
        include_literature_receipts=True,
    )
    return build_evidence_matrix(query)


def _row_by_axis(matrix, axis):
    """Look up the row for a given CandidateAxis."""
    for row in matrix.rows:
        if row.axis == axis:
            return row
    raise AssertionError(f"axis {axis} not present in matrix.rows")


# ---------------------------------------------------------------------------
# Test 1 — Tier flip
# ---------------------------------------------------------------------------

def test_atr_wee1_row_promoted_to_strong(mbd4_matrix):
    """ATR/WEE1 row crosses from Mechanistic-only to Strong after the patch."""
    row = _row_by_axis(mbd4_matrix, CandidateAxis.ATR_WEE1)

    assert row.recommendation_tier == "Strong candidate dependency axis", (
        f"expected Strong, got {row.recommendation_tier!r} "
        f"(rule_id={row.tier_fusion_rule_id!r})"
    )

    # n_positive_modalities() returns the count of standard POSITIVE cells.
    # The auxiliary count is reported separately via auxiliary_positive_modalities().
    n_standard_pos = len(row.positive_modalities())
    n_aux_pos = len(row.auxiliary_positive_modalities())
    total_pos = n_standard_pos + n_aux_pos
    assert total_pos >= 6, (
        f"expected >= 6 total positive modalities "
        f"(standard={n_standard_pos} + aux={n_aux_pos}), got {total_pos}"
    )

    assert row.tier_fusion_rule_id in ACCEPTABLE_STRONG_RULES, (
        f"rule_id {row.tier_fusion_rule_id!r} not in acceptable set "
        f"{ACCEPTABLE_STRONG_RULES}"
    )


# ---------------------------------------------------------------------------
# Test 2 — Schema-bug fixes on the GDSC override cell
# ---------------------------------------------------------------------------

def test_gdsc_override_cell_schema_bugs_fixed():
    """Validates the three documented schema bugs are corrected.

    Pre-fix (HEAD 9190a1f31...):
      drug_screen_dataset = "GDSC1"
      [unit field]        = delta_ic50_log2 = -1.05 (wrong unit, wrong shape)
      pmids[0]            = "internal:crispro-mbd4-atr-gdsc-v1"

    Post-fix (this PR):
      drug_screen_dataset = "GDSC2"
      delta_ln_ic50       = -0.7324529879649893
      pmids[0]            = github.com/fjkiani/crispro@d33f640:.../canonical_atr_wee1_rerun.json
    """
    cells = get_literature_receipts("MBD4", CandidateAxis.ATR_WEE1)
    assert "gdsc" in cells, "expected 'gdsc' key in MBD4 × ATR_WEE1 receipts"
    gdsc = cells["gdsc"]

    # Bug 1: dataset label
    assert gdsc.drug_screen_dataset == "GDSC2", (
        f"expected drug_screen_dataset='GDSC2', got "
        f"{gdsc.drug_screen_dataset!r}"
    )

    # Bug 2: unit-field rename. The field is now delta_ln_ic50 with a real
    # value; the model no longer carries delta_ic50_log2 at all.
    assert gdsc.delta_ln_ic50 is not None, (
        "delta_ln_ic50 must be populated post-fix"
    )
    assert not hasattr(gdsc, "delta_ic50_log2"), (
        "delta_ic50_log2 must be removed from the model "
        "(full rename per PLAN.md)"
    )

    # Bug 3: opaque internal pmid replaced with manuscript artifact URL.
    assert gdsc.pmids, "pmids list must not be empty post-fix"
    assert gdsc.pmids[0].startswith("github.com/fjkiani/crispro@"), (
        f"pmids[0] must point at the manuscript artifact, got "
        f"{gdsc.pmids[0]!r}"
    )
    assert "internal:" not in gdsc.pmids[0], (
        "the opaque 'internal:crispro-mbd4-atr-gdsc-v1' pmid must be replaced"
    )


# ---------------------------------------------------------------------------
# Test 3 — Manuscript claim type on every MBD4 row
# ---------------------------------------------------------------------------

def test_manuscript_claim_type_assignments(mbd4_matrix):
    """Each row carries the right typed claim (or None for untouched axes)."""
    expected = {
        CandidateAxis.ATR_WEE1:         "primary_new_candidate_axis",
        CandidateAxis.PARP_INHIBITORS:  "falsified_mechanism",
        CandidateAxis.CYTIDINE_ANALOGS: "validated_benchmark",
        CandidateAxis.WRN:              None,
        CandidateAxis.IMMUNOTHERAPY:    None,
        CandidateAxis.PKMYT1:           None,
    }

    for axis, want in expected.items():
        row = _row_by_axis(mbd4_matrix, axis)
        assert row.manuscript_claim_type == want, (
            f"axis {axis.name}: expected claim_type={want!r}, got "
            f"{row.manuscript_claim_type!r}"
        )

    # Also exercise the typed-lookup helper directly to keep it under test.
    assert get_manuscript_claim_type("MBD4", CandidateAxis.ATR_WEE1) == \
        "primary_new_candidate_axis"
    assert get_manuscript_claim_type("MBD4", CandidateAxis.PARP_INHIBITORS) == \
        "falsified_mechanism"
    assert get_manuscript_claim_type("MBD4", CandidateAxis.CYTIDINE_ANALOGS) == \
        "validated_benchmark"
    assert get_manuscript_claim_type("MBD4", CandidateAxis.WRN) is None

    # PARP row must also carry the falsification_narrative (populated at
    # matrix_builder Step 4d from _FALSIFICATION_NARRATIVES). The other two
    # typed-claim rows (ATR primary_new_candidate, cytidine validated_benchmark)
    # must NOT carry a narrative — narrative is exclusive to falsified_mechanism.
    parp_row = _row_by_axis(mbd4_matrix, CandidateAxis.PARP_INHIBITORS)
    assert parp_row.falsification_narrative, (
        "PARP row must carry a populated falsification_narrative"
    )
    atr_row = _row_by_axis(mbd4_matrix, CandidateAxis.ATR_WEE1)
    cyt_row = _row_by_axis(mbd4_matrix, CandidateAxis.CYTIDINE_ANALOGS)
    assert atr_row.falsification_narrative is None
    assert cyt_row.falsification_narrative is None


# ---------------------------------------------------------------------------
# Test 4 — Modality enum + auxiliary cells iterator
# ---------------------------------------------------------------------------

def test_new_modality_enum_members_exist():
    """The 3 new Modality enum members are defined."""
    assert Modality.STRESS_TEST.value == "stress_test"
    assert Modality.AXIS_PARTNER.value == "axis_partner"
    assert Modality.FALSIFICATION_ARM.value == "falsification_arm"


def test_auxiliary_evidence_attached_to_atr_row(mbd4_matrix):
    """The ATR/WEE1 row exposes the 6 manuscript-grounded aux cells.

    Per the receipt fixture:
      4 × STRESS_TEST (all POSITIVE)
      1 × AXIS_PARTNER  (MIXED — adavosertib/WEE1, sub-threshold)
      1 × FALSIFICATION_ARM (POSITIVE — PARP1 expression rules out PARP-trap)
    """
    row = _row_by_axis(mbd4_matrix, CandidateAxis.ATR_WEE1)

    assert len(row.auxiliary_evidence) == 6, (
        f"expected 6 auxiliary cells, got {len(row.auxiliary_evidence)}"
    )

    by_modality = {}
    for cell in row.auxiliary_evidence:
        by_modality.setdefault(cell.modality, []).append(cell)

    assert len(by_modality.get(Modality.STRESS_TEST, [])) == 4, (
        "expected 4 stress_test aux cells"
    )
    assert len(by_modality.get(Modality.AXIS_PARTNER, [])) == 1, (
        "expected 1 axis_partner aux cell"
    )
    assert len(by_modality.get(Modality.FALSIFICATION_ARM, [])) == 1, (
        "expected 1 falsification_arm aux cell"
    )

    # All aux cells must carry the manuscript-receipt provenance tag.
    for cell in row.auxiliary_evidence:
        assert cell.origin_system == "manuscript_receipt", (
            f"aux cell {cell.modality.value} has origin_system="
            f"{cell.origin_system!r}, expected 'manuscript_receipt'"
        )

    # The stress-test counter helper should report 4 POSITIVE stress tests.
    assert row.auxiliary_stress_test_count() == 4

    # Spot-check the axis_partner is honestly encoded as MIXED.
    axis_partner = by_modality[Modality.AXIS_PARTNER][0]
    assert axis_partner.status == ModalityStatus.MIXED, (
        f"axis_partner must be MIXED (sub-threshold per manuscript), got "
        f"{axis_partner.status}"
    )

    # And the falsification_arm is POSITIVE (successfully ruling out PARP-trap
    # is positive evidence for ATR — see PLAN.md "Explicit assumptions" §4).
    falsification = by_modality[Modality.FALSIFICATION_ARM][0]
    assert falsification.status == ModalityStatus.POSITIVE


# ---------------------------------------------------------------------------
# Test 5 — Regression: cytidine analogs tier untouched
# ---------------------------------------------------------------------------

def test_cytidine_analogs_remains_validated(mbd4_matrix):
    """Gold-standard axis must not regress under additive schema change."""
    row = _row_by_axis(mbd4_matrix, CandidateAxis.CYTIDINE_ANALOGS)
    assert row.recommendation_tier == "Validated SL therapeutic lever", (
        f"cytidine regression: tier={row.recommendation_tier!r} "
        f"(rule_id={row.tier_fusion_rule_id!r})"
    )
    # And the row carries no auxiliary evidence (we only attached it to ATR).
    assert row.auxiliary_evidence == []


# ---------------------------------------------------------------------------
# Test 6 — Regression: drug-bridge still admits ATR/WEE1 inhibitors
# ---------------------------------------------------------------------------

def test_drug_bridge_admits_atr_wee1_inhibitors_post_fix(mbd4_matrix):
    """All three drugs in the axis label must continue to be eligible.

    Pre-fix: tier was 'Mechanistic candidate only' → eligible.
    Post-fix: tier is 'Strong candidate dependency axis' → also eligible
    (in fact more confidently so). This test catches any change that would
    accidentally remove Strong from MATRIX_POSITIVE_TIERS.
    """
    row = _row_by_axis(mbd4_matrix, CandidateAxis.ATR_WEE1)
    tier = row.recommendation_tier
    assert tier_allows_drug_recommendation(tier), (
        f"tier {tier!r} no longer admits drug recommendations — would block "
        f"ceralasertib / adavosertib / berzosertib"
    )

    # And the three other matrix-positive tiers are still all admissible.
    for t in (
        "Validated SL therapeutic lever",
        "Strong candidate dependency axis",
        "Mechanistic candidate only",
    ):
        assert tier_allows_drug_recommendation(t), (
            f"tier {t!r} unexpectedly rejected by drug-bridge"
        )


# ---------------------------------------------------------------------------
# Test 7 — Locked effect_size matches LN_IC50 Cohen's d
# ---------------------------------------------------------------------------

def test_gdsc_override_effect_size_is_ln_ic50_d():
    """Effect-size locked to LN_IC50 d, not AUC d. Catches accidental drift.

    Source (tumor_board_evidence_chain.json, primary_endpoint block):
      LN_IC50 Cohen's d = -0.5032867186922607  (the locked value)
      AUC      Cohen's d = -0.557              (NOT what the receipt holds)

    Per PLAN.md "Schema-bug regression" — Option A:
      ModalityEvidence.effect_size carries the LN_IC50 d (primary endpoint).
    """
    cells = get_literature_receipts("MBD4", CandidateAxis.ATR_WEE1)
    gdsc = cells["gdsc"]

    # Locked LN_IC50 d (from manuscript artifact primary_endpoint block).
    assert gdsc.effect_size == pytest.approx(-0.5032867186922607, rel=1e-12), (
        f"effect_size drifted off the locked LN_IC50 d. got {gdsc.effect_size}"
    )

    # And the LN_IC50 delta and p-value match the same artifact block.
    assert gdsc.delta_ln_ic50 == pytest.approx(-0.7324529879649893, rel=1e-12)
    assert gdsc.p_value == pytest.approx(0.021484496737088882, rel=1e-12)
    # AUC delta is the secondary metric, also from the same block.
    assert gdsc.delta_auc == pytest.approx(-0.05564297952485164, rel=1e-12)

    # And the cohort size matches the artifact (n_mut=14, n_wt=914).
    assert gdsc.n_mut == 14
    assert gdsc.n_wt == 914


# ---------------------------------------------------------------------------
# Test 9 — PARP row interpretation renders the falsification (Option 4 + 3)
# ---------------------------------------------------------------------------

def test_parp_row_interpretation_renders_falsification(mbd4_matrix):
    """The PARP row's user-facing interpretation must surface the falsification
    explicitly so a tumor-board reader viewing the row in isolation sees:
      (a) which standard-of-care drugs are being disqualified (Option 3: both
          with hedge — drug names + class language),
      (b) the manuscript falsification statistics (n=19 vs 1498, p=0.605),
      (c) the pivot pointer to the recommended ATR/WEE1 axis (ceralasertib),
      (d) the explicit framing that PARP inhibitors are NOT recommended on a
          PARP1-transcriptional-upregulation basis.

    Sources verbatim from /mnt/results/tumor_board_evidence_chain.json
    (manuscript_repo_sha_at_audit = d33f6403fb11b314c86fa74d9c56e07b7ac3d7b1).
    """
    row = _row_by_axis(mbd4_matrix, CandidateAxis.PARP_INHIBITORS)

    # Field is populated.
    assert row.falsification_narrative is not None
    # Lookup helper also returns the same string.
    via_helper = get_falsification_narrative("MBD4", CandidateAxis.PARP_INHIBITORS)
    assert via_helper == row.falsification_narrative

    interp = row.interpretation or ""
    assert interp, "row.interpretation must be a non-empty string post-fuse"

    # (a) Specific drug names (Option 3: both with hedge) — these are the
    # ones a tumor-board clinician would otherwise consider.
    assert "olaparib" in interp.lower(), (
        "PARP interpretation must name olaparib explicitly"
    )
    assert "talazoparib" in interp.lower(), (
        "PARP interpretation must name talazoparib explicitly"
    )
    # And class-language hedge so the prose stays evergreen.
    assert "PARP inhibitor" in interp, (
        "PARP interpretation must reference 'PARP inhibitors' as a class"
    )

    # (b) Falsification stats from the manuscript artifact.
    assert "p=0.605" in interp, "missing p=0.605 falsification statistic"
    assert "n=19" in interp and "1498" in interp, (
        "missing cohort sizes (n=19 vs 1498)"
    )

    # (c) Pivot pointer to ATR/WEE1 axis (ceralasertib).
    assert "ceralasertib" in interp.lower(), (
        "PARP interpretation must point at ceralasertib (ATR axis pivot)"
    )
    assert "ATR" in interp, "PARP interpretation must name the ATR axis"

    # (d) Explicit framing.
    assert "NOT recommended" in interp or "not recommended" in interp.lower(), (
        "PARP interpretation must explicitly state PARP inhibitors are not "
        "recommended"
    )
    assert "manuscript-falsified" in interp, (
        "PARP interpretation must carry the (manuscript-falsified) tier annotation"
    )

    # Tier remains Mechanistic — falsification annotates, does not promote.
    assert row.recommendation_tier == "Mechanistic candidate only", (
        f"PARP tier must remain Mechanistic (zero positive cells); got "
        f"{row.recommendation_tier!r}"
    )


# ---------------------------------------------------------------------------
# Test 10 — Manuscript escalation precludes RS double-escalation
# ---------------------------------------------------------------------------

def test_manuscript_escalation_precludes_rs_double_escalation():
    """Lock the precedence invariant: when the manuscript rule reaches Strong
    on its own, RS modulation must NOT also fire on the same row.

    Verified against modality_fuser.py:
      - Manuscript escalation block runs FIRST and sets base_tier="Strong"
        when manuscript_claim_type=='primary_new_candidate_axis' and
        auxiliary_stress_test_count() >= 3, with no standard POSITIVE cells.
      - RS modulation block runs AFTER and is guarded by
        base_tier == "Mechanistic candidate only" (modality_fuser.py:254).
      - Therefore manuscript escalation silently precludes the RS branch.

    Important nuance: with CRISPR POSITIVE, the BASE ladder reaches Strong
    on its own (rule_id="base_strong_crispr_or_pharma_multi_positive") via
    (crispr_pos AND n_positive >= 2). So the "manuscript vs RS" precedence
    is only observable when standard POSITIVE cells are MISSING — that is the
    code path that exercises the manuscript escalation branch directly.

    Construction:
      Case A: ATR_WEE1 axis, all 7 standard cells MISSING, 4 stress_test aux
              cells (clears manuscript threshold), claim_type=primary_new_
              candidate_axis, rs_score=high.
              → Manuscript escalation fires; RS does NOT.
      Case B: Same row WITHOUT claim_type and with CRISPR POSITIVE (so RS has
              its independent-evidence precondition). Base ladder is still
              Mechanistic because n_positive_standard=1.
              → RS modulation fires (rs_high_promote_*).

    Case B is a positive control: it proves Test 10 is exercising the
    fuser branches it claims to be exercising. If Case A's manuscript rule
    silently regressed to falling through to RS, Case B would still pass and
    Case A would fail loudly with the RS rule_id surfacing.
    """
    from api.services.synthetic_lethality.v3.multimodal.modality_fuser import (
        _assign_recommendation_tier_meta,
        _n_positive_modalities_with_aux,
        _weighted_score,
    )
    from api.services.synthetic_lethality.v3.multimodal.models import (
        EvidenceRow,
        ModalityEvidence,
    )
    from api.services.synthetic_lethality.v3.multimodal.replication_stress import (
        RSScore,
    )

    def _aux_pos(modality):
        return ModalityEvidence(
            modality=modality,
            status=ModalityStatus.POSITIVE,
            summary=f"test {modality.value}",
            origin_system="manuscript_receipt",
        )

    def _missing(modality):
        return ModalityEvidence(
            modality=modality,
            status=ModalityStatus.MISSING,
            summary=f"test {modality.value} missing",
        )

    def _build_row(
        *,
        with_manuscript_claim: bool,
        with_crispr_positive: bool,
        with_aux_stress_tests: bool,
    ):
        """Build an ATR/WEE1 row with controllable manuscript-claim, CRISPR
        status, and aux-stress-test presence. Other 6 standard cells stay
        MISSING in both cases.

        with_manuscript_claim=True  + with_crispr_positive=False + with_aux=True
          → Case A: only path to Strong is the manuscript escalation rule.
        with_manuscript_claim=False + with_crispr_positive=True  + with_aux=False
          → Case B: only path to Strong is RS modulation (n_positive_standard=1,
            base ladder stays at Mechanistic, RS promotes Mech→Strong).
        """
        if with_crispr_positive:
            crispr_cell = ModalityEvidence(
                modality=Modality.CRISPR_DEPENDENCY,
                status=ModalityStatus.POSITIVE,
                summary="test crispr positive",
            )
        else:
            crispr_cell = _missing(Modality.CRISPR_DEPENDENCY)
        aux = (
            [_aux_pos(Modality.STRESS_TEST)] * 4
            if with_aux_stress_tests
            else []
        )
        row = EvidenceRow(
            axis=CandidateAxis.ATR_WEE1,
            axis_label="ATR / WEE1 Inhibitors (test)",
            mechanism="test mechanism",
            crispr=crispr_cell,
            expression=_missing(Modality.EXPRESSION_ASSOC),
            prism=_missing(Modality.PRISM_PHARMACOLOGIC),
            gdsc=_missing(Modality.GDSC_PHARMACOLOGIC),
            in_vitro=_missing(Modality.IN_VITRO_FUNCTIONAL),
            in_vivo=_missing(Modality.IN_VIVO_PDX),
            clinical=_missing(Modality.CLINICAL),
            auxiliary_evidence=aux,
            manuscript_claim_type=(
                "primary_new_candidate_axis" if with_manuscript_claim else None
            ),
        )
        return row

    rs_high = RSScore(
        score=0.95,
        level="high",
        contributing_features=["test"],
        weights_applied={"test": 0.95},
        rationale="test high RS",
    )

    # --- Case A: manuscript claim present, CRISPR MISSING. Only path to
    # Strong is the manuscript escalation rule. RS guard
    # (base_tier == "Mechanistic candidate only") becomes silently false
    # after manuscript escalation, so RS does NOT also fire. ---
    row_a = _build_row(with_manuscript_claim=True, with_crispr_positive=False, with_aux_stress_tests=True)
    tier_a, rule_a, _ = _assign_recommendation_tier_meta(
        row_a,
        _weighted_score(row_a),
        _n_positive_modalities_with_aux(row_a),
        rs_score=rs_high,
    )
    assert tier_a == "Strong candidate dependency axis", (
        f"Case A tier: expected Strong, got {tier_a!r}"
    )
    assert rule_a == "manuscript_primary_candidate_with_stress_test_confirmation", (
        f"Case A rule must be the manuscript rule (not the RS rule). "
        f"Got rule={rule_a!r}. If this is the RS rule "
        f"('rs_high_promote_mechanistic_to_strong_atr_pkmyt'), the precedence "
        f"invariant has regressed — manuscript escalation must run BEFORE "
        f"RS modulation."
    )

    # --- Case B: no manuscript claim, CRISPR POSITIVE. Base ladder stays at
    # Mechanistic (n_positive_standard=1 < 2 for base_strong rule, no pharma_pos).
    # RS modulation fires from Mechanistic→Strong because rs_high + has
    # independent CRISPR evidence. Confirms Test 10 is exercising the right
    # code paths (not silently passing for the wrong reason). ---
    row_b = _build_row(with_manuscript_claim=False, with_crispr_positive=True, with_aux_stress_tests=False)
    tier_b, rule_b, _ = _assign_recommendation_tier_meta(
        row_b,
        _weighted_score(row_b),
        _n_positive_modalities_with_aux(row_b),
        rs_score=rs_high,
    )
    assert tier_b == "Strong candidate dependency axis", (
        f"Case B tier: expected RS to promote to Strong, got {tier_b!r}"
    )
    assert rule_b == "rs_high_promote_mechanistic_to_strong_atr_pkmyt", (
        f"Case B rule must be the RS rule (proves Case A is meaningful). "
        f"Got rule={rule_b!r}"
    )
