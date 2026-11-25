"""Runtime unblocked checks — empirical matrix SHA locks, SL-ML LOAO, MBD4 catalytic gate."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture(scope="module")
def engine():
    from api.ml.crispro_unified_ml import get_crispro_unified_ml

    return get_crispro_unified_ml()


def test_empirical_matrix_sha256_locks():
    from api.services.pathway.empirical_gene_drug_matrix import (
        _EXPECTED_EMPIRICAL_MATRIX_CANONICAL_SHA256,
        _EXPECTED_EMPIRICAL_MATRIX_RAW_SHA256,
        EmpiricalGeneDrugMatrixStore,
    )

    store = EmpiricalGeneDrugMatrixStore()
    assert store.raw_sha256 == _EXPECTED_EMPIRICAL_MATRIX_RAW_SHA256
    assert store.canonical_payload_sha256 == _EXPECTED_EMPIRICAL_MATRIX_CANONICAL_SHA256


def test_sl_ml_default_loao_heldout(engine):
    out = engine.predict_sl_s2("MBD4", "gemcitabine")
    assert out.get("eval_mode") == "loao_heldout"


def test_mbd4_missense_outside_catalytic_not_disrupted():
    from api.services.pathway.empirical_gene_drug_matrix import EmpiricalGeneDrugMatrixStore

    store = EmpiricalGeneDrugMatrixStore()
    _, has_f143 = store.classify_patient_alterations(
        [{"gene": "MBD4", "hgvs_p": "p.F143C", "consequence": "missense_variant"}],
        [],
        use_sequence_signal=False,
    )
    _, has_fs = store.classify_patient_alterations(
        [{"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "consequence": "frameshift_variant"}],
        [],
        use_sequence_signal=False,
    )
    assert not has_f143
    assert has_fs


def test_unified_ml_artifacts_loaded(engine):
    assert engine.verified_shas.get("sl_s2_portable")
    assert engine.sl_s2_portable and engine.sl_feature_store
    contract = engine.sl_s2_supervision_contract()
    assert contract["runtime_joblib_inference"] == "blocked"
    assert float(contract["ensemble_loao_global_auroc"]) > 0.9