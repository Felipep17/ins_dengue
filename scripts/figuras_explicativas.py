"""Figuras explicativas: series semanales con fases ENSO, cómo se arma una fila del ABT y head de abt_h1 (Cali, El Niño 2024 y La Niña 2022).

Uso: python scripts/figuras_explicativas.py  (desde la raíz del proyecto) -> docs/figuras/expl_*.png
"""

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

plt.rcParams.update(
    {
        "font.size": 10,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.titlelocation": "left",
        "savefig.bbox": "tight",
        "savefig.dpi": 170,
    }
)
c = duckdb.connect()
b = "read_parquet('data/gold/abt/abt_base/*.parquet')"
nac = c.sql(f"""select id_tiempo, min(week_start) w, sum(casos_total) casos, sum(pob_total) pob,
 sum(temp_media_c*pob_total)/sum(pob_total) temp, sum(precip_acum_8s*pob_total)/sum(pob_total) lluvia8,
 sum(hr_min_pct*pob_total)/sum(pob_total) hr, any_value(oni) oni, any_value(nino34_ssta) n34, any_value(enso_estado) enso
 from {b} group by 1 order by 1""").df()
nac["tasa"] = nac.casos / nac.pob * 1e5
fig, ax = plt.subplots(4, 1, figsize=(17, 8.6), sharex=True)


def sombra(a):
    for est, col in (("nino", "#D62728"), ("nina", "#1F77B4")):
        m = (nac.enso == est).to_numpy()
        w = nac.w.to_numpy()
        i = 0
        while i < len(m):
            if m[i]:
                j = i
                while j + 1 < len(m) and m[j + 1]:
                    j += 1
                a.axvspan(w[i], w[j], color=col, alpha=0.10, lw=0)
                i = j + 1
            else:
                i += 1


ser = [
    ("tasa", "Tasa nacional de dengue (casos por 100 000 / semana)", "#14213D"),
    ("oni", "ONI (°C): > 0,5 El Niño, < −0,5 La Niña", "#444444"),
    ("temp", "Temperatura media semanal ponderada por población (°C)", "#C85A12"),
    ("lluvia8", "Lluvia acumulada 8 semanas ponderada por población (mm)", "#1F77B4"),
]
for a, (col, tit, cc) in zip(ax, ser, strict=False):
    sombra(a)
    a.plot(nac.w, nac[col], color=cc, lw=1.1)
    a.set_title(tit, fontsize=10)
    if col == "oni":
        a.axhline(0.5, color="#D62728", lw=0.7, ls="--")
        a.axhline(-0.5, color="#1F77B4", lw=0.7, ls="--")
ax[0].legend(
    handles=[Patch(color="#D62728", alpha=0.3, label="El Niño"), Patch(color="#1F77B4", alpha=0.3, label="La Niña")],
    loc="upper left",
    frameon=False,
)
fig.suptitle(
    "Series semanales 2007-2025: casos de dengue, ENSO y clima (fondo rojo = El Niño, azul = La Niña)",
    x=0.01,
    ha="left",
    fontsize=12,
)
fig.tight_layout()
fig.savefig("docs/figuras/expl_series_enso.png")
plt.close(fig)

# Cómo se arma una fila: Cali, origen 2024-S09 (El Niño)
cali = c.sql(
    f"select id_tiempo, week_start w, epi_year, epi_week, tasa_eb_global_100k y from {b} where cod_mpio='76001' and epi_year=2024 and epi_week between 1 and 16 order by 1"
).df()
o = cali[cali.epi_week == 9].id_tiempo.iloc[0]
fig, a = plt.subplots(figsize=(11, 3.8))
a.plot(cali.id_tiempo, cali.y, color="#9AA0A6", lw=1.2, marker="o", ms=3)
pr = cali[(cali.id_tiempo <= o) & (cali.id_tiempo >= o - 3)]
a.scatter(pr.id_tiempo, pr.y, s=90, color="#7B3FA0", zorder=3, label="predictores: O−3 … O (sufijos _o3 … _o0)")
ob = cali[(cali.id_tiempo > o) & (cali.id_tiempo <= o + 4)]
a.scatter(
    ob.id_tiempo, ob.y, s=90, color="#C85A12", marker="s", zorder=3, label="objetivos: T = O+1 … O+4 (abt_h1 … abt_h4)"
)
for _, r in pr.iterrows():
    a.annotate(
        f"O{int(r.id_tiempo - o):+d}".replace("+0", ""),
        (r.id_tiempo, r.y),
        textcoords="offset points",
        xytext=(0, 10),
        ha="center",
        fontsize=9,
        color="#7B3FA0",
    )
for _, r in ob.iterrows():
    a.annotate(
        f"h={int(r.id_tiempo - o)}",
        (r.id_tiempo, r.y),
        textcoords="offset points",
        xytext=(0, -18),
        ha="center",
        fontsize=9,
        color="#C85A12",
    )
a.axvline(o, color="#7B3FA0", lw=1, ls="--")
a.text(o + 0.1, a.get_ylim()[1] * 0.98, "origen O = 2024-S09", color="#7B3FA0", fontsize=9, va="top")
a.set_xticks(cali.id_tiempo, [f"S{w:02d}" for w in cali.epi_week], fontsize=8)
a.set_ylabel("tasa EB /100 000")
a.set_title(
    "Cali, 2024 (El Niño): una fila de abt_h{h} usa lo observado hasta O y predice la semana O + h", fontsize=11
)
a.legend(loc="lower left", frameon=False, fontsize=9)
fig.savefig("docs/figuras/expl_fila_abt.png")
plt.close(fig)

cols = "cod_mpio, epi_year, epi_week, id_tiempo_origen, id_tiempo, casos_total, tasa_eb_global_100k, tasa_eb_global_100k_o0, tasa_eb_global_100k_o1, tasa_eb_global_100k_o2, tasa_eb_global_100k_o3, temp_media_8s_o0, precip_acum_8s_o0, hr_min_8s_o0, nino34_ssta_12s_o0, oni_o0, enso_estado_o0"
for nom, (a_, w1, w2) in {"nino": (2024, 9, 12), "nina": (2022, 9, 12)}.items():
    d = c.sql(
        f"select {cols} from read_parquet('data/gold/abt/abt_h1/*.parquet') where cod_mpio='76001' and epi_year={a_} and epi_week between {w1} and {w2} order by epi_week"
    ).df()
    d.to_csv(f"data/reports/head_abt_h1_{nom}.csv", index=False)
    print(nom)
    print(d.round(2).to_string())
nac.to_csv("data/reports/series_nacionales_enso.csv", index=False)
print(nac.groupby("enso")[["tasa", "temp", "lluvia8", "hr"]].mean().round(2))
