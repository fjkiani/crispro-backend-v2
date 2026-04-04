"""collect_depmap_cache_status + hydration meta (Render / depmap-status endpoint)."""
from __future__ import annotations

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from api.services.synthetic_lethality.v3.core import config as sl_config


@pytest.fixture(autouse=True)
def _clear_sl_settings_cache_after_test():
    """Avoid leaking temp DEPMAP_CACHE_DIR via lru_cache into later test modules."""
    yield
    sl_config.get_settings.cache_clear()


_TINY_MIN_SHAPES = {
    "crispr_gene_effect": (1, 1),
    "mutations": (1, 2),
    "sample_info": (1, 2),
    "cna": (1, 1),
    "expression": (1, 1),
    "prism_viability": (1, 1),
    "prism_meta": (1, 1),
}


def _refresh_settings(monkeypatch, cache_dir):
    monkeypatch.setenv("DEPMAP_CACHE_DIR", str(cache_dir))
    sl_config.get_settings.cache_clear()


def _write_core_parquets(cache_dir):
    pq.write_table(
        pa.Table.from_pandas(pd.DataFrame({"g": [1.0], "h": [2.0]})),
        cache_dir / "crispr_gene_effect.parquet",
    )
    pq.write_table(
        pa.Table.from_pandas(pd.DataFrame({"ModelID": ["ACH-1"], "HugoSymbol": ["TP53"]})),
        cache_dir / "mutations.parquet",
    )
    pq.write_table(
        pa.Table.from_pandas(pd.DataFrame({"a": [1], "b": [2]})),
        cache_dir / "sample_info.parquet",
    )


@pytest.fixture
def tiny_min_shapes(monkeypatch):
    import api.services.synthetic_lethality.v3.data.depmap_loader as dl

    monkeypatch.setattr(dl, "_MIN_SHAPES", dict(_TINY_MIN_SHAPES))


def test_collect_status_valid_core_trio(tmp_path, monkeypatch, tiny_min_shapes):
    _refresh_settings(monkeypatch, tmp_path)
    _write_core_parquets(tmp_path)

    from api.services.synthetic_lethality.v3.data.depmap_loader import (
        collect_depmap_cache_status,
    )

    st = collect_depmap_cache_status()
    assert st["overall_status"] == "VALID"
    assert st["depmap_cache_dir"] == str(tmp_path)
    by_name = {f["name"]: f for f in st["files"]}
    assert by_name["crispr_gene_effect"]["shape_meets_minimum"] is True
    assert by_name["mutations"]["mutations_columns_ok"] is True
    assert by_name["mutations"]["size_bytes"] > 64
    assert by_name["sample_info"]["rows"] == 1


def test_collect_status_invalid_missing_core(tmp_path, monkeypatch, tiny_min_shapes):
    _refresh_settings(monkeypatch, tmp_path)
    pq.write_table(
        pa.Table.from_pandas(pd.DataFrame({"g": [1.0]})),
        tmp_path / "crispr_gene_effect.parquet",
    )

    from api.services.synthetic_lethality.v3.data.depmap_loader import (
        collect_depmap_cache_status,
    )

    st = collect_depmap_cache_status()
    assert st["overall_status"] == "INVALID"


def test_hydration_meta_roundtrip(tmp_path, monkeypatch, tiny_min_shapes):
    _refresh_settings(monkeypatch, tmp_path)
    _write_core_parquets(tmp_path)

    from api.services.synthetic_lethality.v3.data.depmap_loader import (
        collect_depmap_cache_status,
        read_depmap_hydration_meta,
        write_depmap_hydration_meta,
    )

    st = collect_depmap_cache_status()
    write_depmap_hydration_meta(
        trigger="test",
        files_summary=st.get("files"),
        extra={"overall_status": st.get("overall_status")},
    )
    meta = read_depmap_hydration_meta()
    assert meta is not None
    assert meta["trigger"] == "test"
    assert "completed_at" in meta
    assert meta.get("overall_status") == "VALID"

    st2 = collect_depmap_cache_status()
    assert st2["last_hydration"] is not None
    assert st2["last_hydration"]["trigger"] == "test"


def test_depmap_status_route_agents(tmp_path, monkeypatch, tiny_min_shapes):
    _refresh_settings(monkeypatch, tmp_path)
    _write_core_parquets(tmp_path)

    from fastapi.testclient import TestClient

    from api.main import app

    with TestClient(app) as client:
        r = client.get("/api/agents/synthetic_lethality/depmap-status")
    assert r.status_code == 200
    body = r.json()
    assert body["overall_status"] == "VALID"
    assert "files" in body and len(body["files"]) >= 3
