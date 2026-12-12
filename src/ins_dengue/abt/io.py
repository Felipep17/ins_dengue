"""Carga óptima del ABT: DuckDB lee solo los años (particiones) y columnas pedidos (pushdown).

from ins_dengue.abt.io import load_abt
df = load_abt(2, years=range(2015, 2026), columns=["cod_mpio", "id_tiempo", "casos_total", "precip_acum_4s_o0"])
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import duckdb
import pandas as pd

from ins_dengue.config import load_settings


def abt_path(table: str | int, data_root: Path | None = None) -> Path:
    name = table if isinstance(table, str) else f"abt_h{table}"
    return (data_root or load_settings().paths.data_root) / "gold" / "abt" / name


def load_abt(
    table: str | int = "abt_base",
    years: Iterable[int] | None = None,
    columns: list[str] | None = None,
    municipios: Iterable[str] | None = None,
    data_root: Path | None = None,
) -> pd.DataFrame:
    """``table``: "abt_base" o el horizonte 1..4. Solo lee los archivos de los años pedidos."""
    root = abt_path(table, data_root)
    files = sorted(root.glob("epi_year=*.parquet"))
    if years is not None:
        wanted = {int(y) for y in years}
        files = [f for f in files if int(f.stem.split("=")[1].split("_")[0]) in wanted]
    if not files:
        raise FileNotFoundError(f"no hay particiones de {root.name} para esos años: corre `ins-dengue abt`")
    cols = ", ".join(f'"{c}"' for c in columns) if columns else "*"
    where = ""
    if municipios is not None:
        lst = ", ".join(f"'{m}'" for m in municipios)
        where = f"WHERE cod_mpio IN ({lst})"
    flist = "[" + ", ".join("'" + str(f).replace("\\", "/") + "'" for f in files) + "]"
    return duckdb.sql(f"SELECT {cols} FROM read_parquet({flist}, hive_partitioning=false) {where}").df()
