"""Clima nativo (píxel) → municipio × semana: el "join espacial" con el MGN.

Usa ``clima_<fuente>/cruce_municipio`` (fracción del área municipal en cada píxel, calculada en
EPSG:9377). Para cada variable, el valor municipal es la media de los píxeles ponderada por área,
renormalizando los pesos entre los píxeles con dato esa semana; ``<var>_cobertura`` dice qué fracción
del área tuvo dato. Las sumas semanales (lluvia, ET₀) de semanas incompletas se reescalan a 7 días si
hay ≥ 4 días con dato; con menos quedan nulas y se imputan después.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

MIN_DAYS_FOR_SUM = 4


def municipal_climate(con: duckdb.DuckDBPyConnection, silver: Path, sources: dict[str, dict]) -> pd.DataFrame:
    frames = []
    for src, cfg in sources.items():
        weekly = silver / f"clima_{src}" / "semanal"
        cross = silver / f"clima_{src}" / "cruce_municipio.parquet"
        if not weekly.is_dir() or not cross.is_file():
            continue
        exprs = []
        for rule in cfg["variables"].values():
            col, agg = rule["column"], rule.get("agg", "mean")
            if agg == "sum":
                v = f"CASE WHEN s.{col}_ndays >= {MIN_DAYS_FOR_SUM} THEN s.{col} * 7.0 / s.{col}_ndays END"
            else:
                v = f"CASE WHEN s.{col}_ndays >= 1 THEN s.{col} END"
            exprs.append(
                f"CAST(SUM(c.peso * ({v})) / NULLIF(SUM(CASE WHEN ({v}) IS NOT NULL THEN c.peso END), 0) AS REAL) AS {col}"
            )
            exprs.append(f"CAST(SUM(CASE WHEN ({v}) IS NOT NULL THEN c.peso ELSE 0 END) AS REAL) AS {col}_cobertura")
        wglob = str(weekly / "*.parquet").replace("\\", "/")
        cpath = str(cross).replace("\\", "/")
        q = f"""
            SELECT c.cod_mpio, CAST(s.epi_year AS SMALLINT) epi_year, CAST(s.epi_week AS TINYINT) epi_week,
                   {", ".join(exprs)}
            FROM read_parquet('{cpath}') c
            JOIN read_parquet('{wglob}') s USING (lon, lat)
            GROUP BY ALL"""
        frames.append(con.execute(q).df())
    if not frames:
        raise FileNotFoundError("no hay clima nativo en silver: corre `ins-dengue climate`")
    out = frames[0]
    for f in frames[1:]:
        out = out.merge(f, on=["cod_mpio", "epi_year", "epi_week"], how="outer")
    return out
