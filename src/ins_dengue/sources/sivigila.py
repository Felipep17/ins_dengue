"""SIVIGILA (INS): microdatos públicos de dengue (210), dengue grave (220) y mortalidad por dengue (580).

Formato observado entre años (2007-2025) y cómo se trata:
* Encabezados en mayúsculas, a veces con espacios o tildes: se normalizan y se aceptan alias.
* ``COD_PAIS_R`` vacío en 2007-2019; residencia en el exterior = departamento ``01`` + país → municipio nulo.
* ``AREA`` = 1 en todo 2008 (no confiable ese año); ``AJUSTE`` solo 0 en 2008-2010.
* ``SEXO`` = I (indeterminado) → nulo; ``UNI_MED`` = 0 → edad nula; edades > 110 años → nulo.
* ``INI_SIN`` vacío en la mortalidad de 2007.
Sube ``TRANSFORM_VERSION`` si cambias estas reglas: invalida el caché de la partición.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from ins_dengue.domain.divipola import normalize_mpio
from ins_dengue.domain.epiweek import epiweek_series

log = logging.getLogger(__name__)
TRANSFORM_VERSION = "3"
MAX_AGE_YEARS = 110
DISCARD_AJUSTE = {"6", "D"}
ALIASES = {
    "COD_EVE": ["COD_EVE", "CODIGO_EVENTO"],
    "FEC_NOT": ["FEC_NOT", "FECHA_NOTIFICACION"],
    "SEMANA": ["SEMANA", "SEM"],
    "ANO": ["ANO", "ANIO", "AÑO", "YEAR"],
    "EDAD": ["EDAD"],
    "UNI_MED": ["UNI_MED", "UNIDAD_MEDIDA"],
    "SEXO": ["SEXO"],
    "AREA": ["AREA", "AREA_R"],
    "COD_DPTO_R": ["COD_DPTO_R"],
    "COD_MUN_R": ["COD_MUN_R"],
    "COD_DPTO_O": ["COD_DPTO_O"],
    "COD_MUN_O": ["COD_MUN_O"],
    "INI_SIN": ["INI_SIN", "FEC_INI_SIN"],
    "AJUSTE": ["AJUSTE"],
}
#: factor a años según UNI_MED: 1 años, 2 meses, 3 días, 4 horas, 5 minutos
UNI_FACTOR = {1: 1.0, 2: 1 / 12, 3: 1 / 365.25, 4: 1 / 8766, 5: 1 / 525960}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]+", "_", s.upper()).strip("_")


def read_file(path: Path) -> pd.DataFrame:
    """Lee el Excel como texto (sin inferir tipos) y devuelve las columnas canónicas presentes."""
    df = pd.read_excel(path, dtype=str, engine="calamine")
    cols = {_norm(c): c for c in df.columns}
    out = pd.DataFrame(index=df.index)
    for canon, alias in ALIASES.items():
        hit = next((cols[_norm(a)] for a in alias if _norm(a) in cols), None)
        out[canon] = df[hit] if hit is not None else pd.Series(pd.NA, index=df.index, dtype="string")
    return out


def _date(s: pd.Series) -> pd.Series:
    """Fechas de SIVIGILA: '29/06/2019 12:00:00 a. m.' (día/mes), ISO 'aaaa-mm-dd' o serial de Excel."""
    s = s.astype("string").str.strip()
    num = pd.to_numeric(s, errors="coerce")
    excel = pd.to_datetime(num, unit="D", origin="1899-12-30", errors="coerce")  # serial de Excel
    day = s.str.split(" ", n=1).str[0].str.split("T").str[0]
    dmy = pd.to_datetime(day, format="%d/%m/%Y", errors="coerce")
    iso = pd.to_datetime(day, format="%Y-%m-%d", errors="coerce")
    out = dmy.fillna(iso)
    return excel.where(num.notna() & (num > 20000), out).dt.normalize()


def clean(raw: pd.DataFrame, event: int, event_name: str, year: int) -> pd.DataFrame:
    df = pd.DataFrame(index=raw.index)
    df["cod_eve"] = pd.to_numeric(raw["COD_EVE"], errors="coerce").fillna(event).astype("int16")
    df["evento"] = event_name
    df["anio_archivo"] = np.int16(year)
    df["fec_not"] = _date(raw["FEC_NOT"])
    df["ini_sin"] = _date(raw["INI_SIN"])
    df["epi_year"] = pd.to_numeric(raw["ANO"], errors="coerce").fillna(year).astype("int16")
    week = pd.to_numeric(raw["SEMANA"], errors="coerce")
    fallback = epiweek_series(df["fec_not"])
    df["epi_week"] = week.fillna(fallback["epi_week"].astype("float")).astype("Int64")
    sym = epiweek_series(df["ini_sin"])
    df["epi_year_sintomas"] = sym["epi_year"].astype("Int16")
    df["epi_week_sintomas"] = sym["epi_week"].astype("Int8")
    edad = pd.to_numeric(raw["EDAD"], errors="coerce")
    uni = pd.to_numeric(raw["UNI_MED"], errors="coerce").map(UNI_FACTOR)
    years = (edad * uni).astype("float32")
    df["edad_anios"] = years.where((years >= 0) & (years <= MAX_AGE_YEARS))
    sexo = raw["SEXO"].astype("string").str.strip().str.upper()
    df["sexo"] = sexo.where(sexo.isin(["F", "M"]))
    area = pd.to_numeric(raw["AREA"], errors="coerce")
    df["area"] = area.where(area.isin([1, 2, 3])).astype("Int8")
    df["cod_mpio_residencia"] = [normalize_mpio(d, m) for d, m in zip(raw["COD_DPTO_R"], raw["COD_MUN_R"], strict=True)]
    df["cod_mpio_ocurrencia"] = [normalize_mpio(d, m) for d, m in zip(raw["COD_DPTO_O"], raw["COD_MUN_O"], strict=True)]
    df["ajuste"] = raw["AJUSTE"].astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
    keep = ~df["ajuste"].isin(DISCARD_AJUSTE).fillna(False) & df["epi_week"].between(1, 53)
    dropped = int((~keep).sum())
    if dropped:
        log.info("%s %d: %d registros descartados (ajuste 6/D o semana inválida)", event_name, year, dropped)
    df = df[keep].copy()
    df["epi_week"] = df["epi_week"].astype("int8")
    for c in ("cod_mpio_residencia", "cod_mpio_ocurrencia", "evento"):
        df[c] = df[c].astype("string")
    return df.reset_index(drop=True)


def build_year(raw_dir: Path, out_dir: Path, year: int, events: dict[int, str]) -> Path | None:
    """Limpia todos los eventos de un año a ``casos_dengue/anio=<año>/part.parquet``."""
    frames = []
    for ev, name in events.items():
        f = raw_dir / f"Datos_{year}_{ev}.xlsx"
        if not f.is_file():
            log.warning("falta %s", f.name)
            continue
        frames.append(clean(read_file(f), int(ev), name, year))
    if not frames:
        return None
    dest = out_dir / f"anio={year}"
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / "part.parquet"
    pd.concat(frames, ignore_index=True).to_parquet(out.with_suffix(".tmp"), index=False)
    out.with_suffix(".tmp").replace(out)
    return out
