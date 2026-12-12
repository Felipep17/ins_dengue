"""Validación del lago real (``uv run pytest -m data`` después de correr el pipeline)."""

from pathlib import Path

import duckdb
import pytest

from ins_dengue.config import load_settings
from ins_dengue.pipeline import validate

pytestmark = pytest.mark.data


def test_contratos_del_lago():
    s = load_settings()
    if not (s.paths.silver / "casos_semanales.parquet").is_file():
        pytest.skip("falta el lago: corre `ins-dengue download` y `ins-dengue build`")
    assert validate(s) == []


def test_abt_real_rezagos_y_nulos():
    root = load_settings().paths.gold / "abt"
    if not (root / "abt_h4").is_dir():
        pytest.skip("falta el ABT: corre `ins-dengue abt`")
    base, h4 = f"'{Path(root, 'abt_base').as_posix()}/*.parquet'", f"'{Path(root, 'abt_h4').as_posix()}/*.parquet'"
    con = duckdb.connect()
    malos = con.execute(
        f"""SELECT count(*) FROM {h4} a JOIN {base} b ON b.cod_mpio = a.cod_mpio AND b.id_tiempo = a.id_tiempo - 7
            WHERE a.precip_mm_o3 IS DISTINCT FROM b.precip_mm OR a.casos_total_o3 IS DISTINCT FROM b.casos_total"""
    ).fetchall()[0][0]
    assert malos == 0
    cols = [c[0] for c in con.execute(f"DESCRIBE SELECT * FROM {base}").fetchall()]
    nulos = con.execute(f"SELECT {', '.join(f'count(*) - count({c})' for c in cols)} FROM {base}").fetchall()[0]
    con_nulos = {c for c, n in zip(cols, nulos, strict=True) if n}
    assert con_nulos <= {"nbi_total", "nbi_servicios", "precip_mm_anom_z", "temp_media_c_anom_z", "hr_min_pct_anom_z"}
    media = con.execute(f"SELECT avg(precip_mm) FROM {base}").fetchall()[0][0]
    assert 15 < media < 120  # lluvia acumulada semanal (mm/semana), no promedio diario
