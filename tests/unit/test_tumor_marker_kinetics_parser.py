"""Marker resolution and record-normalization safety for the v4 kinetics engine.

Two classes of error would be scientifically fatal here and are tested directly:

1. **Silent analyte merging.** CA 27-29 and CA 15-3 are different assays with
   different calibrators; NSCLC CYFRA 21-1, SCLC NSE and SCLC ProGRP are three
   different analytes in two different diseases. Resolving them onto one marker
   would pool incomparable series.
2. **Inferred units or inferred baselines.** A missing unit is a rejection, never
   an assumption, and a week-scale time is converted by an explicit factor of 7.
"""
from __future__ import annotations

import pytest

from api.services.tumor_marker_kinetics.registry import (
    DISJOINT_MARKER_ASSERTIONS,
    MARKER_BY_ID,
    MARKERS,
    normalize_label,
    normalize_unit,
    resolve_marker,
)
from api.services.tumor_marker_kinetics.universal_kinetics_parser import (
    CohortParserSpec,
    group_by_patient,
    normalize_marker_frame,
)


def _cea_spec(**overrides):
    kwargs = dict(
        marker_id="CEA",
        patient_column="pid",
        value_column="val",
        unit_column="unit",
        time_column="t",
        time_kind="day",
        canonical_unit="UG/L",
        unit_factors_to_canonical={"UG/L": 1.0, "NG/ML": 1.0},
        positive_floor=0.0,
        analyte_column="analyte",
    )
    kwargs.update(overrides)
    return CohortParserSpec(**kwargs)


def _row(pid="p1", t=0.0, val=100.0, unit="ug/L", analyte="CEA"):
    return {"pid": pid, "t": t, "val": val, "unit": unit, "analyte": analyte}


# ── Marker registry ───────────────────────────────────────────────────────────
def test_all_seven_markers_are_registered_separately():
    ids = [m.marker_id for m in MARKERS]
    assert ids == ["CEA", "PSA", "CA15_3", "CA27_29", "CYFRA21_1", "NSE", "PROGRP"]
    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize("left,right", DISJOINT_MARKER_ASSERTIONS)
def test_marker_alias_sets_are_disjoint(left, right):
    """CA 27-29 is not CA 15-3; NSE and ProGRP are not CYFRA 21-1."""
    overlap = MARKER_BY_ID[left].normalized_aliases & MARKER_BY_ID[right].normalized_aliases
    assert not overlap, f"{left} and {right} share aliases: {sorted(overlap)}"
    assert MARKER_BY_ID[left].marker_id != MARKER_BY_ID[right].marker_id


@pytest.mark.parametrize(
    "label,expected",
    [
        ("CEA", "CEA"),
        ("carcinoembryonic antigen", "CEA"),
        ("PSA", "PSA"),
        ("tPSA", "PSA"),
        ("CA 15-3", "CA15_3"),
        ("ca15.3", "CA15_3"),
        ("CA27.29", "CA27_29"),
        ("CA 27-29", "CA27_29"),
        ("CYFRA21-1", "CYFRA21_1"),
        ("cyfra 21.1", "CYFRA21_1"),
        ("NSE", "NSE"),
        ("neuron specific enolase", "NSE"),
        ("ProGRP", "PROGRP"),
        ("pro-grp", "PROGRP"),
    ],
)
def test_resolve_marker_exact_alias_matching(label, expected):
    marker = resolve_marker(label)
    assert marker is not None, f"{label!r} failed to resolve"
    assert marker.marker_id == expected


@pytest.mark.parametrize(
    "label",
    [
        "CA125",  # must NOT substring-match CA15_3
        "CA 125",
        "CA19-9",
        "CEA PANEL",  # composite label, not an exact alias
        "CYFRA/NSE PANEL",
        "LDH",
        "",
        None,
        "   ",
    ],
)
def test_resolve_marker_rejects_non_aliases_and_substrings(label):
    assert resolve_marker(label) is None


def test_ca27_29_never_resolves_to_ca15_3():
    assert resolve_marker("CA27-29").marker_id == "CA27_29"
    assert resolve_marker("CA15-3").marker_id == "CA15_3"
    assert resolve_marker("CA27-29").marker_id != resolve_marker("CA15-3").marker_id


def test_sclc_markers_never_resolve_to_nsclc_cyfra():
    assert resolve_marker("NSE").marker_id == "NSE"
    assert resolve_marker("ProGRP").marker_id == "PROGRP"
    assert resolve_marker("CYFRA21-1").marker_id == "CYFRA21_1"
    assert MARKER_BY_ID["NSE"].indication == "lung_sclc"
    assert MARKER_BY_ID["PROGRP"].indication == "lung_sclc"
    assert MARKER_BY_ID["CYFRA21_1"].indication == "lung_nsclc"


def test_unit_normalization_folds_micro_sign_but_not_case_of_analyte():
    assert normalize_unit("\u00b5g/L") == "UG/L"
    assert normalize_unit("\u03bcg/L") == "UG/L"
    assert normalize_unit(" ng/mL ") == "NG/ML"
    assert normalize_unit("nan") == ""
    assert normalize_unit(None) == ""
    assert normalize_label("CA 15-3") == "CA153"
    assert normalize_label(None) == ""


# ── Spec validation ───────────────────────────────────────────────────────────
def test_spec_rejects_unknown_marker():
    with pytest.raises(ValueError, match="unknown marker_id"):
        _cea_spec(marker_id="CA125")


def test_spec_rejects_time_kinds_other_than_day_or_week():
    for bad in ("month", "cycle", "visit", "DAY"):
        with pytest.raises(ValueError, match="time_kind"):
            _cea_spec(time_kind=bad)


def test_spec_rejects_foreign_analyte_aliases():
    """A CA 15-3 spec may not claim a CA 27-29 alias."""
    with pytest.raises(ValueError, match="owned by another"):
        CohortParserSpec(
            marker_id="CA15_3",
            patient_column="pid",
            value_column="val",
            unit_column="unit",
            time_column="t",
            time_kind="day",
            canonical_unit="U/ML",
            unit_factors_to_canonical={"U/ML": 1.0},
            positive_floor=0.0,
            analyte_column="analyte",
            analyte_aliases=("CA153", "CA27-29"),
        )


def test_spec_rejects_nonpositive_or_nonfinite_conversion_factors():
    for bad in ({"UG/L": 0.0}, {"UG/L": -1.0}, {"UG/L": float("nan")}, {}):
        with pytest.raises(ValueError, match="unit conversion factors"):
            _cea_spec(unit_factors_to_canonical=bad)


def test_spec_rejects_negative_floor():
    with pytest.raises(ValueError, match="positive_floor"):
        _cea_spec(positive_floor=-1.0)


# ── Normalization ─────────────────────────────────────────────────────────────
def test_missing_required_column_raises():
    with pytest.raises(KeyError, match="missing required columns"):
        normalize_marker_frame([{"pid": "p1", "val": 1.0}], _cea_spec())


def test_day_times_pass_through_and_week_times_scale_by_seven():
    rows = [_row(t=0), _row(t=2), _row(t=4)]
    days = normalize_marker_frame(rows, _cea_spec(time_kind="day"))
    weeks = normalize_marker_frame(rows, _cea_spec(time_kind="week"))
    assert [o.elapsed_day for o in days.observations] == [0.0, 2.0, 4.0]
    assert [o.elapsed_day for o in weeks.observations] == [0.0, 14.0, 28.0]
    assert days.time_kind == "day"
    assert weeks.time_kind == "week"


def test_duplicate_patient_time_rows_collapse_by_median():
    rows = [
        _row(t=0, val=10.0),
        _row(t=0, val=20.0),
        _row(t=0, val=90.0),
        _row(t=14, val=5.0),
    ]
    series = normalize_marker_frame(rows, _cea_spec())
    assert len(series.observations) == 2
    assert series.n_rows_normalized_before_duplicate_collapse == 4
    assert series.n_duplicate_rows_collapsed == 2
    by_time = {o.elapsed_day: o.marker_value for o in series.observations}
    assert by_time[0.0] == 20.0  # median of 10, 20, 90 — not the mean (40.0)
    assert by_time[14.0] == 5.0


def test_even_count_duplicates_use_the_two_point_median():
    rows = [_row(t=0, val=10.0), _row(t=0, val=20.0)]
    series = normalize_marker_frame(rows, _cea_spec())
    assert series.observations[0].marker_value == 15.0


def test_missing_unit_is_rejected_and_never_assumed():
    rows = [_row(t=0, unit=None), _row(t=7, unit=""), _row(t=14, unit="nan")]
    series = normalize_marker_frame(rows, _cea_spec())
    assert series.observations == ()
    assert series.rejections.missing_unit == 3
    assert series.rejections.unsupported_unit == 0


def test_unsupported_unit_is_rejected_separately_from_missing_unit():
    series = normalize_marker_frame([_row(unit="mg/dL")], _cea_spec())
    assert series.observations == ()
    assert series.rejections.unsupported_unit == 1
    assert series.rejections.missing_unit == 0


def test_analyte_mismatch_is_rejected():
    rows = [_row(analyte="CA125"), _row(analyte="LDH"), _row(analyte=None)]
    series = normalize_marker_frame(rows, _cea_spec())
    assert series.observations == ()
    assert series.rejections.analyte_mismatch == 3


def test_analyte_filtering_can_be_disabled_when_no_analyte_column_exists():
    rows = [{"pid": "p1", "t": 0.0, "val": 5.0, "unit": "ug/L"}]
    series = normalize_marker_frame(rows, _cea_spec(analyte_column=None))
    assert len(series.observations) == 1
    assert series.rejections.analyte_mismatch == 0


def test_values_at_or_below_the_floor_are_rejected():
    spec = _cea_spec(positive_floor=0.5)
    rows = [_row(t=0, val=0.5), _row(t=7, val=0.4), _row(t=14, val=0.51)]
    series = normalize_marker_frame(rows, spec)
    assert [o.marker_value for o in series.observations] == [0.51]
    assert series.rejections.at_or_below_floor == 2


def test_nonnumeric_value_and_time_are_rejected():
    rows = [_row(t=0, val="not-a-number"), _row(t="later", val=5.0)]
    series = normalize_marker_frame(rows, _cea_spec())
    assert series.observations == ()
    assert series.rejections.invalid_value == 1
    assert series.rejections.invalid_time == 1


def test_missing_patient_key_is_rejected():
    rows = [_row(pid=None), _row(pid=""), _row(pid="nan")]
    series = normalize_marker_frame(rows, _cea_spec())
    assert series.observations == ()
    assert series.rejections.missing_patient == 3


def test_rejection_counters_are_non_exclusive_like_the_evidence_side():
    """One row failing several checks raises several counters, as upstream."""
    bad = {"pid": None, "t": float("nan"), "val": float("nan"), "unit": "", "analyte": "LDH"}
    series = normalize_marker_frame([bad], _cea_spec())
    r = series.rejections
    assert r.missing_patient == 1
    assert r.analyte_mismatch == 1
    assert r.missing_unit == 1
    assert r.invalid_value == 1
    assert r.invalid_time == 1
    assert series.n_rows_input == 1


def test_explicit_unit_conversion_is_applied():
    spec = _cea_spec(
        canonical_unit="UG/L", unit_factors_to_canonical={"UG/L": 1.0, "NG/DL": 0.01}
    )
    rows = [_row(t=0, val=1000.0, unit="ng/dL")]
    series = normalize_marker_frame(rows, spec)
    assert series.observations[0].marker_value == 10.0
    assert series.observations[0].canonical_unit == "UG/L"


def test_qc_receipt_carries_no_patient_identifier():
    rows = [_row(pid="SUBJ-0001", t=0), _row(pid="SUBJ-0002", t=7)]
    series = normalize_marker_frame(rows, _cea_spec())
    receipt = series.qc_receipt()
    blob = str(receipt)
    assert "SUBJ-0001" not in blob and "SUBJ-0002" not in blob
    assert receipt["n_patients_normalized"] == 2
    assert receipt["patient_identifiers_persisted_in_receipt"] is False
    assert set(receipt["rejections"]) == {
        "missing_patient",
        "analyte_mismatch",
        "missing_unit",
        "unsupported_unit",
        "invalid_value",
        "at_or_below_floor",
        "invalid_time",
    }


def test_group_by_patient_sorts_within_patient_and_keeps_series_separate():
    rows = [
        _row(pid="a", t=28, val=30.0),
        _row(pid="a", t=0, val=100.0),
        _row(pid="b", t=14, val=50.0),
    ]
    grouped = group_by_patient(normalize_marker_frame(rows, _cea_spec()))
    assert set(grouped) == {"a", "b"}
    assert [o.elapsed_day for o in grouped["a"]] == [0.0, 28.0]
    assert [o.elapsed_day for o in grouped["b"]] == [14.0]


def test_empty_input_returns_an_empty_series_not_an_error():
    series = normalize_marker_frame([], _cea_spec())
    assert series.observations == ()
    assert series.n_rows_input == 0
    assert series.n_patients_normalized == 0
