"""Casos individuales → conteos municipio × semana sobre la rejilla completa (0 donde no hubo casos)."""

from __future__ import annotations

import duckdb


def weekly_counts_sql(
    cases_glob: str, municipios: str, calendario: str, geography: str = "residencia", week: str = "notificacion"
) -> str:
    mpio = f"cod_mpio_{geography}"
    y, w = ("epi_year", "epi_week") if week == "notificacion" else ("epi_year_sintomas", "epi_week_sintomas")
    return f"""
    WITH c AS (
        SELECT {mpio} AS cod_mpio, CAST({y} AS SMALLINT) AS epi_year, CAST({w} AS TINYINT) AS epi_week,
               count(*) FILTER (WHERE cod_eve = 210) AS d, count(*) FILTER (WHERE cod_eve = 220) AS g,
               count(*) FILTER (WHERE cod_eve = 580) AS m
        FROM read_parquet('{cases_glob}', hive_partitioning=false)
        WHERE {mpio} IS NOT NULL AND {y} IS NOT NULL
        GROUP BY ALL
    ), grid AS (
        SELECT m.cod_mpio, k.epi_year, k.epi_week FROM read_parquet('{municipios}') m
        CROSS JOIN read_parquet('{calendario}') k
    )
    SELECT g.cod_mpio, CAST(g.epi_year AS SMALLINT) epi_year, CAST(g.epi_week AS TINYINT) epi_week,
           CAST(coalesce(c.d, 0) AS INTEGER) casos_dengue, CAST(coalesce(c.g, 0) AS INTEGER) casos_dengue_grave,
           CAST(coalesce(c.d, 0) + coalesce(c.g, 0) AS INTEGER) casos_total, CAST(coalesce(c.m, 0) AS INTEGER) muertes_dengue
    FROM grid g LEFT JOIN c USING (cod_mpio, epi_year, epi_week)
    ORDER BY g.cod_mpio, g.epi_year, g.epi_week"""


def unmatched_sql(cases_glob: str, municipios: str, geography: str = "residencia") -> str:
    """Casos con municipio válido en forma pero que no está en el MGN (para el reporte de calidad)."""
    mpio = f"cod_mpio_{geography}"
    return f"""SELECT {mpio} cod_mpio, count(*) n FROM read_parquet('{cases_glob}', hive_partitioning=false)
               WHERE {mpio} IS NOT NULL AND {mpio} NOT IN (SELECT cod_mpio FROM read_parquet('{municipios}'))
               GROUP BY 1 ORDER BY 2 DESC"""


def build_weekly(
    con: duckdb.DuckDBPyConnection,
    cases_glob: str,
    municipios: str,
    calendario: str,
    dest: str,
    geography: str = "residencia",
    week: str = "notificacion",
) -> None:
    q = weekly_counts_sql(cases_glob, municipios, calendario, geography, week)
    con.execute(f"COPY ({q}) TO '{dest}' (FORMAT parquet, COMPRESSION zstd)")
