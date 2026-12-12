"""Descarga de clima diario recortado al extent de Colombia, del año más viejo al más reciente.

Salida: ``data/raw/clima/<fuente>/<fuente>_<año>.nc`` con dimensiones ``time, lat, lon`` y una variable
por cada clave de ``climate.sources.<fuente>.variables`` (unidades finales: °C, %, hPa, mm).

* **AgERA5 v2.0** (Copernicus CDS, ``sis-agrometeorological-indicators``): requiere ``CDSAPI_URL`` y
  ``CDSAPI_KEY`` en ``.env`` (cuenta gratuita en https://cds.climate.copernicus.eu y aceptar la licencia).
* **IMERG V07 Final, diario** (NASA GES DISC, ``GPM_3IMERGDF``): requiere ``EARTHDATA_USERNAME`` y
  ``EARTHDATA_PASSWORD`` (o ``EARTHDATA_TOKEN``) de https://urs.earthdata.nasa.gov, con la aplicación
  "NASA GESDISC DATA ARCHIVE" autorizada en el perfil.

Instalar los clientes: ``uv sync --extra clima``. Cada año se escribe de forma atómica y un año ya
completo no se vuelve a bajar (el año en curso se refresca siempre).
"""

from __future__ import annotations

import datetime as dt
import logging
import os
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

log = logging.getLogger(__name__)

#: AgERA5: variable del CDS + estadístico y conversión a la unidad final.
AGERA5_REQUEST = {
    "temp_mean_2m": ("2m_temperature", "24_hour_mean", "K→C"),
    "temp_max_2m": ("2m_temperature", "24_hour_maximum", "K→C"),
    "temp_min_2m": ("2m_temperature", "24_hour_minimum", "K→C"),
    "dewpoint_temp_2m": ("2m_dewpoint_temperature", "24_hour_mean", "K→C"),
    "relative_humidity_2m_max": ("2m_relative_humidity_derived", "24_hour_maximum", None),
    "relative_humidity_2m_min": ("2m_relative_humidity_derived", "24_hour_minimum", None),
    "vapour_pressure_deficit_tmax": ("vapour_pressure_deficit_at_maximum_temperature", None, "kPa→hPa"),
    "reference_evapotranspiration": ("reference_evapotranspiration", None, None),
}


def _clip(ds: xr.Dataset, bbox: list[float]) -> xr.Dataset:
    lon0, lat0, lon1, lat1 = bbox
    ren = {k: v for k, v in {"longitude": "lon", "latitude": "lat"}.items() if k in ds.dims or k in ds.coords}
    ds = ds.rename(ren)
    if ds.lat[0] > ds.lat[-1]:
        ds = ds.sortby("lat")
    return ds.sel(lon=slice(lon0, lon1), lat=slice(lat0, lat1))


def _write(ds: xr.Dataset, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp.nc")
    enc = {v: {"zlib": True, "complevel": 4, "dtype": "float32"} for v in ds.data_vars}
    ds.to_netcdf(tmp, encoding=enc)
    ds.close()
    os.replace(tmp, dest)


def agera5_year(year: int, bbox: list[float], variables: dict, dest: Path) -> Path:
    import cdsapi  # opcional: uv sync --extra clima

    client = cdsapi.Client(quiet=True)
    lon0, lat0, lon1, lat1 = bbox
    today = dt.date.today()
    # AgERA5 publica con ~1 semana de rezago: del año en curso se piden solo los meses ya cerrados
    months = [
        f"{m:02d}" for m in range(1, 13) if dt.date(year, m, 1) <= today and (year, m) != (today.year, today.month)
    ]
    if not months:
        raise RuntimeError(f"AgERA5 {year}: aún no hay meses completos")
    parts = []
    with tempfile.TemporaryDirectory() as td:
        for key in variables:
            var, stat, conv = AGERA5_REQUEST[key]
            req = {
                "variable": var,
                "year": str(year),
                "month": months,
                "day": [f"{d:02d}" for d in range(1, 32)],
                "version": "2_0",
                "area": [lat1, lon0, lat0, lon1],
            }
            if stat:
                req["statistic"] = [stat]
            zpath = Path(td) / f"{key}.zip"
            client.retrieve("sis-agrometeorological-indicators", req, str(zpath))
            with zipfile.ZipFile(zpath) as z:
                z.extractall(Path(td) / key)
            days = []
            for nc in sorted((Path(td) / key).rglob("*.nc")):  # un NetCDF por día; sin dask
                with xr.open_dataset(nc) as one:
                    days.append(_clip(one, bbox)[next(iter(one.data_vars))].load())
            if not days:
                raise RuntimeError(f"AgERA5 {year} {key}: el zip no trae NetCDF")
            da = xr.concat(days, dim="time").sortby("time")
            da = da.sel(time=~da.indexes["time"].duplicated())
            if conv == "K→C":
                da = da - 273.15
            elif conv == "kPa→hPa":
                da = da * 10
            da["time"] = da.indexes["time"].normalize()
            parts.append(da.to_dataset(name=key))
        out = xr.merge(parts)
        _write(out, dest)
    return dest


def imerg_year(year: int, bbox: list[float], dest: Path, workers: int = 8) -> Path:
    """IMERG V07 Final diario, leído por streaming (solo el recorte de Colombia, no el archivo global de ~35 MB)."""
    from concurrent.futures import ThreadPoolExecutor

    import earthaccess  # opcional: uv sync --extra clima

    earthaccess.login(strategy="environment")
    end = min(dt.date(year, 12, 31), dt.date.today())
    res = earthaccess.search_data(
        short_name="GPM_3IMERGDF", version="07", temporal=(f"{year}-01-01", end.isoformat()), bounding_box=tuple(bbox)
    )
    if not res:
        raise RuntimeError(f"IMERG {year}: sin granulos publicados")
    files = earthaccess.open(res)

    def one(f):
        return _imerg_day(f, bbox)

    with ThreadPoolExecutor(workers) as ex:
        days = list(ex.map(one, files))
    out = xr.concat(days, dim="time").sortby("time")
    out = out.sel(time=~out.indexes["time"].duplicated())
    _write(out, dest)
    return dest


def imerg_year_gee(
    year: int,
    bbox: list[float],
    dest: Path,
    utc_offset_hours: int = -5,
    collection: str = "NASA/GPM_L3/IMERG_V07",
    project: str | None = None,
) -> Path:
    """IMERG V07 desde Google Earth Engine (sin cuenta de NASA): suma diaria en hora local de Colombia.

    La colección es semihoraria (mm/h): la lluvia del día local es Σ(precipitación × 0.5 h) entre las 00:00 y
    las 24:00 locales. Se piden los días de un mes como bandas de una sola imagen (una llamada por mes), en la
    rejilla nativa de 0.1° (centros en x.x5) recortada al extent de Colombia. Credenciales: las de
    ``earthengine authenticate`` (~/.config/earthengine) y el proyecto de ``GEE_PROJECT`` en .env.
    """
    import ee  # opcional: uv sync --extra clima

    ee.Initialize(project=os.environ.get("GEE_PROJECT") or project or None)
    lon0, lat0, lon1, lat1 = bbox
    x0, y1 = np.floor(lon0 * 10) / 10, np.ceil(lat1 * 10) / 10
    width, height = round((np.ceil(lon1 * 10) / 10 - x0) * 10), round((y1 - np.floor(lat0 * 10) / 10) * 10)
    grid = {
        "dimensions": {"width": int(width), "height": int(height)},
        "affineTransform": {
            "scaleX": 0.1,
            "shearX": 0,
            "translateX": float(x0),
            "shearY": 0,
            "scaleY": -0.1,
            "translateY": float(y1),
        },
        "crsCode": "EPSG:4326",
    }
    lons = np.round(x0 + 0.05 + 0.1 * np.arange(width), 2)
    lats = np.round(y1 - 0.05 - 0.1 * np.arange(height), 2)
    coll = ee.ImageCollection(collection).select("precipitation")
    last = pd.Timestamp(coll.sort("system:time_start", False).first().date().format("YYYY-MM-dd").getInfo())
    shift = pd.Timedelta(hours=-utc_offset_hours)  # día local d = [d + 5 h, d + 29 h) en UTC
    days_all = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    days_all = days_all[days_all + pd.Timedelta(days=1) + shift <= last + pd.Timedelta(days=1)]
    if days_all.empty:
        raise RuntimeError(f"IMERG (GEE) {year}: sin datos publicados")
    out = []
    for _, days in pd.Series(days_all).groupby(days_all.month):
        imgs = []
        for d in days:
            start = (d + shift).strftime("%Y-%m-%dT%H:%M:%S")
            end = (d + pd.Timedelta(days=1) + shift).strftime("%Y-%m-%dT%H:%M:%S")
            imgs.append(coll.filterDate(start, end).sum().multiply(0.5).rename(f"d{d:%Y%m%d}"))
        img = ee.Image.cat(imgs)
        arr = ee.data.computePixels({"expression": img, "fileFormat": "NUMPY_NDARRAY", "grid": grid})
        for d in days:
            out.append(np.asarray(arr[f"d{d:%Y%m%d}"], dtype="float32"))
    data = np.stack(out)[:, ::-1, :]  # filas de norte a sur → latitud ascendente
    ds = xr.Dataset(
        {"precipitation": (("time", "lat", "lon"), data)}, coords={"time": days_all, "lat": lats[::-1], "lon": lons}
    )
    _write(ds, dest)
    return dest


def _imerg_day(f, bbox: list[float]) -> xr.Dataset:
    """Un archivo diario de IMERG (ruta o archivo remoto) → recorte (time, lat, lon) en mm/día.

    El tiempo se decodifica a mano ('days since 1980-01-06'): IMERG declara calendarios que xarray
    a veces convierte a cftime.
    """
    with xr.open_dataset(f, engine="h5netcdf", decode_times=False) as ds:
        units = ds["time"].attrs.get("units", "days since 1970-01-01")
        step, _, origin = units.partition(" since ")
        t0 = pd.Timestamp(origin.replace("Z", "").strip())
        unit = {"days": "D", "hours": "h", "minutes": "min", "seconds": "s"}.get(step.strip().lower(), "D")
        times = [t0 + pd.to_timedelta(float(v), unit=unit) for v in ds["time"].values]
        da = ds["precipitation"]
        if da.dims[-1] == "lat":
            da = da.transpose(..., "lat", "lon")
        out = _clip(da.to_dataset(name="precipitation"), bbox).load()
    out = out.assign_coords(time=pd.DatetimeIndex(times).normalize())
    return out


def download_all(
    raw: Path, sources: dict, bbox: list[float], start_year: int, end_year: int, only: list[str] | None = None
) -> dict:
    """Del año más viejo al más reciente. Un año que falla se registra y se sigue con el siguiente:
    volver a correr el comando completa solo lo que falta."""
    this_year = dt.date.today().year
    failed: dict[str, list[int]] = {}
    for src, cfg in sources.items():
        if only and src not in only:
            continue
        for year in range(start_year, min(end_year, this_year) + 1):
            dest = raw / src / f"{src}_{year}.nc"
            if dest.is_file() and year < this_year:
                continue
            log.info("clima %s %d …", src, year)
            try:
                if src == "agera5":
                    agera5_year(year, bbox, cfg["variables"], dest)
                elif src == "imerg" and cfg.get("backend", "earthdata") == "gee":
                    imerg_year_gee(
                        year,
                        bbox,
                        dest,
                        cfg.get("utc_offset_hours", -5),
                        cfg.get("gee_collection", "NASA/GPM_L3/IMERG_V07"),
                    )
                elif src == "imerg":
                    imerg_year(year, bbox, dest)
                else:
                    raise ValueError(f"fuente de clima desconocida: {src}")
            except Exception as e:
                log.error("clima %s %d falló: %s", src, year, e)
                failed.setdefault(src, []).append(year)
    if failed:
        log.error("años de clima pendientes (vuelve a correr download-climate): %s", failed)
    return failed


def coverage(raw: Path, src: str) -> dict[int, int]:
    """Días con dato por año (para el reporte de disponibilidad)."""
    out = {}
    for f in sorted((raw / src).glob(f"{src}_*.nc")):
        with xr.open_dataset(f) as ds:
            v = ds[next(iter(ds.data_vars))]
            out[int(f.stem.split("_")[-1])] = int(np.isfinite(v).any(dim=("lat", "lon")).sum())
    return out
