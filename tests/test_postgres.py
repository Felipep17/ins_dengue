"""Integración con PostGIS (``docker compose up -d db`` y luego ``uv run pytest -m postgres``)."""

import pandas as pd
import pytest

from ins_dengue.schema import CASOS_SEM

pytestmark = pytest.mark.postgres


def test_carga_y_comentarios(tmp_path):
    psycopg = pytest.importorskip("psycopg")
    from ins_dengue.storage import postgres

    try:
        conn = psycopg.connect(postgres.dsn(), connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL no está arriba")
    p = tmp_path / "c.parquet"
    pd.DataFrame(
        {
            "cod_mpio": ["05001"],
            "epi_year": [2020],
            "epi_week": [1],
            "casos_dengue": [1],
            "casos_dengue_grave": [0],
            "casos_total": [1],
            "muertes_dengue": [0],
        }
    ).to_parquet(p)
    with conn:
        assert postgres.load_table(conn, CASOS_SEM, p, schema="prueba") == 1
        with conn.cursor() as cur:
            cur.execute("SELECT col_description('prueba.casos_semanales'::regclass, 1)")
            assert "DIVIPOLA" in cur.fetchone()[0]
            cur.execute("DROP SCHEMA prueba CASCADE")
