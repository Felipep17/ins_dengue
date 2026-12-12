import duckdb
import pandas as pd
import pytest

from ins_dengue.quality.contracts import ContractError, validate, violations
from ins_dengue.schema import CASOS_SEM, all_tables


def test_detects_violations(tmp_path):
    df = pd.DataFrame(
        {
            "cod_mpio": ["05001", "05001", "5001"],
            "epi_year": [2020, 2020, 2020],
            "epi_week": [1, 1, 54],
            "casos_dengue": [1, 2, -1],
            "casos_dengue_grave": [0, 0, 0],
            "casos_total": [1, 2, 0],
            "muertes_dengue": [0, 0, 0],
        }
    )
    p = tmp_path / "x.parquet"
    df.to_parquet(p)
    errs = violations(duckdb.connect(), f"read_parquet('{p}')", CASOS_SEM)
    text = "\n".join(errs)
    assert "llave primaria duplicada" in text and "epi_week: > 53" in text and "casos_dengue: < 0" in text
    assert "cod_mpio: no cumple" in text
    with pytest.raises(ContractError):
        validate(duckdb.connect(), f"read_parquet('{p}')", CASOS_SEM)


def test_every_table_has_origin_and_keys():
    for t in all_tables({"imerg": {"variables": {"precipitation": {"column": "precip_mm", "agg": "sum"}}}}).values():
        for c in t.columns:
            assert c.origin, f"{t.name}.{c.name} sin origen"
        for k in t.primary_key:
            assert not t.column(k).nullable
