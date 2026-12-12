"""Clima diario (NetCDF por año) → tablas nativas por fuente: píxeles, semanal y cruce municipio↔píxel.

* Sin remuestrear: cada fuente queda en su rejilla (IMERG 0.1° centrado en x.x5; AgERA5 0.1° en x.x0).
* ``semanal/epi_year=YYYY.parquet``: cada año epidemiológico se arma con los diarios de Y-1, Y y Y+1
  (las semanas del borde cruzan el año calendario), uno a la vez para no cargar todo en memoria.
  Las variables ``sum`` son acumulados semanales (mm/semana); las ``mean``, medias; ``<col>_ndays``
  dice cuántos días tuvieron dato.
* ``cruce_municipio``: fracción del área de cada municipio en cada píxel, calculada en EPSG:9377.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import xarray as xr
from shapely.geometry import box

from ins_dengue.domain.epiweek import epiweek_series, week_start

log = logging.getLogger(__name__)
CRS_AREA = "EPSG:9377"


def _files(raw: Path, src: str) -> dict[int, Path]:
    return {int(f.stem.split("_")[-1]): f for f in sorted((raw / src).glob(f"{src}_*.nc"))}


def pixel_grid(sample: Path) -> pd.DataFrame:
    with xr.open_dataset(sample) as ds:
        lon, lat = np.meshgrid(ds["lon"].to_numpy(), ds["lat"].to_numpy())
    return pd.DataFrame({"lon": lon.ravel().round(4), "lat": lat.ravel().round(4)})


def crosswalk(municipios: gpd.GeoDataFrame, pixels: pd.DataFrame, res: float) -> pd.DataFrame:
    """cod_mpio, lon, lat, peso (área del municipio en el píxel / área del municipio)."""
    h = res / 2
    cells = gpd.GeoDataFrame(
        pixels,
        geometry=[box(x - h, y - h, x + h, y + h) for x, y in zip(pixels.lon, pixels.lat, strict=True)],
        crs="EPSG:4326",
    ).to_crs(CRS_AREA)
    mun = municipios[["cod_mpio", "geometry"]].to_crs(CRS_AREA)
    inter = gpd.overlay(mun, cells, how="intersection", keep_geom_type=True)
    inter["a"] = inter.area
    inter = inter[inter["a"] > 0]
    inter["peso"] = inter["a"] / inter.groupby("cod_mpio")["a"].transform("sum")
    return inter[["cod_mpio", "lon", "lat", "peso"]].sort_values(["cod_mpio", "lon", "lat"]).reset_index(drop=True)


def weekly_year(
    files: dict[int, Path], year: int, variables: dict[str, dict], keep: pd.DataFrame | None
) -> pd.DataFrame:
    t0 = pd.Timestamp(week_start(year, 1))
    t1 = pd.Timestamp(week_start(year + 1, 1)) - pd.Timedelta(days=1)
    parts = []
    for y in (year - 1, year, year + 1):
        if y in files:
            with xr.open_dataset(files[y]) as ds:
                sub = ds.sel(time=slice(t0, t1))
                if sub.sizes.get("time", 0):
                    parts.append(sub[list(variables)].load())
    if not parts:
        return pd.DataFrame()
    ds = xr.concat(parts, dim="time")
    ds = ds.sel(time=~ds.indexes["time"].duplicated())
    ew = epiweek_series(pd.Series(ds.indexes["time"]))
    ds = ds.assign_coords(epi_week=("time", ew["epi_week"].to_numpy(int)))
    out = None
    for var, rule in variables.items():
        col = rule["column"]
        g = ds[var].groupby("epi_week")
        val = g.sum(skipna=True, min_count=1) if rule["agg"] == "sum" else g.mean(skipna=True)
        n = ds[var].notnull().groupby("epi_week").sum()
        df = xr.Dataset({col: val, f"{col}_ndays": n}).to_dataframe().reset_index()
        out = df if out is None else out.merge(df, on=["epi_week", "lat", "lon"])
    out["lon"], out["lat"] = out["lon"].round(4), out["lat"].round(4)
    if keep is not None:
        out = out.merge(keep, on=["lon", "lat"], how="inner")
    out.insert(2, "epi_year", np.int16(year))
    for rule in variables.values():
        out[rule["column"]] = out[rule["column"]].astype("float32")
        out[f"{rule['column']}_ndays"] = out[f"{rule['column']}_ndays"].astype("int8")
    out["epi_week"] = out["epi_week"].astype("int8")
    return out[
        [
            "lon",
            "lat",
            "epi_year",
            "epi_week",
            *[c for c in out.columns if c not in {"lon", "lat", "epi_year", "epi_week"}],
        ]
    ]


def build_source(raw: Path, silver: Path, src: str, cfg: dict, municipios: gpd.GeoDataFrame, years: range) -> dict:
    files = _files(raw, src)
    if not files:
        log.warning("no hay NetCDF de %s en %s: corre `ins-dengue download-climate`", src, raw / src)
        return {}
    dest = silver / f"clima_{src}"
    (dest / "semanal").mkdir(parents=True, exist_ok=True)
    px_all = pixel_grid(next(iter(files.values())))
    cw_path = dest / "cruce_municipio.parquet"
    fp = f"{len(municipios)}-{len(px_all)}-{cfg.get('res', 0.1)}"
    if cw_path.is_file() and (dest / ".cruce_fp").is_file() and (dest / ".cruce_fp").read_text() == fp:
        cw = pd.read_parquet(cw_path)
    else:
        cw = crosswalk(municipios, px_all, cfg.get("res", 0.1))
        cw.to_parquet(cw_path, index=False)
        (dest / ".cruce_fp").write_text(fp)
    keep = cw[["lon", "lat"]].drop_duplicates()
    keep.sort_values(["lon", "lat"]).to_parquet(dest / "pixeles.parquet", index=False)
    written = 0
    for y in years:
        target = dest / "semanal" / f"epi_year={y}.parquet"
        inputs = [files[k] for k in (y - 1, y, y + 1) if k in files]
        newest = max((f.stat().st_mtime for f in inputs), default=0)
        if target.is_file() and target.stat().st_mtime >= newest:
            continue
        df = weekly_year(files, y, cfg["variables"], keep)
        if df.empty:
            continue
        tmp = target.with_suffix(".tmp")
        df.to_parquet(tmp, index=False, compression="zstd")
        os.replace(tmp, target)
        written += 1
    return {"pixeles": len(keep), "cruce": len(cw), "anios_escritos": written}
