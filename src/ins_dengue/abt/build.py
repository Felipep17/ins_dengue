"""Construcción del ABT: 1 base alineada + 4 tablas por horizonte de pronóstico (h = 1..4).

* ``abt_base``: municipio × semana t, todo alineado a t (objetivos, clima, ENSO, historia de casos).
* ``abt_h{h}``: una fila por (municipio, semana objetivo T). Objetivos en T; predictores observados en
  el origen O = T − h y en las 3 semanas previas (sufijos ``_o0`` = O, ``_o1`` = O−1, … ``_o3`` = O−3).
  Es pronóstico directo: con lo que se sabe en la semana actual se predice t+1, t+2, t+3 y t+4.

Ventanas móviles y anomalías usan solo el pasado (terminan en t); la climatología de referencia es
fija (2007-2019). Todo se escribe en Parquet particionado por año (``epi_year=YYYY.parquet``) para
cargar solo los años y columnas que se necesiten (``abt.io.load_abt``).
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd

from ins_dengue.abt import eb
from ins_dengue.abt.climate_municipal import municipal_climate
from ins_dengue.abt.features import CLIMATE, FEATURES, ORIGIN_LAGS, PREDICTORS, STATIC, TARGETS
from ins_dengue.abt.impute import impute

log = logging.getLogger(__name__)
BASELINE = (2007, 2019)  # climatología de referencia (fija, sin el periodo reciente)
HORIZONS = (1, 2, 3, 4)


def _p(path: Path | str) -> str:
    return str(path).replace("\\", "/")


def _briere(t: pd.Series, t0: float = 17.8, tm: float = 34.6) -> pd.Series:
    x = t.to_numpy(float)
    r = np.where((x > t0) & (x < tm), x * (x - t0) * np.sqrt(np.clip(tm - x, 0, None)), 0.0)
    grid = np.linspace(t0, tm, 2000)
    peak = np.max(grid * (grid - t0) * np.sqrt(tm - grid))
    return pd.Series(r / peak, index=t.index)


def _roll(g, w: int, how: str) -> pd.Series:
    r = g.rolling(w, min_periods=1)
    return (r.sum() if how == "sum" else r.mean()).reset_index(level=0, drop=True)


def _run_length(flag: pd.Series, groups: pd.Series) -> pd.Series:
    """Longitud de la racha actual de 1 consecutivos dentro de cada grupo."""
    brk = (flag == 0) | (groups != groups.shift())
    block = brk.cumsum()
    return flag.groupby(block).cumsum().where(flag == 1, 0)


def build_base(silver: Path, climate_sources: dict, con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    rd = lambda name: pd.read_parquet(silver / name)
    cal = rd("calendario_epi.parquet").rename(columns={"week_index": "id_tiempo"})
    mun = gpd.read_parquet(silver / "municipios.parquet")
    attrs = pd.DataFrame(mun.drop(columns="geometry"))[["cod_mpio", "cod_dpto", "lon", "lat", "area_km2"]]

    # rejilla completa municipio × semana
    grid = attrs[["cod_mpio"]].merge(cal[["epi_year", "epi_week", "week_start", "id_tiempo"]], how="cross")

    # clima municipal (join espacial vía cruce municipio↔píxel) + imputación
    clim = municipal_climate(con, silver, climate_sources)
    clim = clim[[c for c in clim.columns if not c.endswith("_cobertura")]]
    df = grid.merge(clim, on=["cod_mpio", "epi_year", "epi_week"], how="left")
    planar = mun.to_crs("EPSG:9377").representative_point()
    cent = pd.DataFrame({"cod_mpio": mun["cod_mpio"], "x": planar.x, "y": planar.y})
    df = impute(df, list(CLIMATE), cent)
    log.info("clima imputado: %s", {v: int((df[f"{v}_imp"] > 0).sum()) for v in CLIMATE})

    # casos, población, ENSO, NBI
    df = df.merge(
        rd("casos_semanales.parquet")[
            ["cod_mpio", "epi_year", "epi_week", "casos_total", "casos_dengue_grave", "muertes_dengue"]
        ],
        on=["cod_mpio", "epi_year", "epi_week"],
        how="left",
    )
    pop = rd("poblacion_municipal_semanal.parquet")
    df = df.merge(
        pop[["cod_mpio", "epi_year", "epi_week", "pob_total", "prop_urbana", "existe"]],
        on=["cod_mpio", "epi_year", "epi_week"],
        how="left",
    )
    df = df.merge(
        rd("enso_semanal.parquet")[
            ["epi_year", "epi_week", "nino34_ssta", "nino12_ssta", "oni", "mei_v2", "enso_estado"]
        ],
        on=["epi_year", "epi_week"],
        how="left",
    )
    nbi = rd("nbi_municipal.parquet").rename(columns={"nbi_total_servicios": "nbi_servicios"})
    df = df.merge(nbi[["cod_mpio", "nbi_total", "nbi_servicios"]], on="cod_mpio", how="left")
    df = df.merge(attrs, on="cod_mpio", how="left")
    for c in ("casos_total", "casos_dengue_grave", "muertes_dengue"):
        df[c] = df[c].fillna(0).astype("int32")
    df = df.sort_values(["cod_mpio", "id_tiempo"]).reset_index(drop=True)
    g = lambda c: df.groupby("cod_mpio", sort=False)[c]

    # derivadas de clima
    df["rango_termico_c"] = df["temp_max_c"] - df["temp_min_c"]
    df["balance_hidrico_mm"] = df["precip_mm"] - df["et0_mm"]
    df["aptitud_termica"] = _briere(df["temp_media_c"])
    td = df["punto_rocio_c"]
    df["presion_vapor_hpa"] = 6.112 * np.exp(17.67 * td / (td + 243.5))
    df["grados_dia"] = (df["temp_media_c"] - 17.8).clip(lower=0) * 7
    df["idoneidad_clima"] = df["aptitud_termica"] * df["hr_min_pct"] / 100
    df["precip_acum_2s"] = _roll(g("precip_mm"), 2, "sum")
    for w in (4, 8, 12):
        df[f"precip_acum_{w}s"] = _roll(g("precip_mm"), w, "sum")
        df[f"balance_acum_{w}s"] = _roll(g("balance_hidrico_mm"), w, "sum")
        df[f"temp_media_{w}s"] = _roll(g("temp_media_c"), w, "mean")
        df[f"hr_min_{w}s"] = _roll(g("hr_min_pct"), w, "mean")
    for w in (4, 8):
        df[f"grados_dia_acum_{w}s"] = _roll(g("grados_dia"), w, "sum")
    df["vpd_4s"] = _roll(g("vpd_hpa"), 4, "mean")

    # anomalías y extremos frente a una climatología fija por municipio y semana del año
    wk = df["epi_week"].clip(upper=52)
    base = df[df["epi_year"].between(*BASELINE)].assign(wk=wk)
    clim_ref = (
        base.groupby(["cod_mpio", "wk"])
        .agg(
            **{f"{v}_mu": (v, "mean") for v in ("precip_mm", "temp_media_c", "hr_min_pct")},
            **{f"{v}_sd": (v, "std") for v in ("precip_mm", "temp_media_c", "hr_min_pct")},
            p90=("precip_mm", lambda s: s.quantile(0.9)),
            p20=("precip_mm", lambda s: s.quantile(0.2)),
        )
        .reset_index()
    )
    df = df.assign(wk=wk).merge(clim_ref, on=["cod_mpio", "wk"], how="left")
    df = df.sort_values(["cod_mpio", "id_tiempo"]).reset_index(drop=True)
    for v in ("precip_mm", "temp_media_c", "hr_min_pct"):
        df[f"{v}_anom_z"] = (df[v] - df[f"{v}_mu"]) / df[f"{v}_sd"].replace(0, np.nan)
    df["lluvia_extrema"] = (df["precip_mm"] > df["p90"]).astype("int8")
    dry = (df["precip_mm"] < df["p20"]).astype("int16")
    df["semanas_secas_consec"] = _run_length(dry, df["cod_mpio"]).astype("int16")
    df = df.drop(columns=[c for c in df.columns if c.endswith(("_mu", "_sd")) or c in {"wk", "p90", "p20"}])

    # ENSO y estacionalidad
    g = lambda c: df.groupby("cod_mpio", sort=False)[c]
    df["nino34_ssta_12s"] = _roll(g("nino34_ssta"), 12, "mean")
    ang = 2 * np.pi * df["epi_week"] / 52.18
    df["sen_semana"], df["cos_semana"] = np.sin(ang), np.cos(ang)

    # solo municipio-semanas que existían (población publicada); los casos de ahí se reportan
    exists = df["existe"].astype("boolean").fillna(False).astype(bool)
    dropped = df.loc[~exists]
    log.info(
        "fuera del ABT por municipio inexistente: %d filas, %d casos", len(dropped), int(dropped["casos_total"].sum())
    )
    df = df[exists].drop(columns="existe").reset_index(drop=True)

    # objetivos y exposición
    df["log_pob"] = np.log(df["pob_total"])
    df["densidad_hab_km2"] = df["pob_total"] / df["area_km2"]
    df["tasa_cruda_100k"] = df["casos_total"] / df["pob_total"] * 1e5
    df["tasa_eb_global_100k"] = eb.eb_global(df, by="id_tiempo")
    df["log1p_casos"] = np.log1p(df["casos_total"])
    gg = lambda c: df.groupby("cod_mpio", sort=False)[c]
    df["casos_acum_4s"] = _roll(gg("casos_total"), 4, "sum")
    df["casos_acum_8s"] = _roll(gg("casos_total"), 8, "sum")
    df["casos_acum_52s"] = _roll(gg("casos_total"), 52, "sum")
    df["tasa_eb_global_4s"] = _roll(gg("tasa_eb_global_100k"), 4, "mean")

    cols = list(FEATURES)
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise KeyError(f"variables del registro sin calcular: {missing}")
    out = df[cols].copy()
    for f in FEATURES.values():
        if f.dtype == "FLOAT":
            out[f.name] = out[f.name].astype("float32")
        elif f.dtype in {"TINYINT", "SMALLINT", "INTEGER"}:
            out[f.name] = out[f.name].astype({"TINYINT": "int8", "SMALLINT": "int16", "INTEGER": "int32"}[f.dtype])
    return out


def write_partitioned(con: duckdb.DuckDBPyConnection, query: str, dest: Path) -> Path:
    """COPY particionado por epi_year a <dest>/epi_year=YYYY.parquet (atómico por carpeta)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    con.execute(
        f"COPY ({query}) TO '{_p(tmp)}' (FORMAT parquet, COMPRESSION zstd, PARTITION_BY (epi_year), "
        "WRITE_PARTITION_COLUMNS true, ROW_GROUP_SIZE 100000, OVERWRITE_OR_IGNORE)"
    )
    flat = dest.with_name(dest.name + ".flat")
    if flat.exists():
        shutil.rmtree(flat)
    flat.mkdir()
    for part in sorted(tmp.glob("epi_year=*")):
        files = sorted(part.glob("*.parquet"))
        target = flat / f"{part.name}.parquet"
        if len(files) == 1:
            os.replace(files[0], target)
        else:
            con.execute(
                f"COPY (SELECT * FROM read_parquet('{_p(part)}/*.parquet', hive_partitioning=false)) "
                f"TO '{_p(target)}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 100000)"
            )
    shutil.rmtree(tmp)
    if dest.exists():
        shutil.rmtree(dest)
    os.replace(flat, dest)
    return dest


def horizon_sql(base_glob: str, h: int) -> str:
    """ABT del horizonte h: objetivos en T, predictores en O = T − h y sus 3 semanas previas.

    Un solo escaneo de la base con ventanas ``RANGE k PRECEDING`` sobre ``id_tiempo``: el rezago es
    exacto en semanas (no en filas), así que un hueco en la serie da NULL y no desalinea. Se conservan
    solo las filas cuyo origen y sus 3 semanas previas existen (las 4 semanas O−3..O presentes).
    """
    keys = ["cod_mpio", "epi_year", "epi_week", "week_start", "id_tiempo", "cod_dpto"]
    win = "OVER (PARTITION BY cod_mpio ORDER BY id_tiempo RANGE BETWEEN {a} PRECEDING AND {b} PRECEDING)"
    sel = keys + [f"CAST({h} AS INTEGER) AS horizonte", f"id_tiempo - {h} AS id_tiempo_origen"]
    sel += list(TARGETS) + list(STATIC)
    for lag in ORIGIN_LAGS:
        k = h + lag
        sel += [f"max({c}) {win.format(a=k, b=k)} AS {c}_o{lag}" for c in PREDICTORS]
    n_lags = len(ORIGIN_LAGS)
    sel.append(f"count(*) {win.format(a=h + max(ORIGIN_LAGS), b=h)} AS _n_origen")
    inner = f"SELECT {', '.join(sel)} FROM read_parquet('{_p(base_glob)}', hive_partitioning=false)"
    return f"SELECT * EXCLUDE (_n_origen) FROM ({inner}) WHERE _n_origen = {n_lags}"


def build_all(
    silver: Path,
    gold: Path,
    climate_sources: dict,
    con: duckdb.DuckDBPyConnection,
    horizons: tuple[int, ...] = HORIZONS,
) -> dict[str, Path]:
    base = build_base(silver, climate_sources, con)
    con.register("base_df", base)
    out = {"abt_base": write_partitioned(con, "SELECT * FROM base_df", gold / "abt" / "abt_base")}
    con.unregister("base_df")
    del base
    glob = str(out["abt_base"] / "*.parquet")
    for h in horizons:
        out[f"abt_h{h}"] = write_partitioned(con, horizon_sql(glob, h), gold / "abt" / f"abt_h{h}")
        log.info("abt_h%d escrita", h)
    return out
