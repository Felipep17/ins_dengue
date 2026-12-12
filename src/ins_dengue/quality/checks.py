"""Chequeos de calidad más allá del contrato (coherencias entre columnas y entre tablas)."""

from __future__ import annotations

import duckdb


def tmin_tmax(con: duckdb.DuckDBPyConnection, rel: str, tol: float = 0.5) -> int:
    """Semanas-píxel con Tmín > Tmáx + tol (artefacto conocido de AgERA5 en La Guajira: se reporta, no bloquea)."""
    return con.execute(f"SELECT count(*) FROM {rel} WHERE temp_min_c > temp_max_c + {tol}").fetchall()[0][0]


def weekly_matches_cases(con: duckdb.DuckDBPyConnection, weekly: str, cases: str, municipios: str) -> tuple[int, int]:
    """(casos en la tabla semanal, casos con municipio de residencia del MGN): deben coincidir."""
    a = con.execute(f"SELECT sum(casos_total) FROM {weekly}").fetchall()[0][0] or 0
    b = con.execute(f"""SELECT count(*) FROM {cases} WHERE cod_eve IN (210, 220)
                        AND cod_mpio_residencia IN (SELECT cod_mpio FROM {municipios})""").fetchall()[0][0]
    return int(a), int(b)
