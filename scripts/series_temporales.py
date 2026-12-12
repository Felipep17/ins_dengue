"""Series semanales de casos y covariables temporales (nacional y por departamento), desde ``abt_base``.

    uv run python scripts/series_temporales.py
        → data/gold/tablero/series_semanales.csv   (Colombia + 33 departamentos × semana)
        → data/gold/tablero/enso_semanal.csv       (índices ENSO nacionales por semana)
        → docs/figuras/series_temporales.png       (figura nacional para la documentación)

Agregación de municipio a departamento o país:
* casos: suma; tasa por 100 000 = Σ casos / Σ población × 10⁵.
* clima: media ponderada por población (el clima que vive la gente). La lluvia sigue siendo
  ACUMULADA semanal (mm/semana): se promedian láminas semanales entre municipios, no días.
"""

from pathlib import Path

import duckdb
import geopandas as gpd
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data" / "gold" / "abt" / "abt_base" / "*.parquet"
OUT_DIR = ROOT / "data" / "gold" / "tablero"
FIG = ROOT / "docs" / "figuras" / "series_temporales.png"
CLIMA = ["precip_mm", "temp_media_c", "temp_max_c", "temp_min_c", "hr_min_pct", "aptitud_termica"]


def series(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    w = ", ".join(f"round(sum({c} * pob_total) / sum(pob_total), 2) AS {c}" for c in CLIMA)
    agg = f"""sum(casos_total)::INTEGER AS casos, sum(casos_dengue_grave)::INTEGER AS casos_grave,
              sum(muertes_dengue)::INTEGER AS muertes, round(sum(pob_total))::BIGINT AS poblacion,
              round(sum(casos_total) / sum(pob_total) * 1e5, 2) AS tasa_100k, {w}"""
    keys = "epi_year, epi_week, week_start"
    nac = con.execute(f"SELECT '00' AS cod_dpto, {keys}, {agg} FROM read_parquet('{BASE}') GROUP BY {keys}").df()
    dep = con.execute(f"SELECT cod_dpto, {keys}, {agg} FROM read_parquet('{BASE}') GROUP BY cod_dpto, {keys}").df()
    mun = gpd.read_parquet(ROOT / "data" / "silver" / "municipios.parquet")
    names = mun.drop_duplicates("cod_dpto").set_index("cod_dpto")["departamento"].str.title()
    df = pd.concat([nac, dep], ignore_index=True)
    df.insert(0, "ambito", df["cod_dpto"].map(names).fillna("Colombia"))
    df["semana"] = pd.to_datetime(df["week_start"]).dt.strftime("%Y-%m-%d")
    cols = [
        "ambito",
        "cod_dpto",
        "semana",
        "epi_year",
        "epi_week",
        "casos",
        "casos_grave",
        "muertes",
        "poblacion",
        "tasa_100k",
        *CLIMA,
    ]
    return df[cols].sort_values(["cod_dpto", "semana"]).reset_index(drop=True)


def enso(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute(
        f"""SELECT DISTINCT epi_year, epi_week, week_start, round(nino34_ssta, 2) AS nino34_ssta,
                   round(nino12_ssta, 2) AS nino12_ssta, round(oni, 2) AS oni, round(mei_v2, 2) AS mei_v2,
                   enso_estado FROM read_parquet('{BASE}') ORDER BY week_start"""
    ).df()
    df.insert(0, "semana", pd.to_datetime(df.pop("week_start")).dt.strftime("%Y-%m-%d"))
    return df


def figure(s: pd.DataFrame, e: pd.DataFrame) -> None:
    plt.rcParams.update(
        {
            "font.size": 9,
            "axes.titlesize": 9,
            "axes.labelsize": 8,
            "xtick.labelsize": 7,
            "ytick.labelsize": 7,
            "legend.fontsize": 7,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.titlelocation": "left",
            "legend.frameon": False,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
        }
    )
    n = s[s["cod_dpto"] == "00"].copy()
    n["t"] = pd.to_datetime(n["semana"])
    e = e.assign(t=pd.to_datetime(e["semana"]))
    panels = [
        ("a  Casos de dengue notificados por semana (210 + 220)", "casos", "casos", "#333333"),
        ("b  Tasa semanal nacional", "tasa_100k", "por 100 000 hab.", "#7b3fa0"),
        ("c  Lluvia acumulada semanal (IMERG, media ponderada por población)", "precip_mm", "mm/semana", "#2b7bba"),
        ("d  Temperatura media, mínima y máxima (AgERA5, ponderada por población)", "temp_media_c", "°C", "#d1495b"),
        ("e  Humedad relativa mínima diaria (AgERA5)", "hr_min_pct", "%", "#2a9d8f"),
        ("f  Aptitud térmica para Aedes aegypti (Brière, 0-1)", "aptitud_termica", "0-1", "#e07a1f"),
    ]
    fig, axes = plt.subplots(len(panels) + 1, 1, figsize=(7.2, 10.5), sharex=True)
    estados = e[["t", "enso_estado"]]
    for ax in axes:
        for estado, color in (("nino", "#f4a261"), ("nina", "#8ab6d6")):
            on = (estados["enso_estado"] == estado).to_numpy()
            ax.fill_between(
                estados["t"],
                0,
                1,
                where=on,
                color=color,
                alpha=0.25,
                lw=0,
                transform=ax.get_xaxis_transform(),
                step="mid",
            )
    for ax, (title, col, unit, color) in zip(axes, panels, strict=False):
        if col == "temp_media_c":
            ax.fill_between(n["t"], n["temp_min_c"], n["temp_max_c"], color=color, alpha=0.18, lw=0, label="mín-máx")
        ax.plot(n["t"], n[col], color=color, lw=0.8)
        if col == "precip_mm":
            ax.plot(
                n["t"],
                n[col].rolling(13, center=True, min_periods=1).mean(),
                color="#0b3c6b",
                lw=1.1,
                label="media móvil 13 sem.",
            )
            ax.legend(loc="upper left", ncols=2)
        ax.set_title(title)
        ax.set_ylabel(unit)
        ax.margins(x=0.005)
    ax = axes[-1]
    ax.axhline(0, color="#999999", lw=0.6)
    ax.plot(e["t"], e["nino34_ssta"], color="#333333", lw=0.8, label="Niño 3.4 (semanal)")
    ax.plot(e["t"], e["oni"], color="#c0392b", lw=1.2, label="ONI publicado")
    ax.set_title("g  El Niño / La Niña: anomalía de la temperatura del mar (sombreado: estado según el ONI)")
    ax.set_ylabel("°C")
    from matplotlib.patches import Patch

    h, lab = ax.get_legend_handles_labels()
    h += [Patch(color="#f4a261", alpha=0.4), Patch(color="#8ab6d6", alpha=0.4)]
    ax.legend(h, [*lab, "El Niño", "La Niña"], loc="upper left", ncols=4)
    ax.xaxis.set_major_locator(mdates.YearLocator(2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    fig.suptitle(
        "Dengue en Colombia y covariables temporales, semana epidemiológica 2007-2025 (clima hasta 2026)",
        x=0.01,
        ha="left",
        fontsize=10,
    )
    fig.tight_layout()
    FIG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG)


if __name__ == "__main__":
    con = duckdb.connect()
    s, e = series(con), enso(con)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    s.to_csv(OUT_DIR / "series_semanales.csv", index=False)
    e.to_csv(OUT_DIR / "enso_semanal.csv", index=False)
    figure(s, e)
    print(f"{len(s):,} filas ({s['ambito'].nunique()} ámbitos), {len(e):,} semanas ENSO → {FIG.name}")
