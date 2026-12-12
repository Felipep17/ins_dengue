"""DANE — Marco Geoestadístico Nacional, solo nivel municipio."""

from __future__ import annotations

import re
import unicodedata
import zipfile
from pathlib import Path

import geopandas as gpd

from ins_dengue.domain.divipola import normalize_cod_mpio

CRS_AREA = "EPSG:9377"  # MAGNA-SIRGAS / Origen-Nacional (área en m²)


def _n(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().upper())


def _pick(cols: list[str], *candidates: str) -> str:
    norm = {_n(c): c for c in cols}
    for cand in candidates:
        if _n(cand) in norm:
            return norm[_n(cand)]
    raise KeyError(f"no encontré ninguna de {candidates} en {cols}")


def read_mgn(path: Path) -> gpd.GeoDataFrame:
    """Lee el MGN (zip con .shp/.gpkg o archivo directo) y lo deja en el esquema de ``municipios``."""
    if path.suffix == ".zip":
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith((".shp", ".gpkg"))]
            mp = [n for n in names if "mpio" in n.lower()] or names
        gdf = gpd.read_file(f"zip://{path}!{mp[0]}")
    else:
        gdf = gpd.read_file(path)
    cols = list(gdf.columns)
    code = _pick(cols, "MPIO_CDPMP", "MPIO_CCNCT", "COD_MPIO", "DPTOMPIO")
    out = gpd.GeoDataFrame(
        {
            "cod_mpio": gdf[code].map(normalize_cod_mpio),
            "municipio": gdf[_pick(cols, "MPIO_CNMBR", "NOM_MPIO", "MPIO_NOMBRE")].astype(str).str.strip(),
            "departamento": gdf[_pick(cols, "DPTO_CNMBR", "DPT_CNMBR", "NOM_DPTO")].astype(str).str.strip(),
        },
        geometry=gdf.geometry,
        crs=gdf.crs,
    ).dropna(subset=["cod_mpio"])
    out = out.dissolve(by="cod_mpio", aggfunc="first", as_index=False)  # por si un municipio viene en partes
    out["cod_dpto"] = out["cod_mpio"].str[:2]
    out = out.to_crs("EPSG:4326")
    out["geometry"] = out.geometry.make_valid()
    out["area_km2"] = out.to_crs(CRS_AREA).area / 1e6
    rp = out.geometry.representative_point()
    out["lon"], out["lat"] = rp.x, rp.y
    return (
        out[["cod_mpio", "cod_dpto", "municipio", "departamento", "area_km2", "lon", "lat", "geometry"]]
        .sort_values("cod_mpio")
        .reset_index(drop=True)
    )
