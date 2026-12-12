"""Semana epidemiológica MMWR (la que usa el INS): domingo a sábado; la semana 1 es la que contiene
el 4 de enero (equivalente: la primera semana con al menos 4 días en el año). Hay años de 53 semanas."""

from __future__ import annotations

import datetime as dt

import pandas as pd


def year_start(year: int) -> dt.date:
    """Domingo que abre la semana 1 del año epidemiológico."""
    jan4 = dt.date(year, 1, 4)
    return jan4 - dt.timedelta(days=(jan4.weekday() + 1) % 7)


def weeks_in_year(year: int) -> int:
    return (year_start(year + 1) - year_start(year)).days // 7


def epiweek(d: dt.date) -> tuple[int, int]:
    """(epi_year, epi_week) de una fecha."""
    if isinstance(d, dt.datetime):
        d = d.date()
    y = d.year
    if d < year_start(y):
        y -= 1
    elif d >= year_start(y + 1):
        y += 1
    return y, (d - year_start(y)).days // 7 + 1


def week_start(year: int, week: int) -> dt.date:
    if not 1 <= week <= weeks_in_year(year):
        raise ValueError(f"semana {week} no existe en {year}")
    return year_start(year) + dt.timedelta(weeks=week - 1)


def epiweek_series(dates: pd.Series) -> pd.DataFrame:
    """Vectorizado: columnas epi_year, epi_week para una serie de fechas (NaT → nulos)."""
    d = pd.to_datetime(dates, errors="coerce")
    sunday = d - pd.to_timedelta((d.dt.day_of_week + 1) % 7, unit="D")  # domingo que abre la semana
    # el año epidemiológico es el del miércoles... equivalente MMWR: el del sábado de la semana con ≥4 días;
    # el día 4 de la semana (miércoles) siempre cae en el año epidemiológico correcto.
    wed = sunday + pd.Timedelta(days=3)
    year = wed.dt.year
    jan4 = pd.to_datetime(year.astype("Int64").astype(str) + "-01-04", errors="coerce")
    start = jan4 - pd.to_timedelta((jan4.dt.day_of_week + 1) % 7, unit="D")
    week = ((sunday - start).dt.days // 7 + 1).astype("Int64")
    return pd.DataFrame({"epi_year": year.astype("Int64"), "epi_week": week}, index=dates.index)


def calendar(first_year: int, last_year: int) -> pd.DataFrame:
    """Calendario completo: epi_year, epi_week, week_start, week_end, week_index (0 = primera semana)."""
    rows = []
    for y in range(first_year, last_year + 1):
        for w in range(1, weeks_in_year(y) + 1):
            s = week_start(y, w)
            rows.append((y, w, s, s + dt.timedelta(days=6)))
    df = pd.DataFrame(rows, columns=["epi_year", "epi_week", "week_start", "week_end"])
    df["week_start"] = pd.to_datetime(df["week_start"])
    df["week_end"] = pd.to_datetime(df["week_end"])
    df["week_index"] = range(len(df))
    return df.astype({"epi_year": "int16", "epi_week": "int8", "week_index": "int32"})
