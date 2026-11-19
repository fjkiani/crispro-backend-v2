"""
Unit tests for mechanism_fit_ranker.py
Tests: 7D vs 7D, 8D vs 8D, mixed-dim handling, dict→list conversion, zero-mag guard.

Run:
    cd oncology-coPilot/oncology-backend-minimal
    python -m pytest api/tests/test_mechanism_fit_ranker_8d.py -v

Research Use Only.
"""
import pytest
from api.services.mechanism_fit_ranker import (
    MechanismFitRanker,
    dict_to_ordered_vector,
    infer_vector_version,
    check_dimension_compatibility,
    rank_trials_by_mechanism,
    PATHWAYS_7D,
    PATHWAYS_8D,
    VECTOR_VERSION_7D,
    VECTOR_VERSION_8D,
)


# ── Fixtures ───────────────────────────────────────────────────────────────────

PATIENT_7D_DICT = {"ddr": 0.9, "mapk": 0.1, "pi3k": 0.1, "vegf": 0.7, "her2": 0.1, "io": 0.5, "efflux": 0.2}
PATIENT_7D_LIST = [0.9, 0.1, 0.1, 0.7, 0.1, 0.5, 0.2]

PATIENT_8D_DICT = {**PATIENT_7D_DICT, "rss": 0.8}
PATIENT_8D_LIST = [0.9, 0.1, 0.1, 0.7, 0.1, 0.5, 0.2, 0.8]

TRIAL_7D_VECTOR = {"ddr": 0.9, "mapk": 0.0, "pi3k": 0.0, "vegf": 0.0, "her2": 0.0, "io": 0.3, "efflux": 0.0}
TRIAL_8D_VECTOR = {**TRIAL_7D_VECTOR, "rss": 0.8}


def _make_trial(nct_id: str, moa_vector: dict, eligibility_score: float = 0.75) -> dict:
    return {"nct_id": nct_id, "title": f"Trial {nct_id}", "eligibility_score": eligibility_score, "moa_vector": moa_vector}


# ── dict_to_ordered_vector ─────────────────────────────────────────────────────

class TestDictToOrderedVector:
    def test_7d_dict_returns_correct_order(self):
        result = dict_to_ordered_vector(PATIENT_7D_DICT, version=VECTOR_VERSION_7D)
        assert result == PATIENT_7D_LIST, f"Expected {PATIENT_7D_LIST}, got {result}"

    def test_8d_dict_returns_correct_order(self):
        result = dict_to_ordered_vector(PATIENT_8D_DICT, version=VECTOR_VERSION_8D)
        assert result == PATIENT_8D_LIST, f"Expected {PATIENT_8D_LIST}, got {result}"

    def test_list_passthrough(self):
        result = dict_to_ordered_vector(PATIENT_7D_LIST, version=VECTOR_VERSION_7D)
        assert result is PATIENT_7D_LIST  # same object

    def test_missing_key_defaults_to_zero(self):
        sparse = {"ddr": 0.9}  # all other axes missing
        result = dict_to_ordered_vector(sparse, version=VECTOR_VERSION_7D)
        assert result[0] == 0.9
        assert result[1] == 0.0
        assert len(result) == 7

    def test_unknown_version_raises(self):
        with pytest.raises(ValueError, match="Unknown vector version"):
            dict_to_ordered_vector(PATIENT_7D_DICT, version="9D.v1")

    def test_wrong_type_raises(self):
        with pytest.raises(TypeError):
            dict_to_ordered_vector("not_a_vector", version=VECTOR_VERSION_7D)


# ── infer_vector_version ───────────────────────────────────────────────────────

class TestInferVectorVersion:
    def test_7d_dict_inferred(self):
        assert infer_vector_version(PATIENT_7D_DICT) == VECTOR_VERSION_7D

    def test_8d_dict_inferred_via_rss_key(self):
        assert infer_vector_version(PATIENT_8D_DICT) == VECTOR_VERSION_8D

    def test_7d_list_inferred(self):
        assert infer_vector_version(PATIENT_7D_LIST) == VECTOR_VERSION_7D

    def test_8d_list_inferred(self):
        assert infer_vector_version(PATIENT_8D_LIST) == VECTOR_VERSION_8D

    def test_bad_list_length_raises(self):
        with pytest.raises(ValueError, match="Cannot infer"):
            infer_vector_version([1.0, 2.0, 3.0])


# ── check_dimension_compatibility ─────────────────────────────────────────────

class TestCheckDimensionCompatibility:
    def test_7d_vs_7d_passes(self):
        check_dimension_compatibility(VECTOR_VERSION_7D, VECTOR_VERSION_7D)  # no raise

    def test_8d_vs_8d_passes(self):
        check_dimension_compatibility(VECTOR_VERSION_8D, VECTOR_VERSION_8D)  # no raise

    def test_7d_vs_8d_raises(self):
        with pytest.raises(ValueError, match="Dimension mismatch"):
            check_dimension_compatibility(VECTOR_VERSION_7D, VECTOR_VERSION_8D)

    def test_8d_vs_7d_raises(self):
        with pytest.raises(ValueError, match="Dimension mismatch"):
            check_dimension_compatibility(VECTOR_VERSION_8D, VECTOR_VERSION_7D)


# ── MechanismFitRanker — 7D vs 7D ─────────────────────────────────────────────

class TestRanker7D:
    def setup_method(self):
        self.ranker = MechanismFitRanker()

    def test_7d_dict_patient_vs_7d_dict_trial(self):
        trials = [_make_trial("NCT001", TRIAL_7D_VECTOR)]
        results = self.ranker.rank_trials(trials, PATIENT_7D_DICT)
        assert len(results) == 1
        r = results[0]
        assert r.nct_id == "NCT001"
        assert 0.0 < r.mechanism_fit_score <= 1.0
        assert r.vector_version == VECTOR_VERSION_7D

    def test_7d_list_patient_vs_7d_dict_trial(self):
        trials = [_make_trial("NCT001", TRIAL_7D_VECTOR)]
        results = self.ranker.rank_trials(trials, PATIENT_7D_LIST)
        assert len(results) == 1
        assert results[0].mechanism_fit_score > 0.0

    def test_score_is_not_pure_cosine(self):
        """Magnitude-weighted: (p·t)/||t|| ≠ cosine when ||patient||≠1."""
        import math
        patient = [0.1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        trial_vec = {"ddr": 0.9, "mapk": 0.0, "pi3k": 0.0, "vegf": 0.0, "her2": 0.0, "io": 0.0, "efflux": 0.0}
        trials = [_make_trial("NCT002", trial_vec)]
        results = self.ranker.rank_trials(trials, patient, min_mechanism_fit=0.0)
        score = results[0].mechanism_fit_score if results else 0.0
        # magnitude-weighted: (0.1*0.9 + 0) / 0.9 = 0.1; pure cosine would give 1.0
        assert abs(score - 0.1) < 0.01, f"Expected ~0.10 (magnitude-weighted), got {score}"

    def test_zero_trial_vector_returns_zero(self):
        zero_vec = {p: 0.0 for p in PATHWAYS_7D}
        trials = [_make_trial("NCT003", zero_vec)]
        results = self.ranker.rank_trials(trials, PATIENT_7D_DICT, min_mechanism_fit=0.0)
        # zero magnitude → returns 0.0, doesn't crash
        assert len(results) == 0 or results[0].mechanism_fit_score == 0.0

    def test_below_eligibility_threshold_excluded(self):
        trials = [_make_trial("NCT004", TRIAL_7D_VECTOR, eligibility_score=0.3)]
        results = self.ranker.rank_trials(trials, PATIENT_7D_DICT)
        assert len(results) == 0

    def test_ranking_order_correct(self):
        """High-DDR trial should rank above low-DDR trial for a DDR-dominant patient.

        Magnitude-weighted formula: fit = (p·t) / ||t||
        For single-axis trial vectors, fit = patient_axis_value regardless of trial strength.
        To create a clear separation, use a patient where IO dominates  and two trials:
          - NCT_HIGH: io=0.9 (matches patient's IO strength)
          - NCT_LOW:  ddr=0.9 (patient has DDR=0.9 but trial is single-axis DDR; score = 0.9 too)
        Better test: use a patient that strongly favours IO and compare a pure-IO trial vs a pure-DDR trial.
        For a patient with io=0.9, ddr=0.0:
          - io-only trial: fit = (0.9*0.9)/0.9 = 0.9
          - ddr-only trial: fit = (0.0*0.9)/0.9 = 0.0
        """
        io_patient = {"ddr": 0.0, "mapk": 0.0, "pi3k": 0.0, "vegf": 0.0, "her2": 0.0, "io": 0.9, "efflux": 0.0}
        high_io  = {"ddr": 0.0, "mapk": 0.0, "pi3k": 0.0, "vegf": 0.0, "her2": 0.0, "io": 0.9, "efflux": 0.0}
        low_io   = {"ddr": 0.9, "mapk": 0.0, "pi3k": 0.0, "vegf": 0.0, "her2": 0.0, "io": 0.0, "efflux": 0.0}
        trials = [
            _make_trial("NCT_LOW", low_io),
            _make_trial("NCT_HIGH", high_io),
        ]
        results = self.ranker.rank_trials(trials, io_patient, min_mechanism_fit=0.0)
        assert len(results) == 2
        assert results[0].nct_id == "NCT_HIGH"
        assert results[0].rank == 1
        assert results[1].nct_id == "NCT_LOW"
        # NCT_LOW mechanism_fit should be 0.0 (patient has io=0.9 but ddr=0.0, trial is ddr-only)
        assert results[1].mechanism_fit_score == 0.0


# ── MechanismFitRanker — 8D vs 8D ─────────────────────────────────────────────

class TestRanker8D:
    def setup_method(self):
        self.ranker = MechanismFitRanker()

    def test_8d_dict_patient_vs_8d_dict_trial(self):
        trials = [_make_trial("NCT_8D", TRIAL_8D_VECTOR)]
        results = self.ranker.rank_trials(trials, PATIENT_8D_DICT)
        assert len(results) == 1
        r = results[0]
        assert r.vector_version == VECTOR_VERSION_8D
        assert "rss" in r.mechanism_alignment

    def test_8d_rss_axis_contributes_to_score(self):
        """RSS axis is included in 8D scoring. Validate it scores correctly.

        Magnitude-weighted: fit = (p·t) / ||t||
        Adding an RSS term to a trial vector increases ||t|| (denominator).
        Whether score goes up or down depends on patient's RSS vs other axes.

        What we CAN guarantee for an RS-High patient (rss=0.8) against a trial with rss=0.8:
          - The dot product includes p_rss * t_rss = 0.8 * 0.8 = 0.64
          - The 'rss' key appears in mechanism_alignment
          - Score is valid float in [0, 1]
        """
        trial_with_rss = {**TRIAL_7D_VECTOR, "rss": 0.8}  # 8D

        results = self.ranker.rank_trials(
            [_make_trial("WITH_RSS", trial_with_rss)], PATIENT_8D_DICT, min_mechanism_fit=0.0
        )

        assert len(results) == 1
        r = results[0]
        assert r.vector_version == VECTOR_VERSION_8D
        # RSS axis must appear in alignment breakdown
        assert "rss" in r.mechanism_alignment, "rss key missing from mechanism_alignment"
        rss_contribution = r.mechanism_alignment["rss"]
        assert rss_contribution == pytest.approx(0.8 * 0.8, abs=1e-4), (
            f"RSS alignment contribution should be p_rss*t_rss=0.64, got {rss_contribution}"
        )
        # Score in valid range
        assert 0.0 <= r.mechanism_fit_score <= 1.0


# ── Mixed-dimension: graceful handling ────────────────────────────────────────

class TestMixedDimension:
    def setup_method(self):
        self.ranker = MechanismFitRanker()

    def test_7d_patient_8d_trial_projected_down(self):
        """7D patient vs 8D trial: trial is projected to 7D (rss dropped), does not crash."""
        trials = [_make_trial("NCT_8D", TRIAL_8D_VECTOR)]
        results = self.ranker.rank_trials(trials, PATIENT_7D_DICT, min_mechanism_fit=0.0)
        # Should succeed (graceful downproject) and return a result
        assert isinstance(results, list)

    def test_8d_patient_7d_trial_padded(self):
        """8D patient vs 7D trial: trial padded with rss=0.0, does not crash."""
        trials = [_make_trial("NCT_7D", TRIAL_7D_VECTOR)]
        results = self.ranker.rank_trials(trials, PATIENT_8D_DICT, min_mechanism_fit=0.0)
        assert isinstance(results, list)


# ── Convenience wrapper ────────────────────────────────────────────────────────

class TestConvenienceWrapper:
    def test_rank_trials_by_mechanism_returns_dicts(self):
        trials = [_make_trial("NCT001", TRIAL_7D_VECTOR)]
        results = rank_trials_by_mechanism(trials, PATIENT_7D_DICT)
        assert isinstance(results, list)
        if results:
            assert isinstance(results[0], dict)
            assert "nct_id" in results[0]
            assert "mechanism_fit_score" in results[0]
            assert "mechanism_alignment" in results[0]
            assert "vector_version" in results[0]
            assert results[0].get("moa_vector_status") == "real"


class TestMissingMoaHonesty:
    """Manager 27dd7e11: missing MoA must not silently score as alignment."""

    def setup_method(self):
        self.ranker = MechanismFitRanker()

    def test_known_missing_nct_excluded_even_with_low_fit_threshold(self):
        trials = [
            {
                "nct_id": "NCT_KNOWN_MISSING_MOA",
                "title": "Missing MoA",
                "eligibility_score": 0.95,
            }
        ]
        results = self.ranker.rank_trials(
            trials, PATIENT_7D_DICT, min_mechanism_fit=0.0, min_eligibility=0.0
        )
        assert results == []

    def test_enrichment_style_placeholder_not_scored_as_fit(self):
        zero_placeholder = {p: 0.0 for p in PATHWAYS_7D}
        trials = [
            {
                "nct_id": "NCT_SYNTHETIC_NONE",
                "title": "Synthetic zero from enrichment",
                "eligibility_score": 0.95,
                "moa_vector": zero_placeholder,
                "moa_source": "none",
                "moa_confidence": 0.0,
                "moa_vector_status": "missing",
            }
        ]
        results = self.ranker.rank_trials(
            trials, PATIENT_7D_DICT, min_mechanism_fit=0.0, min_eligibility=0.0
        )
        assert results == []

    def test_real_trial_still_ranks_with_moa_vector_status(self):
        trials = [_make_trial("NCT_REAL", TRIAL_7D_VECTOR)]
        results = self.ranker.rank_trials(trials, PATIENT_7D_DICT, min_mechanism_fit=0.0)
        assert len(results) == 1
        assert results[0].moa_vector_status == "real"
        assert results[0].mechanism_fit_score > 0.0
