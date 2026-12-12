"""ENSO (El Niño / La Niña) desde NOAA, alineado a la semana epidemiológica **por fecha de publicación**.

Cada semana lleva el último valor que ya estaba publicado al cierre de la semana (sábado), así que un
modelo entrenado con estas columnas no ve información que en la vida real aún no existía:

* SST semanal (OISST v2.1, CPC ``wksst9120.for``): semanas centradas en miércoles, publicadas el lunes
  siguiente (≈ +5 días).
* ONI (CPC): trimestre móvil; se publica hacia el día 10 del mes siguiente al último mes del trimestre.
* MEI v2 (PSL): bimestre móvil; se publica hacia el día 10 del mes siguiente.

``enso_estado`` (tiempo real) se deriva del ONI publicado; ``enso_fase_oficial`` usa la regla de 5
trimestres consecutivos y por tanto información futura: es solo para describir, no para predecir.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

SEASONS = ["DJF", "JFM", "FMA", "MAM", "AMJ", "MJJ", "JJA", "JAS", "ASO", "SON", "OND", "NDJ"]
PUB_DAY = 10
WEEKLY_LAG_DAYS = 5
THRESH = 0.5


def parse_weekly_sst(text: str) -> pd.DataFrame:
    rows = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d{2}[A-Z]{3}\d{4})(.*)", line)
        if not m:
            continue
        nums = [float(x) for x in re.findall(r"-?\d+\.\d", m.group(2))]
        if len(nums) < 8:
            continue
        rows.append((pd.to_datetime(m.group(1), format="%d%b%Y"), nums[1], nums[5]))
    df = pd.DataFrame(rows, columns=["fecha", "nino12_ssta", "nino34_ssta"])
    df["disponible"] = df["fecha"] + pd.Timedelta(days=WEEKLY_LAG_DAYS)
    return df


def parse_oni(text: str) -> pd.DataFrame:
    rows = []
    for line in text.splitlines():
        p = line.split()
        if len(p) == 4 and p[0] in SEASONS:
            season, yr, _, anom = p[0], int(p[1]), p[2], float(p[3])
            end_month = SEASONS.index(season) + 2  # DJF termina en febrero
            end_year = yr
            if end_month > 12:  # NDJ termina en enero del año siguiente
                end_month -= 12
                end_year += 1
            center = SEASONS.index(season) + 1  # DJF centrado en enero
            rows.append((season, yr, end_year, end_month, center, anom))
    df = pd.DataFrame(rows, columns=["season", "yr", "end_year", "end_month", "center_month", "oni"])
    end = pd.to_datetime({"year": df["end_year"], "month": df["end_month"], "day": 1})
    df["disponible"] = end + pd.offsets.MonthBegin(1) + pd.Timedelta(days=PUB_DAY - 1)
    df["fase_oficial"] = official_phase(df["oni"].to_numpy())
    return df


def official_phase(oni: np.ndarray, n: int = 5) -> np.ndarray:
    """Regla del CPC: El Niño/La Niña cuando ≥ n trimestres seguidos superan ±0.5 °C."""
    out = np.full(len(oni), "neutral", dtype=object)
    for sign, label in ((1, "nino"), (-1, "nina")):
        hit = sign * oni >= THRESH
        i = 0
        while i < len(hit):
            if hit[i]:
                j = i
                while j < len(hit) and hit[j]:
                    j += 1
                if j - i >= n:
                    out[i:j] = label
                i = j
            else:
                i += 1
    return out


def parse_mei(text: str) -> pd.DataFrame:
    rows = []
    for line in text.splitlines():
        p = line.split()
        if len(p) == 13 and p[0].isdigit():
            y = int(p[0])
            for m, v in enumerate(p[1:], start=1):  # DJ termina en enero, JF en febrero...
                v = float(v)
                if v > -900:
                    rows.append((y, m, v))
    df = pd.DataFrame(rows, columns=["year", "month", "mei_v2"])
    end = pd.to_datetime({"year": df["year"], "month": df["month"], "day": 1})
    df["disponible"] = end + pd.offsets.MonthBegin(1) + pd.Timedelta(days=PUB_DAY - 1)
    return df


def _asof(cal: pd.DataFrame, obs: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    left = cal[["week_end"]].reset_index().sort_values("week_end")
    left["week_end"] = left["week_end"].astype("datetime64[ns]")
    right = obs[["disponible", *cols]].sort_values("disponible")
    right["disponible"] = right["disponible"].astype("datetime64[ns]")
    m = pd.merge_asof(left, right, left_on="week_end", right_on="disponible", direction="backward")
    return m.set_index("index").sort_index()[cols]


def weekly(cal: pd.DataFrame, sst: pd.DataFrame, oni: pd.DataFrame, mei: pd.DataFrame) -> pd.DataFrame:
    out = cal[["epi_year", "epi_week", "week_end", "week_start"]].copy()
    out[["nino12_ssta", "nino34_ssta"]] = _asof(cal, sst, ["nino12_ssta", "nino34_ssta"])
    out["oni"] = _asof(cal, oni, ["oni"])["oni"]
    out["mei_v2"] = _asof(cal, mei, ["mei_v2"])["mei_v2"]
    out["enso_estado"] = np.select([out["oni"] >= THRESH, out["oni"] <= -THRESH], ["nino", "nina"], "neutral")
    # fase oficial: la del trimestre centrado en el mes de la semana (retrospectiva)
    mid = out["week_start"] + pd.Timedelta(days=3)
    key = pd.DataFrame({"y": mid.dt.year, "m": mid.dt.month})
    ph = oni.assign(y=np.where(oni["center_month"] == 1, oni["yr"], oni["yr"]), m=oni["center_month"])
    out["enso_fase_oficial"] = key.merge(ph[["y", "m", "fase_oficial"]], on=["y", "m"], how="left")[
        "fase_oficial"
    ].to_numpy()
    return out.drop(columns=["week_end", "week_start"])


def build(raw_dir: Path, cal: pd.DataFrame) -> pd.DataFrame:
    rd = lambda n: (raw_dir / n).read_text(encoding="latin-1")
    return weekly(
        cal, parse_weekly_sst(rd("wksst9120.for")), parse_oni(rd("oni.ascii.txt")), parse_mei(rd("meiv2.data"))
    )
