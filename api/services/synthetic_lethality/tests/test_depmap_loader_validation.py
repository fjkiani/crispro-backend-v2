"""DepMap cache validation: fail loud on empty/corrupt parquet."""
from __future__ import annotations

import pandas as pd
import pytest

from api.services.synthetic_lethality.v3.data.depmap_loader import (
    DepMapDataUnavailableError,
    _read_parquet_validated,
    _validate_depmap_table,
    _validate_mutations_columns,
)


def test_read_parquet_too_small_raises(tmp_path):
    p = tmp_path / "mutations.parquet"
    p.write_bytes(b"x" * 20)
    with pytest.raises(DepMapDataUnavailableError) as ei:
        _read_parquet_validated(p, "mutations")
    assert ei.value.code == "data_not_hydrated"
    assert "too small" in str(ei.value).lower()


def test_validate_table_empty_raises():
    with pytest.raises(DepMapDataUnavailableError) as ei:
        _validate_depmap_table("mutations", pd.DataFrame())
    assert "empty" in str(ei.value).lower()


def test_validate_mutations_columns_missing_raises():
    df = pd.DataFrame({"foo": [1]})
    with pytest.raises(DepMapDataUnavailableError) as ei:
        _validate_mutations_columns(df)
    assert "column" in str(ei.value).lower()
