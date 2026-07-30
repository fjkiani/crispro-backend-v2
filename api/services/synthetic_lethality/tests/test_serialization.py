"""Tests for v3_contract.serialization (evidence_matrix placement normalization)."""

from __future__ import annotations

from ..v3_contract.serialization import extract_evidence_matrix_dict


def test_extract_prefers_root_evidence_matrix():
    inner = {"rows": [{"axis": "x"}], "query_gene": "MBD4"}
    d = {"evidence_matrix": inner, "provenance": {"evidence_matrix": {"rows": []}}}
    assert extract_evidence_matrix_dict(d) == inner


def test_extract_falls_back_to_provenance():
    inner = {"rows": [{"axis": "parp_inhibitors"}]}
    d = {"provenance": {"evidence_matrix": inner}}
    assert extract_evidence_matrix_dict(d) == inner


def test_extract_empty_when_missing():
    assert extract_evidence_matrix_dict({}) == {}
    assert extract_evidence_matrix_dict({"provenance": {}}) == {}
