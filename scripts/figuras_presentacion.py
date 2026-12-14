"""Figuras y cifras para la presentación de resultados (desde abt_base y silver).

uv run python scripts/figuras_presentacion.py → docs/figuras/pres_*.png y data/reports/cifras_presentacion.json
"""

import json
from pathlib import Path

import duckdb
import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LogNorm

ROOT = Path(__file__).resolve().parents[1]
B = (ROOT / "data/gold/abt/abt_base/*.parquet").as_posix()
FIG = ROOT / "docs" / "figuras"
plt.rcParams.update(
    {
        "font.size": 11,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.titlelocation": "left",
        "savefig.dpi": 200,
        "savefig.bbox": "tight",
        "legend.frameon": False,
    }
)
con = duckdb.connect()
out = {}

nat = con.execute(f"""SELECT id_tiempo, any_value(week_start) week_start, sum(casos_total) casos, sum(pob_total) pob,
    sum(precip_mm*pob_total)/sum(pob_total) precip, sum(temp_media_c*pob_total)/sum(pob_total) temp,
    sum(hr_min_pct*pob_total)/sum(pob_total) hr, sum(aptitud_termica*pob_total)/sum(pob_total) apt,
    any_value(nino34_ssta) n34, any_value(oni) oni FROM read_parquet('{B}') GROUP BY 1 ORDER BY 1""").df()
nat["tasa"] = nat.casos / nat.pob * 1e5
yr = con.execute(
    f"SELECT epi_year, sum(casos_total) c, sum(muertes_dengue) m, sum(casos_dengue_grave) g FROM read_parquet('{B}') GROUP BY 1 ORDER BY 1"
).df()
out["casos_por_anio"] = yr.set_index("epi_year")["c"].astype(int).to_dict()
out["muertes_por_anio"] = yr.set_index("epi_year")["m"].astype(int).to_dict()
out["total_casos"] = int(yr.c.sum())
out["total_muertes"] = int(yr.m.sum())
out["total_graves"] = int(yr.g.sum())

# correlación cruzada con rezago (casos en t vs covariable en t-k), series sin estacionalidad (z-score por semana del año)
nat["wk"] = pd.to_datetime(nat.week_start).dt.isocalendar().week.clip(upper=52).astype(int)


def anom(s):
    return (s - s.groupby(nat.wk).transform("mean")) / s.groupby(nat.wk).transform("std")


y = np.log1p(nat.casos)
lags = range(0, 27)
cc = {}
for v, lab in (
    ("temp", "Temperatura media"),
    ("precip", "Lluvia semanal"),
    ("hr", "Humedad mínima"),
    ("n34", "Niño 3.4"),
):
    x = anom(nat[v])
    ya = anom(y)
    cc[lab] = [float(ya.corr(x.shift(k))) for k in lags]
out["correlacion_rezago"] = {
    k: {"max": round(max(v, key=abs), 3), "lag_semanas": int(np.argmax(np.abs(v)))} for k, v in cc.items()
}
fig, ax = plt.subplots(figsize=(8, 4.2))
for (lab, vals), c in zip(cc.items(), ["#d1495b", "#2b7bba", "#2a9d8f", "#333333"], strict=True):
    ax.plot(list(lags), vals, lw=2, color=c, label=lab)
ax.axhline(0, color="#999", lw=0.8)
ax.set_xlabel("Rezago (semanas): covariable en t − k frente a casos en t")
ax.set_ylabel("Correlación (anomalías)")
ax.set_title("Casos nacionales vs. clima y ENSO rezagados (anomalías sin estacionalidad, 2007-2025)")
ax.legend(ncols=2)
fig.savefig(FIG / "pres_correlacion_rezagos.png")
plt.close(fig)

# perfil estacional
prof = nat.groupby("wk").agg(casos=("casos", "mean"), precip=("precip", "mean"), temp=("temp", "mean"))
fig, ax = plt.subplots(figsize=(8, 4))
ax.bar(prof.index, prof.casos, color="#7b3fa0", alpha=0.75, label="Casos promedio por semana")
ax.set_xlabel("Semana epidemiológica")
ax.set_ylabel("Casos (promedio 2007-2025)")
ax2 = ax.twinx()
ax2.plot(prof.index, prof.precip, color="#2b7bba", lw=2, label="Lluvia (mm/semana)")
ax2.set_ylabel("Lluvia mm/semana")
ax2.spines["top"].set_visible(False)
ax.set_title("Estacionalidad: dos picos de lluvia y casos que la siguen con rezago")
h1, l1 = ax.get_legend_handles_labels()
h2, l2 = ax2.get_legend_handles_labels()
ax.legend(h1 + h2, l1 + l2, loc="upper left")
fig.savefig(FIG / "pres_estacionalidad.png")
plt.close(fig)

# casos anuales
fig, ax = plt.subplots(figsize=(8, 3.8))
cols = ["#c0392b" if c > 150000 else "#7b3fa0" for c in yr.c]
ax.bar(yr.epi_year, yr.c / 1000, color=cols)
for x, c in zip(yr.epi_year, yr.c, strict=True):
    ax.text(x, c / 1000 + 4, f"{c / 1000:.0f}", ha="center", fontsize=8)
ax.set_ylabel("Miles de casos")
ax.set_title("Casos de dengue notificados por año (210 + 220), 2007-2025")
fig.savefig(FIG / "pres_casos_anuales.png")
plt.close(fig)

# mapa incidencia 2024
inc = con.execute(
    f"SELECT cod_mpio, sum(casos_total)/avg(pob_total)*1e5 inc FROM read_parquet('{B}') WHERE epi_year=2024 GROUP BY 1"
).df()
mun = gpd.read_parquet(ROOT / "data/silver/municipios.parquet").merge(inc, on="cod_mpio", how="left")
fig, ax = plt.subplots(figsize=(6, 7.5))
m = mun[(mun.lon > -80) & (mun.lat < 13)]
m.plot(
    column=m["inc"].clip(lower=1),
    cmap="magma_r",
    norm=LogNorm(vmin=10, vmax=5000),
    ax=ax,
    legend=True,
    legend_kwds={"label": "Casos por 100 000 hab. (escala log)", "shrink": 0.6},
    linewidth=0.05,
    edgecolor="#bbbbbb",
)
ax.set_axis_off()
ax.set_title("Incidencia municipal de dengue, 2024")
fig.savefig(FIG / "pres_mapa_incidencia_2024.png")
plt.close(fig)
out["incidencia_2024_mediana"] = round(float(inc.inc.median()), 1)

# departamentos 2024
dep = con.execute(
    f"SELECT cod_dpto, sum(casos_total) c, sum(casos_total)/ (sum(pob_total)/count(DISTINCT id_tiempo))*1e5 inc FROM read_parquet('{B}') WHERE epi_year=2024 GROUP BY 1 ORDER BY c DESC"
).df()
names = (
    gpd.read_parquet(ROOT / "data/silver/municipios.parquet")
    .drop_duplicates("cod_dpto")
    .set_index("cod_dpto")["departamento"]
    .str.title()
)
dep["dpto"] = dep.cod_dpto.map(names)
out["top_departamentos_2024"] = dep.head(8)[["dpto", "c", "inc"]].round(1).to_dict("records")
top = dep.head(10).iloc[::-1]
fig, ax = plt.subplots(figsize=(8, 4.2))
ax.barh(top.dpto, top.c / 1000, color="#7b3fa0")
for yv, (c, i) in enumerate(zip(top.c, top.inc, strict=True)):
    ax.text(c / 1000 + 0.5, yv, f"{c / 1000:.1f} mil · {i:.0f}/100k", va="center", fontsize=9)
ax.set_xlabel("Miles de casos")
ax.set_title("Departamentos con más casos en 2024 (año récord)")
fig.savefig(FIG / "pres_departamentos_2024.png")
plt.close(fig)

# inventario
inv = {}
for t in ["abt_base", "abt_h1", "abt_h2", "abt_h3", "abt_h4"]:
    inv[t] = int(
        con.execute(
            f"SELECT count(*) FROM read_parquet('{(ROOT / 'data/gold/abt' / t).as_posix()}/*.parquet')"
        ).fetchall()[0][0]
    )
out["filas_abt"] = inv
out["municipios"] = len(mun)
out["semanas"] = int(nat.shape[0])
(ROOT / "data/reports").mkdir(parents=True, exist_ok=True)
(ROOT / "data/reports/cifras_presentacion.json").write_text(
    json.dumps(out, indent=2, ensure_ascii=False, default=str), "utf-8"
)
print(json.dumps(out, indent=1, ensure_ascii=False, default=str)[:2500])
