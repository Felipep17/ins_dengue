"""Pruebas del ABT: clima municipal (lluvia acumulada), imputación, Bayes empírico, rezagos sin fuga
de información y coherencia registro ↔ contratos ↔ diccionario."""

from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd
import pytest

from ins_dengue.abt import eb
from ins_dengue.abt.build import horizon_sql, write_partitioned
from ins_dengue.abt.climate_municipal import municipal_climate
from ins_dengue.abt.features import FEATURES, ORIGIN_LAGS, PREDICTORS, STATIC, TARGETS
from ins_dengue.abt.impute import _pchip_column, impute
from ins_dengue.abt.io import load_abt
from ins_dengue.abt.schema import abt_tables


# ------------------------------------------------------------------ clima municipal
@pytest.fixture
def climate_silver(tmp_path):
    """Dos píxeles; el municipio 05001 cae 75 % en A y 25 % en B."""
    d = tmp_path / "clima_x"
    (d / "semanal").mkdir(parents=True)
    pd.DataFrame(
        {"cod_mpio": ["05001", "05001"], "lon": [-75.0, -74.9], "lat": [6.0, 6.0], "peso": [0.75, 0.25]}
    ).to_parquet(d / "cruce_municipio.parquet")
    pd.DataFrame(
        {
            "lon": [-75.0, -74.9, -75.0, -74.9, -75.0, -74.9],
            "lat": [6.0] * 6,
            "epi_year": [2020] * 6,
            "epi_week": [1, 1, 2, 2, 3, 3],
            # semana 1 completa; semana 2: A con 5 días, B sin dato; semana 3: A 2 días (insuficiente), B completa
            "lluvia": [70.0, 14.0, 50.0, None, 10.0, 7.0],
            "lluvia_ndays": [7, 7, 5, 0, 2, 7],
            "temp": [25.0, 21.0, 26.0, None, 27.0, 23.0],
            "temp_ndays": [7, 7, 5, 0, 2, 7],
        }
    ).to_parquet(d / "semanal" / "epi_year=2020.parquet")
    sources = {
        "x": {"variables": {"lluvia": {"column": "lluvia", "agg": "sum"}, "temp": {"column": "temp", "agg": "mean"}}}
    }
    return tmp_path, sources


def test_lluvia_municipal_es_acumulado_ponderado(climate_silver):
    silver, sources = climate_silver
    out = municipal_climate(duckdb.connect(), silver, sources).set_index("epi_week").sort_index()
    # semana 1: suma semanal ponderada por área (no se promedia en el tiempo): 0.75·70 + 0.25·14
    assert out.loc[1, "lluvia"] == pytest.approx(56.0)
    assert out.loc[1, "temp"] == pytest.approx(24.0)
    # semana 2: solo A con dato, 5 días → reescala a 7 días y renormaliza el peso
    assert out.loc[2, "lluvia"] == pytest.approx(70.0)
    assert out.loc[2, "lluvia_cobertura"] == pytest.approx(0.75)
    # semana 3: A tiene 2 días (< 4) → no cuenta para la suma; la media sí lo usa
    assert out.loc[3, "lluvia"] == pytest.approx(7.0)
    assert out.loc[3, "temp"] == pytest.approx(0.75 * 27 + 0.25 * 23)


# ------------------------------------------------------------------ imputación
def test_pchip_rellena_huecos_cortos_y_respeta_largos():
    y = np.array([1.0, 2.0, np.nan, np.nan, 5.0, 6.0] + [np.nan] * 10 + [7.0])
    out, flag = _pchip_column(y, max_gap=8)
    assert out[2:4] == pytest.approx([3.0, 4.0])  # serie lineal → PCHIP la reproduce
    assert (flag[2:4] == 1).all() and flag[0] == 0
    assert np.isnan(out[6:16]).all()  # hueco de 10 > 8 queda para el vecino


def test_pchip_no_inventa_lluvia_negativa():
    y = np.array([0.0, 0.0, 50.0, np.nan, 0.0, 0.0])
    out, _ = _pchip_column(y, max_gap=8)
    assert out[3] >= 0


def test_imputa_desde_vecino_si_no_hay_serie():
    grid = pd.DataFrame(
        {
            "cod_mpio": ["A"] * 3 + ["B"] * 3 + ["C"] * 3,
            "id_tiempo": [0, 1, 2] * 3,
            "v": [1.0, 2.0, 3.0, 10.0, 20.0, 30.0, np.nan, np.nan, np.nan],
        }
    )
    cent = pd.DataFrame({"cod_mpio": ["A", "B", "C"], "x": [0.0, 100.0, 1.0], "y": [0.0, 0.0, 0.0]})
    out = impute(grid, ["v"], cent).set_index(["cod_mpio", "id_tiempo"])
    assert out.loc["C", "v"].tolist() == [1.0, 2.0, 3.0]  # A es el más cercano
    assert (out.loc["C", "v_imp"] == 2).all() and (out.loc["A", "v_imp"] == 0).all()


# ------------------------------------------------------------------ Bayes empírico
def test_eb_encoge_municipios_pequenos_y_respeta_grandes():
    df = pd.DataFrame(
        {"id_tiempo": [0] * 4, "casos_total": [1, 0, 500, 300], "pob_total": [100.0, 200.0, 1_000_000.0, 800_000.0]}
    )
    tasa = eb.eb_global(df)
    cruda = df["casos_total"] / df["pob_total"] * 1e5
    nacional = df["casos_total"].sum() / df["pob_total"].sum() * 1e5
    assert abs(tasa[0] - nacional) < abs(cruda[0] - nacional) / 10  # 1 caso en 100 hab. → casi la media
    assert tasa[2] == pytest.approx(cruda[2], rel=0.02)  # municipio grande casi intacto
    assert (tasa >= 0).all()


def test_eb_sin_casos_es_cero():
    df = pd.DataFrame({"id_tiempo": [0, 0], "casos_total": [0, 0], "pob_total": [10.0, 20.0]})
    assert eb.eb_global(df).tolist() == [0.0, 0.0]


# ------------------------------------------------------------------ rezagos por horizonte
@pytest.fixture
def base_lake(tmp_path):
    """Base sintética: 2 municipios × 20 semanas; el municipio 2 no tiene la semana 10 (hueco)."""
    rows = []
    for m in ("05001", "05002"):
        for t in range(20):
            if m == "05002" and t == 10:
                continue
            row = {
                "cod_mpio": m,
                "epi_year": 2020 + t // 10,
                "epi_week": t % 10 + 1,
                "week_start": pd.Timestamp("2020-01-05") + pd.Timedelta(weeks=t),
                "id_tiempo": t,
                "cod_dpto": "05",
            }
            for c in FEATURES:
                if c not in row:
                    row[c] = "neutral" if FEATURES[c].dtype == "VARCHAR" else float(1000 * int(m[-1]) + t)
            rows.append(row)
    con = duckdb.connect()
    con.register("b", pd.DataFrame(rows))
    dest = write_partitioned(con, "SELECT * FROM b", tmp_path / "gold" / "abt" / "abt_base")
    return con, dest


@pytest.mark.parametrize("h", [1, 4])
def test_rezagos_exactos_y_sin_fuga(base_lake, h):
    con, dest = base_lake
    df = con.execute(horizon_sql(str(dest / "*.parquet"), h)).df()
    # valor = 1000·m + t ⇒ cada predictor _o{lag} debe valer exactamente lo de T − h − lag
    for lag in ORIGIN_LAGS:
        expected = 1000 * df["cod_mpio"].str[-1].astype(int) + df["id_tiempo"] - h - lag
        for p in ("precip_mm", "casos_total", "tasa_eb_global_100k"):
            assert (df[f"{p}_o{lag}"] == expected).all(), (p, lag)
    # objetivo en T, origen consistente
    assert (df["casos_total"] == 1000 * df["cod_mpio"].str[-1].astype(int) + df["id_tiempo"]).all()
    assert (df["id_tiempo_origen"] == df["id_tiempo"] - h).all() and (df["horizonte"] == h).all()
    # sin fuga: ningún predictor viene de después del origen
    for lag in ORIGIN_LAGS:
        src_t = df[f"precip_mm_o{lag}"] - 1000 * df["cod_mpio"].str[-1].astype(int)
        assert (src_t <= df["id_tiempo_origen"]).all()
    # filas: solo T con las 4 semanas O−3..O presentes; el hueco del municipio 2 elimina 4 objetivos
    m1 = df[df["cod_mpio"] == "05001"]["id_tiempo"]
    assert m1.min() == h + 3 and m1.max() == 19
    m2 = set(df[df["cod_mpio"] == "05002"]["id_tiempo"])
    assert not m2 & {10 + h + k for k in range(4)}


def test_load_abt_poda_anios_y_columnas(base_lake):
    _, dest = base_lake
    root = dest.parent.parent.parent
    df = load_abt("abt_base", years=[2021], columns=["cod_mpio", "casos_total"], data_root=root)
    assert list(df.columns) == ["cod_mpio", "casos_total"]
    assert len(df) == 19
    assert (
        len(load_abt("abt_base", municipios=["05002"], data_root=root)) == 19
    )  # 10 + 9 semanas de 2021 (municipio 2 sin la semana 10)


# ------------------------------------------------------------------ registro ↔ contratos ↔ diccionario
def test_registro_coherente():
    assert set(TARGETS) <= set(FEATURES) and set(STATIC) <= set(FEATURES)
    assert {"casos_total", "tasa_eb_global_100k"} <= set(PREDICTORS)
    assert not {c for c in PREDICTORS if FEATURES[c].group == "calidad"}
    assert FEATURES["precip_mm"].unit == "mm/semana" and "ACUMULADA" in FEATURES["precip_mm"].description
    t = abt_tables()
    assert len(t) == 5
    assert len(t["abt_h1"].columns) == 6 + 2 + len(TARGETS) + len(STATIC) + len(ORIGIN_LAGS) * len(PREDICTORS)


def test_diccionario_abt_al_dia(project_root):
    from ins_dengue.abt.docs import render

    target = project_root / "docs" / "DICCIONARIO_ABT.md"
    assert target.read_text(encoding="utf-8") == render(), "corre `uv run ins-dengue docs`"
