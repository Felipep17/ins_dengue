"""Tablas de modelación por nivel (departamento, municipio) y horizonte h, con vecindad y zonas LLTO.

Objetivo: ``y`` = tasa EB por 100 000 en la semana T = O + h. Predictores: lo observado hasta el origen O (casos como
tasa EB y sus rezagos, vecinos, nivel superior, clima y ENSO), la semana del año de T (conocida de antemano) y
variables estáticas. Nada posterior a O entra a una fila.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from ins_dengue.abt.eb import eb_global
from ins_dengue.abt.io import load_abt

log = logging.getLogger(__name__)

NIVELES = ("departamento", "municipio")

CLIMA = [
    "precip_acum_8s",
    "precip_acum_12s",
    "temp_media_8s",
    "hr_min_8s",
    "aptitud_termica",
    "grados_dia_acum_8s",
    "balance_acum_8s",
    "precip_mm_anom_z",
    "temp_media_c_anom_z",
]
ENSO = ["nino34_ssta_12s", "oni"]
CANALES_LSTM = ["precip_mm", "temp_media_c", "hr_min_pct", "nino34_ssta"]
ESTATICAS = ["log_pob", "prop_urbana", "log_dens", "nbi_total"]

# Predictores (mismo vector para todos los modelos tabulares; lon/lat solo en la ablación).
DINAMICAS = ["y_o0", "y_o1", "y_4s", "y_52s", "y_vec_o0", "y_vec_4s", "y_sup_o0"]
FEATURES = DINAMICAS + CLIMA + ENSO + ["sen_obj", "cos_obj"] + ESTATICAS
LONLAT = ["lon", "lat"]
# Variables que se transforman con log1p antes de estandarizar (escala de tasas).
LOG_VARS = DINAMICAS

ETIQUETAS = {
    "y_o0": "tasa EB semana O",
    "y_o1": "tasa EB O−1",
    "y_4s": "tasa EB 4 sem.",
    "y_52s": "tasa EB 52 sem.",
    "y_vec_o0": "tasa EB vecinos",
    "y_vec_4s": "tasa EB vecinos 4 sem.",
    "y_sup_o0": "tasa EB dpto./país",
    "precip_acum_8s": "lluvia 8 sem.",
    "precip_acum_12s": "lluvia 12 sem.",
    "temp_media_8s": "temperatura 8 sem.",
    "hr_min_8s": "humedad mín. 8 sem.",
    "aptitud_termica": "aptitud térmica",
    "grados_dia_acum_8s": "grados-día 8 sem.",
    "balance_acum_8s": "balance hídrico 8 sem.",
    "precip_mm_anom_z": "anomalía lluvia",
    "temp_media_c_anom_z": "anomalía temperatura",
    "nino34_ssta_12s": "Niño 3.4 (12 sem.)",
    "oni": "ONI",
    "sen_obj": "semana objetivo (seno)",
    "cos_obj": "semana objetivo (coseno)",
    "log_pob": "log población",
    "prop_urbana": "% urbano",
    "log_dens": "log densidad",
    "nbi_total": "NBI",
    "lon": "longitud",
    "lat": "latitud",
}

_BASE_COLS = (
    ["cod_mpio", "cod_dpto", "id_tiempo", "epi_year", "epi_week", "casos_total", "pob_total", "tasa_eb_global_100k"]
    + ["prop_urbana", "densidad_hab_km2", "nbi_total", "area_km2", "lon", "lat"]
    + CLIMA
    + CANALES_LSTM
    + ["nino34_ssta_12s", "oni"]
)


@dataclass
class Panel:
    nivel: str
    base: pd.DataFrame  # unidad × semana, ordenado (unidad, id_tiempo)
    unidades: pd.DataFrame  # unidad, nombre, dpto, lon, lat, zona, region
    vecinos: dict[str, list[str]]

    @property
    def clave(self) -> str:
        return "unidad"


def _wavg(df: pd.DataFrame, cols: list[str], w: str, by: list[str]) -> pd.DataFrame:
    tmp = df[by + cols].copy()
    ww = df[w].astype(float)
    for c in cols:
        tmp[c] = df[c].astype(float) * ww
    tmp["_w"] = ww
    g = tmp.groupby(by, sort=False).sum(min_count=1)
    for c in cols:
        g[c] = g[c] / g["_w"]
    return g.drop(columns="_w").reset_index()


def _vecindad_municipal(silver: Path) -> tuple[pd.DataFrame, dict[str, list[str]]]:
    import geopandas as gpd

    g = gpd.read_parquet(silver / "municipios.parquet")
    g = g[["cod_mpio", "cod_dpto", "municipio", "departamento", "area_km2", "lon", "lat", "geometry"]]
    g["geometry"] = g.geometry.buffer(0)
    sidx = g.sindex
    vec: dict[str, list[str]] = {}
    geoms = g.geometry.values
    codes = g.cod_mpio.to_numpy()
    for i, geom in enumerate(geoms):
        cand = sidx.query(geom, predicate="intersects")
        vec[codes[i]] = sorted({codes[j] for j in cand if j != i})
    # Islas y municipios sin colindantes: el vecino más cercano por centroide.
    xy = g[["lon", "lat"]].to_numpy()
    for i, c in enumerate(codes):
        if not vec[c]:
            d = np.hypot(*(xy - xy[i]).T)
            d[i] = np.inf
            vec[c] = [codes[int(np.argmin(d))]]
    for c, vs in list(vec.items()):  # simetría
        for v in vs:
            if c not in vec[v]:
                vec[v].append(c)
    return pd.DataFrame(g.drop(columns="geometry")), vec


def _vecindad_departamental(mun: pd.DataFrame, vec_m: dict[str, list[str]]) -> dict[str, list[str]]:
    dp = dict(zip(mun.cod_mpio, mun.cod_dpto, strict=True))
    vec: dict[str, set[str]] = {d: set() for d in mun.cod_dpto.unique()}
    for c, vs in vec_m.items():
        for v in vs:
            if dp[c] != dp[v]:
                vec[dp[c]].add(dp[v])
    return {k: sorted(v) for k, v in vec.items()}


def _zonas(xy: np.ndarray, k: int, semilla: int) -> np.ndarray:
    from sklearn.cluster import KMeans

    return KMeans(n_clusters=k, n_init=20, random_state=semilla).fit_predict(xy)


def _mean_vecinos(base: pd.DataFrame, vec: dict[str, list[str]], col: str) -> pd.Series:
    pares = pd.DataFrame([(u, v) for u, vs in vec.items() for v in vs], columns=["unidad", "vecino"])
    x = base[["unidad", "id_tiempo", col]].rename(columns={"unidad": "vecino", col: "_v"})
    m = pares.merge(x, on="vecino").groupby(["unidad", "id_tiempo"], sort=False)["_v"].mean()
    return base.set_index(["unidad", "id_tiempo"]).index.map(m).astype(float)


def _derivadas(base: pd.DataFrame, vec: dict[str, list[str]]) -> pd.DataFrame:
    base = base.sort_values(["unidad", "id_tiempo"]).reset_index(drop=True)
    g = base.groupby("unidad", sort=False)["y"]
    base["y_4s"] = g.transform(lambda s: s.rolling(4, min_periods=1).mean())
    base["y_52s"] = g.transform(lambda s: s.rolling(52, min_periods=4).mean())
    base["y_vec"] = _mean_vecinos(base, vec, "y")
    base["y_vec_4s"] = base.groupby("unidad", sort=False)["y_vec"].transform(
        lambda s: s.rolling(4, min_periods=1).mean()
    )
    base["log_pob"] = np.log(base["pob"].clip(lower=1))
    base["log_dens"] = np.log(base["densidad"].clip(lower=1e-3))
    return base


def construir_panel(data_root: Path, nivel: str, semilla: int = 2026, zonas: int = 5) -> Panel:
    """Base semanal por unidad con tasa EB, vecinos y nivel superior."""
    silver = data_root / "silver"
    mun, vec_m = _vecindad_municipal(silver)
    b = load_abt("abt_base", columns=_BASE_COLS, data_root=data_root)
    b = b.rename(columns={"casos_total": "casos", "pob_total": "pob", "densidad_hab_km2": "densidad"})

    # Nivel superior: tasa EB departamental (para municipios) y nacional (para departamentos).
    dpt = b.groupby(["cod_dpto", "id_tiempo"], as_index=False)[["casos", "pob"]].sum()
    dpt["y_dpto"] = eb_global(dpt, cases="casos", pop="pob", by="id_tiempo").to_numpy()
    nac = b.groupby("id_tiempo", as_index=False)[["casos", "pob"]].sum()
    nac["y_pais"] = nac["casos"] / nac["pob"] * 1e5

    if nivel == "municipio":
        base = b.rename(columns={"cod_mpio": "unidad", "tasa_eb_global_100k": "y"})
        base = base.merge(dpt[["cod_dpto", "id_tiempo", "y_dpto"]], on=["cod_dpto", "id_tiempo"], how="left")
        base["y_sup"] = base.pop("y_dpto")
        unidades = mun.rename(columns={"cod_mpio": "unidad", "municipio": "nombre"})
        unidades["region"] = unidades["cod_dpto"]
        vec = vec_m
    elif nivel == "departamento":
        clima = _wavg(
            b, CLIMA + CANALES_LSTM + ["prop_urbana", "nbi_total", "lon", "lat"], "pob", ["cod_dpto", "id_tiempo"]
        )
        enso = b.groupby("id_tiempo", as_index=False)[["nino34_ssta_12s", "oni", "epi_year", "epi_week"]].first()
        area = mun.groupby("cod_dpto", as_index=False)["area_km2"].sum()
        base = dpt.merge(clima, on=["cod_dpto", "id_tiempo"]).merge(enso, on="id_tiempo").merge(area, on="cod_dpto")
        base = base.merge(nac[["id_tiempo", "y_pais"]], on="id_tiempo", how="left")
        base = base.rename(columns={"cod_dpto": "unidad", "y_dpto": "y", "y_pais": "y_sup"})
        base["densidad"] = base["pob"] / base["area_km2"]
        unidades = (
            mun.groupby(["cod_dpto", "departamento"], as_index=False)
            .agg(area_km2=("area_km2", "sum"))
            .rename(columns={"cod_dpto": "unidad", "departamento": "nombre"})
        )
        cen = base.groupby("unidad", as_index=False)[["lon", "lat"]].mean()
        unidades = unidades.merge(cen, on="unidad")
        unidades["cod_dpto"] = unidades["unidad"]
        vec = _vecindad_departamental(mun, vec_m)
        for d in unidades.unidad:  # San Andrés: departamento más cercano
            if not vec.get(d):
                xy = unidades[["lon", "lat"]].to_numpy()
                i = int(np.flatnonzero(unidades.unidad.to_numpy() == d)[0])
                dd = np.hypot(*(xy - xy[i]).T)
                dd[i] = np.inf
                j = unidades.unidad.iloc[int(np.argmin(dd))]
                vec[d] = [j]
                vec.setdefault(j, []).append(d)
    else:
        raise ValueError(nivel)

    unidades = unidades[unidades.unidad.isin(base.unidad.unique())].reset_index(drop=True)
    unidades["zona"] = _zonas(unidades[["lon", "lat"]].to_numpy(), zonas, semilla)
    if nivel == "departamento":
        unidades["region"] = unidades["zona"].astype(str)  # interacción región × semana con las 5 macrozonas
    vec = {u: [v for v in vec.get(u, []) if v in set(unidades.unidad)] for u in unidades.unidad}
    base = _derivadas(base, vec)
    keep = ["unidad", "id_tiempo", "epi_year", "epi_week", "casos", "pob", "y", "y_4s", "y_52s", "y_vec", "y_vec_4s"]
    keep += ["y_sup", "prop_urbana", "nbi_total", "log_pob", "log_dens", "lon", "lat"] + CLIMA + CANALES_LSTM + ENSO
    base = base[keep]
    log.info("panel %s: %d unidades × %d semanas", nivel, base.unidad.nunique(), base.id_tiempo.nunique())
    return Panel(nivel, base, unidades, vec)


def semana_epi(id_tiempo: np.ndarray, base: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """(año, semana) MMWR de un id_tiempo; extiende el calendario más allá de los datos (2026: 52 semanas desde id 992)."""
    cal = base.drop_duplicates("id_tiempo").set_index("id_tiempo")[["epi_year", "epi_week"]]
    last = int(cal.index.max())
    t = np.asarray(id_tiempo)
    r = cal.reindex(t)
    fut = t > last
    y = np.array(r["epi_year"], dtype=float)
    w = np.array(r["epi_week"], dtype=float)
    y[fut] = float(cal.loc[last, "epi_year"]) + 1
    w[fut] = t[fut] - last
    return y.astype(int), w.astype(int)


def tabla_horizonte(p: Panel, h: int, futuro: bool = False) -> pd.DataFrame:
    """Filas (unidad, T) con predictores en O = T − h. ``futuro``: solo las filas sin observar con origen en la última
    semana (pronóstico)."""
    b = p.base
    last = int(b.id_tiempo.max())
    din = b[["unidad", "id_tiempo", "y", "y_4s", "y_52s", "y_vec", "y_vec_4s", "y_sup"] + CLIMA + ENSO]
    din = din.rename(columns={"y": "y_o0", "y_vec": "y_vec_o0", "y_sup": "y_sup_o0", "id_tiempo": "id_origen"})
    lag1 = b[["unidad", "id_tiempo", "y"]].rename(columns={"y": "y_o1"})
    lag1["id_origen"] = lag1.pop("id_tiempo") + 1
    est = b[["unidad", "id_tiempo", "prop_urbana", "nbi_total", "log_pob", "log_dens", "lon", "lat"]].rename(
        columns={"id_tiempo": "id_origen"}
    )
    x = din.merge(lag1, on=["unidad", "id_origen"], how="left").merge(est, on=["unidad", "id_origen"], how="left")
    x["id_obj"] = x["id_origen"] + h
    x["h"] = h
    if futuro:
        x = x[x.id_origen == last].copy()
        x["y"] = np.nan
        x["casos"] = np.nan
        x = x.merge(b.loc[b.id_tiempo == last, ["unidad", "pob"]], on="unidad")
    else:
        obj = b[["unidad", "id_tiempo", "y", "casos", "pob"]].rename(columns={"id_tiempo": "id_obj"})
        x = x.merge(obj, on=["unidad", "id_obj"], how="inner")
    x["y_o1"] = x["y_o1"].fillna(x["y_o0"])
    anio, sem = semana_epi(x["id_obj"].to_numpy(), b)
    x["anio"], x["semana"] = anio, sem
    x["sen_obj"] = np.sin(2 * np.pi * sem / 52.18)
    x["cos_obj"] = np.cos(2 * np.pi * sem / 52.18)
    x = x.merge(p.unidades[["unidad", "zona", "region"]], on="unidad", how="left")
    x = x.dropna(subset=["y_o0"]).reset_index(drop=True)
    f64 = [c for c in x.columns if x[c].dtype == "float64" and c not in ("y", "casos", "pob")]
    x[f64] = x[f64].astype("float32")  # la mitad de memoria; la precisión sobra para predictores
    return x


def guardar_panel(p: Panel, carpeta: Path) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    p.base.to_parquet(carpeta / f"base_{p.nivel}.parquet", index=False)
    p.unidades.to_parquet(carpeta / f"unidades_{p.nivel}.parquet", index=False)
    (carpeta / f"vecinos_{p.nivel}.json").write_text(json.dumps(p.vecinos))


def leer_panel(carpeta: Path, nivel: str) -> Panel:
    base = pd.read_parquet(carpeta / f"base_{nivel}.parquet")
    uni = pd.read_parquet(carpeta / f"unidades_{nivel}.parquet")
    vec = json.loads((carpeta / f"vecinos_{nivel}.json").read_text())
    return Panel(nivel, base, uni, vec)
