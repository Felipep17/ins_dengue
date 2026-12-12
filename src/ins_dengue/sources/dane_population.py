"""DANE: proyecciones de población municipal por área (cabecera / centros poblados y rural disperso).

El Excel trae unas filas de título antes del encabezado; se busca la fila que contiene el código del
municipio (``DPMP``/``MPIO``) y el año. Formato largo (una fila por municipio × año × área) o ancho
(columnas Total / Cabecera / Centros poblados): ambos se aceptan.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from ins_dengue.domain.divipola import normalize_cod_mpio


def _n(s: object) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", " ", s).strip()


def _find_header(raw: pd.DataFrame) -> int:
    for i in range(min(30, len(raw))):
        vals = {_n(v) for v in raw.iloc[i].tolist()}
        if ({"DPMP", "MPIO", "COD MPIO", "CODIGO MUNICIPIO"} & vals) and ({"ANO", "ANIO"} & vals):
            return i
    raise ValueError("no encontré el encabezado (DPMP/MPIO + AÑO) en el Excel del DANE")


def read_projection(path: Path) -> pd.DataFrame:
    """Devuelve cod_mpio, anio, pob_total, pob_cabecera, pob_rural."""
    frames = []
    sheets = pd.read_excel(path, sheet_name=None, header=None, dtype=object, engine="calamine")
    for raw in sheets.values():
        try:
            h = _find_header(raw)
        except ValueError:
            continue
        df = raw.iloc[h + 1 :].copy()
        df.columns = [_n(c) for c in raw.iloc[h]]
        # el DANE intercambia los nombres DPMP/MPIO entre archivos: se elige la columna con códigos de 5 dígitos
        candidates = [c for c in ("DPMP", "MPIO", "COD MPIO", "CODIGO MUNICIPIO") if c in df.columns]
        code = max(candidates, key=lambda c: df[c].astype(str).str.fullmatch(r"\d{4,5}(\.0)?").mean())
        year = "ANO" if "ANO" in df.columns else "ANIO"
        out = pd.DataFrame(
            {"cod_mpio": df[code].map(normalize_cod_mpio), "anio": pd.to_numeric(df[year], errors="coerce")}
        )
        area_col = next((c for c in df.columns if c.startswith("AREA")), None)
        total_col = next((c for c in df.columns if c in {"TOTAL", "POBLACION", "POBLACION TOTAL"}), None)
        if area_col and total_col:  # largo: una fila por área
            out["area"] = df[area_col].map(_n)
            out["valor"] = pd.to_numeric(df[total_col], errors="coerce")
            out = out.dropna(subset=["cod_mpio", "anio"])
            wide = out.pivot_table(index=["cod_mpio", "anio"], columns="area", values="valor", aggfunc="sum")
            pick = lambda key: wide[[c for c in wide.columns if key in c]].sum(axis=1, min_count=1)
            res = pd.DataFrame(
                {"pob_total": pick("TOTAL"), "pob_cabecera": pick("CABECERA"), "pob_rural": pick("RURAL")}
            ).reset_index()
        else:  # ancho
            num = lambda key: pd.to_numeric(df[next(c for c in df.columns if key in c)], errors="coerce")
            res = out.assign(pob_total=num("TOTAL"), pob_cabecera=num("CABECERA"), pob_rural=num("RURAL"))
            res = res.dropna(subset=["cod_mpio", "anio"])
        frames.append(res)
    if not frames:
        raise ValueError(f"{path.name}: ninguna hoja con proyecciones municipales")
    return pd.concat(frames, ignore_index=True)


def annual(frames: list[pd.DataFrame]) -> pd.DataFrame:
    df = pd.concat(frames, ignore_index=True).drop_duplicates(["cod_mpio", "anio"], keep="last")
    df["anio"] = df["anio"].astype("int16")
    df["existe"] = df["pob_total"].fillna(0) > 0
    for c in ("pob_total", "pob_cabecera", "pob_rural"):
        df[c] = df[c].astype("float64").where(df["existe"])
    df["prop_urbana"] = (df["pob_cabecera"] / df["pob_total"]).clip(0, 1)
    return df.sort_values(["cod_mpio", "anio"]).reset_index(drop=True)[
        ["cod_mpio", "anio", "pob_total", "pob_cabecera", "pob_rural", "prop_urbana", "existe"]
    ]


def weekly(annual_df: pd.DataFrame, calendar: pd.DataFrame) -> pd.DataFrame:
    """Interpola linealmente entre el 30 de junio de cada año, al miércoles de cada semana."""
    cal = calendar[["epi_year", "epi_week", "week_start"]].copy()
    mid = cal["week_start"] + pd.Timedelta(days=3)
    frac_year = mid.dt.year + (mid.dt.day_of_year - 181) / 365.25  # 181 ≈ 30 de junio
    out = []
    for cod, g in annual_df.groupby("cod_mpio", sort=True):
        x = g["anio"].to_numpy(float)
        ok = g["existe"].to_numpy()
        pt = np.interp(frac_year, x[ok], g["pob_total"].to_numpy()[ok]) if ok.any() else np.full(len(cal), np.nan)
        pu = np.interp(frac_year, x[ok], g["prop_urbana"].to_numpy()[ok]) if ok.any() else np.full(len(cal), np.nan)
        exists = pd.Series(g["existe"].to_numpy(), index=g["anio"].to_numpy()).reindex(mid.dt.year.to_numpy())
        ex = exists.fillna(False).to_numpy(bool)
        out.append(
            pd.DataFrame(
                {
                    "cod_mpio": cod,
                    "epi_year": cal["epi_year"].to_numpy(),
                    "epi_week": cal["epi_week"].to_numpy(),
                    "pob_total": np.where(ex, pt, np.nan),
                    "prop_urbana": np.where(ex, pu, np.nan),
                    "existe": ex,
                }
            )
        )
    return pd.concat(out, ignore_index=True)
