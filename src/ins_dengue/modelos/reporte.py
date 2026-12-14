"""Ensamble, métricas, diagnósticos, explicabilidad y figuras de una corrida.

python -m ins_dengue.modelos.reporte --corrida <id>     (por defecto la última corrida completa)
Salidas: data/gold/modelos/corridas/<id>/reporte/ (CSV + resumen.json) y docs/figuras/mod_*.png
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

from ins_dengue.modelos.correr import REFERENCIAS, cargar_cfg
from ins_dengue.modelos.metricas import Conformal, cobertura, mape
from ins_dengue.modelos.panel import ETIQUETAS, leer_panel

NOMBRES = {
    "climatologia": "Climatología",
    "persistencia": "Persistencia",
    "glmm_car_rw2": "GLMM (CAR + RW2)",
    "inla": "Bayesiano tipo INLA",
    "gtwr": "GTWR",
    "tsir": "TSIR + espacial",
    "lightgbm": "LightGBM",
    "lightgbm_lonlat": "LightGBM + lon/lat",
    "xgboost": "XGBoost",
    "random_forest": "Random Forest",
    "mlp": "MLP",
    "lstm": "LSTM",
    "pls2": "PLS2 (4 horizontes)",
    "ensamble": "Ensamble (top 3)",
}
GRIS = "#9AA0A6"
PALETA = ["#7B3FA0", "#1F77B4", "#2CA02C", "#D62728", "#FF7F0E", "#17BECF", "#8C564B", "#E377C2", "#BCBD22", "#14213D"]
NIV = {"departamento": "Departamento", "municipio": "Municipio"}


def _estilo():
    plt.rcParams.update(
        {
            "figure.dpi": 150,
            "savefig.dpi": 200,
            "savefig.bbox": "tight",
            "font.size": 10,
            "axes.titlesize": 12,
            "axes.titleweight": "regular",
            "axes.titlelocation": "left",
            "axes.spines.top": False,
            "axes.spines.right": False,
            "legend.frameon": False,
        }
    )


def ultima_corrida(base: Path) -> Path:
    cs = sorted(
        (p for p in (base / "corridas").iterdir() if p.is_dir() and not p.name.startswith("rapida_")),
        key=lambda p: p.name,
    )
    return cs[-1]


def cargar_partes(carpeta: Path, niveles=None) -> tuple[pd.DataFrame, dict]:
    partes, metas = [], {}
    for f in sorted((carpeta / "partes").glob("*.parquet")):
        if niveles and f.stem.split("__")[0] not in niveles:
            continue
        partes.append(pd.read_parquet(f))
        j = f.with_suffix(".json")
        if j.exists():
            metas[f.stem] = json.loads(j.read_text(encoding="utf-8"))
    d = pd.concat(partes, ignore_index=True)
    d["nivel"] = np.where(d.unidad.str.len() <= 2, "departamento", "municipio")
    return d, metas


def ensamble(d: pd.DataFrame, metas: dict, cfg: dict) -> tuple[pd.DataFrame, dict]:
    top_n = int(cfg["ensamble"]["top"])
    out, miembros = [], {}
    keys = ["unidad", "id_obj", "esquema", "zona"]
    for (niv, h), g in d.groupby(["nivel", "h"]):
        cand = []
        for m in g.modelo.unique():
            if m in REFERENCIAS or m == "lightgbm_lonlat":
                continue
            mt = metas.get(f"{niv}__{m}__h{h}", {})
            if np.isfinite(mt.get("mape_ajuste", np.nan)):
                cand.append((mt["mape_ajuste"], m))
        sel = [m for _, m in sorted(cand)[:top_n]]
        if not sel:
            continue
        miembros[f"{niv}_h{h}"] = sel
        gg = g[g.modelo.isin(sel)]
        med = gg.groupby(keys, as_index=False).agg(
            yhat=("yhat", "median"),
            n=("modelo", "nunique"),
            **{c: (c, "first") for c in ["id_origen", "anio", "semana", "h", "y", "casos", "pob"]},
        )
        med = med[med.n == len(sel)].drop(columns="n")
        aj = med[med.esquema == "ajuste"]
        conf = Conformal(cfg["intervalos"]["niveles"], int(cfg["intervalos"]["tramos"])).ajustar(
            aj.y.to_numpy(), aj.yhat.to_numpy()
        )
        it = conf.intervalos(med.yhat.to_numpy())
        for c in it.columns:
            med[c] = it[c].to_numpy()
        med["modelo"], med["nivel"] = "ensamble", niv
        out.append(med)
    return pd.concat([d, *out], ignore_index=True), miembros


def tabla_metricas(d: pd.DataFrame) -> pd.DataFrame:
    filas = []
    for (niv, m, h, esq), g in d[d.esquema.isin(["ajuste", "origen", "llto"])].groupby(
        ["nivel", "modelo", "h", "esquema"]
    ):
        v, n = mape(g.y.to_numpy(), g.yhat.to_numpy(), g.casos.to_numpy())
        f = {"nivel": niv, "modelo": m, "h": h, "esquema": esq, "anio": "todos", "mape": v, "n": n}
        if "lo80" in g:
            f["cob80"] = cobertura(g.y.to_numpy(), g.lo80.to_numpy(), g.hi80.to_numpy(), g.casos.to_numpy())
            f["cob95"] = cobertura(g.y.to_numpy(), g.lo95.to_numpy(), g.hi95.to_numpy(), g.casos.to_numpy())
        filas.append(f)
        if esq != "ajuste":
            for a, ga in g.groupby("anio"):
                v, n = mape(ga.y.to_numpy(), ga.yhat.to_numpy(), ga.casos.to_numpy())
                filas.append({"nivel": niv, "modelo": m, "h": h, "esquema": esq, "anio": str(a), "mape": v, "n": n})
    t = pd.DataFrame(filas)
    p = t[(t.modelo == "persistencia")][["nivel", "h", "esquema", "anio", "mape"]].rename(columns={"mape": "mape_pers"})
    t = t.merge(p, on=["nivel", "h", "esquema", "anio"], how="left")
    t["mejora_vs_persistencia_pct"] = (1 - t.mape / t.mape_pers) * 100
    return t


def diagnosticos(d: pd.DataFrame, paneles: dict) -> pd.DataFrame:
    """Moran (residuo medio por unidad, 199 permutaciones) y Ljung-Box (6 rezagos) en el origen expansivo, h = 1."""
    rng = np.random.default_rng(2026)
    filas = []
    for (niv, m), g in d[(d.esquema == "origen") & (d.h == 1)].groupby(["nivel", "modelo"]):
        p = paneles[niv]
        g = g.assign(r=np.log1p(g.y) - np.log1p(g.yhat.clip(lower=0)))
        e = g.groupby("unidad").r.mean()
        uni = [u for u in p.unidades.unidad if u in e.index]
        ix = {u: i for i, u in enumerate(uni)}
        W = np.zeros((len(uni), len(uni)))
        for u in uni:
            for v in p.vecinos.get(u, []):
                if v in ix:
                    W[ix[u], ix[v]] = 1
        rs = W.sum(1, keepdims=True)
        W = np.divide(W, rs, out=np.zeros_like(W), where=rs > 0)
        x = e.reindex(uni).to_numpy()
        x = x - x.mean()

        def moran(v):
            return len(v) / W.sum() * (v @ W @ v) / (v @ v)

        I0 = moran(x)
        perm = np.array([moran(rng.permutation(x)) for _ in range(199)])
        pm = (1 + np.sum(perm >= I0)) / 200
        qs, ps = [], []
        for _, gu in g.sort_values("id_obj").groupby("unidad"):
            r = gu.r.to_numpy()
            if len(r) < 20 or np.std(r) == 0:
                continue
            r = r - r.mean()
            n = len(r)
            ac = [np.sum(r[k:] * r[:-k]) / np.sum(r * r) for k in range(1, 7)]
            q = n * (n + 2) * np.sum([a**2 / (n - k) for k, a in enumerate(ac, start=1)])
            qs.append(q)
            ps.append(stats.chi2.sf(q, 6))
        filas.append(
            {
                "nivel": niv,
                "modelo": m,
                "moran_I": I0,
                "moran_p": pm,
                "ljungbox_Q_mediana": float(np.median(qs)) if qs else np.nan,
                "pct_unidades_lb_p05": float(np.mean(np.array(ps) < 0.05) * 100) if ps else np.nan,
            }
        )
    return pd.DataFrame(filas)


# ------------------------------------------------------------------ figuras
def _orden_modelos(t, niv, h=1):
    s = t[(t.nivel == niv) & (t.esquema == "origen") & (t.anio == "todos") & (t.h == h)].sort_values("mape")
    return [m for m in s.modelo if m != "lightgbm_lonlat"]


def fig_mape_horizonte(t, niv, ruta):
    s = t[(t.nivel == niv) & (t.esquema == "origen") & (t.anio == "todos") & (t.modelo != "lightgbm_lonlat")]
    orden = _orden_modelos(t, niv)
    fig, ax = plt.subplots(figsize=(8.5, 4.6))
    k = 0
    for m in orden:
        g = s[s.modelo == m].sort_values("h")
        ref = m in REFERENCIAS
        c = GRIS if ref else ("#14213D" if m == "ensamble" else PALETA[k % len(PALETA)])
        k += 0 if ref else 1
        ax.plot(g.h, g.mape, marker="o", color=c, lw=2.4 if m == "ensamble" else 1.5, ls="--" if ref else "-")
        ax.text(g.h.max() + 0.08, g.mape.iloc[-1], NOMBRES.get(m, m), va="center", fontsize=8, color=c)
    ax.set_xticks([1, 2, 3, 4])
    ax.set_xlabel("horizonte (semanas)")
    ax.set_ylabel("MAPE (%) en prueba 2022–2025")
    ax.set_xlim(0.8, 5.2)
    ax.set_title(f"{NIV[niv]}: MAPE de la tasa EB por horizonte (referencias en gris)")
    fig.savefig(ruta)
    plt.close(fig)


def fig_rango(t, ruta):
    s = t[(t.esquema == "origen") & (t.anio != "todos") & (t.modelo != "lightgbm_lonlat")].copy()
    s["rango"] = s.groupby(["nivel", "h", "anio"]).mape.rank()
    r = s.groupby(["nivel", "modelo"]).rango.mean().unstack(0)
    r = r.sort_values(r.columns[0])
    fig, ax = plt.subplots(figsize=(8, 4.8))
    y = np.arange(len(r))
    for j, niv in enumerate(r.columns):
        ax.barh(y + (j - 0.5) * 0.38, r[niv], height=0.36, color=["#7B3FA0", "#14213D"][j], label=NIV[niv])
    ax.set_yticks(y, [NOMBRES.get(m, m) for m in r.index])
    ax.invert_yaxis()
    ax.set_xlabel("puesto promedio en 4 horizontes × 4 años (1 = mejor)")
    ax.legend(loc="lower right")
    ax.set_title("Puesto promedio de cada modelo")
    fig.savefig(ruta)
    plt.close(fig)


def fig_por_anio(t, niv, ruta):
    s = t[
        (t.nivel == niv) & (t.esquema == "origen") & (t.anio != "todos") & (t.h == 1) & (t.modelo != "lightgbm_lonlat")
    ]
    orden = _orden_modelos(t, niv)
    fig, ax = plt.subplots(figsize=(8.5, 4.4))
    anios = sorted(s.anio.unique())
    k = 0
    for m in orden:
        g = s[s.modelo == m].set_index("anio").reindex(anios)
        ref = m in REFERENCIAS
        c = GRIS if ref else ("#14213D" if m == "ensamble" else PALETA[k % len(PALETA)])
        k += 0 if ref else 1
        ax.plot(anios, g.mape, marker="o", color=c, ls="--" if ref else "-", lw=2.4 if m == "ensamble" else 1.4)
        ax.text(len(anios) - 1 + 0.08, g.mape.iloc[-1], NOMBRES.get(m, m), fontsize=8, color=c, va="center")
    ax.set_ylabel("MAPE (%) h = 1")
    ax.set_xlim(-0.2, len(anios) - 0.1 + 1.2)
    ax.set_title(f"{NIV[niv]}: el error cambia con el año (2024 fue epidémico)")
    fig.savefig(ruta)
    plt.close(fig)


def _geo(raiz: Path, niv: str):
    import geopandas as gpd

    g = gpd.read_parquet(raiz / "data" / "silver" / "municipios.parquet")
    g["geometry"] = g.geometry.simplify(0.01)
    if niv == "departamento":
        g = g.dissolve("cod_dpto", as_index=False)
        g["unidad"] = g["cod_dpto"]
    else:
        g["unidad"] = g["cod_mpio"]
    return g


def fig_mapas_mejor(d, raiz, niv, ruta_err, ruta_mod, h=1):
    s = d[(d.nivel == niv) & (d.esquema == "origen") & (d.h == h) & (d.modelo != "lightgbm_lonlat")]
    s = s[(s.casos >= 1)]
    s = s.assign(ape=np.abs(s.y - s.yhat) / s.y * 100)
    por = s.groupby(["unidad", "modelo"]).ape.mean().reset_index()
    mejor = por.loc[por.groupby("unidad").ape.idxmin()]
    g = _geo(raiz, niv).merge(mejor, on="unidad", how="left")
    if ruta_err:
        fig, ax = plt.subplots(figsize=(6, 7))
        g.plot(
            column=g.ape.clip(upper=150),
            cmap="magma_r",
            legend=True,
            ax=ax,
            missing_kwds={"color": "#EEE"},
            legend_kwds={"label": "MAPE (%) del mejor modelo", "shrink": 0.6},
        )
        ax.set_axis_off()
        ax.set_title(f"{NIV[niv]}: dónde se pronostica mejor (h = {h})")
        fig.savefig(ruta_err)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(6, 7))
    mods = sorted(mejor.modelo.unique())
    cmap = {m: (GRIS if m in REFERENCIAS else PALETA[i % len(PALETA)]) for i, m in enumerate(mods)}
    g.plot(
        color=[cmap.get(m, "#EEE") if isinstance(m, str) else "#EEE" for m in g.modelo],
        ax=ax,
        lw=0.1,
        edgecolor="white",
    )
    for m in mods:
        ax.scatter([], [], color=cmap[m], label=f"{NOMBRES.get(m, m)} ({(mejor.modelo == m).sum()})", s=40)
    ax.legend(loc="lower left", fontsize=7)
    ax.set_axis_off()
    ax.set_title(f"{NIV[niv]}: mejor modelo por unidad (h = {h})")
    fig.savefig(ruta_mod)
    plt.close(fig)
    return mejor.modelo.value_counts().to_dict()


def fig_obs_pred(d, paneles, ruta, h=1, top=6):
    s = d[(d.nivel == "departamento") & (d.modelo == "ensamble") & (d.esquema == "origen") & (d.h == h)]
    tot = s.groupby("unidad").casos.sum().sort_values(ascending=False).index[:top]
    nom = dict(zip(paneles["departamento"].unidades.unidad, paneles["departamento"].unidades.nombre, strict=True))
    fig, axs = plt.subplots(3, 2, figsize=(11, 8), sharex=True)
    for ax, u in zip(axs.flat, tot, strict=False):
        g = s[s.unidad == u].sort_values("id_obj")
        ax.fill_between(g.id_obj, g.lo95, g.hi95, color="#7B3FA0", alpha=0.15, lw=0)
        ax.fill_between(g.id_obj, g.lo80, g.hi80, color="#7B3FA0", alpha=0.3, lw=0)
        ax.plot(g.id_obj, g.y, color="#14213D", lw=1.2, label="observada")
        ax.plot(g.id_obj, g.yhat, color="#7B3FA0", lw=1.2, label="ensamble")
        ax.set_title(str(nom.get(u, u)).title(), fontsize=10)
        ax.set_ylabel("tasa EB /100 000")
    ids = sorted(s.id_obj.unique())
    anios = s.drop_duplicates("id_obj").set_index("id_obj").anio
    marcas = [i for i in ids if anios[i] != anios.get(i - 1, None)]
    for ax in axs[-1]:
        ax.set_xticks(marcas, [str(anios[i]) for i in marcas])
    axs[0, 0].legend(loc="upper left", fontsize=8)
    fig.suptitle(
        "Observado y pronosticado (h = 1) en los departamentos con más casos, con intervalos del 80 % y 95 %",
        x=0.01,
        ha="left",
    )
    fig.tight_layout()
    fig.savefig(ruta)
    plt.close(fig)


def fig_importancia(carpeta, niv, ruta, h=1):
    filas = []
    for m in ("lightgbm", "xgboost", "random_forest", "mlp", "lstm"):
        f = carpeta / "explicar" / f"{niv}__{m}__h{h}__permutacion.parquet"
        if f.exists():
            x = pd.read_parquet(f)
            x["modelo"] = m
            filas.append(x)
    if not filas:
        return None
    x = pd.concat(filas)
    x["etq"] = x.variable.map(lambda v: ETIQUETAS.get(v, v.replace("canal:", "canal ")))
    top = x.groupby("etq").aumento_mape.mean().sort_values(ascending=False).head(14).index[::-1]
    fig, ax = plt.subplots(figsize=(8, 5.2))
    mods = list(x.modelo.unique())
    y = np.arange(len(top))
    hgt = 0.8 / len(mods)
    for j, m in enumerate(mods):
        g = x[x.modelo == m].set_index("etq").reindex(top)
        ax.barh(y + j * hgt - 0.4 + hgt / 2, g.aumento_mape, height=hgt, color=PALETA[j], label=NOMBRES[m])
    ax.set_yticks(y, top)
    ax.set_xlabel("aumento del MAPE al permutar (puntos porcentuales, prueba 2025)")
    ax.legend(fontsize=8, loc="lower right")
    ax.set_title(f"{NIV[niv]}: importancia por permutación (h = {h})")
    fig.savefig(ruta)
    plt.close(fig)
    return x


def fig_shap(carpeta, niv, ruta, h=1):
    filas = []
    for m in ("lightgbm", "xgboost", "random_forest"):
        f = carpeta / "explicar" / f"{niv}__{m}__h{h}__shap.parquet"
        if f.exists():
            x = pd.read_parquet(f)
            x["modelo"] = m
            x["rel"] = x.shap_medio_abs / x.shap_medio_abs.sum()
            filas.append(x)
    if not filas:
        return
    x = pd.concat(filas)
    x["etq"] = x.variable.map(lambda v: ETIQUETAS.get(v, v))
    top = x.groupby("etq").rel.mean().sort_values(ascending=False).head(14).index[::-1]
    fig, ax = plt.subplots(figsize=(8, 5.2))
    y = np.arange(len(top))
    mods = list(x.modelo.unique())
    hgt = 0.8 / len(mods)
    for j, m in enumerate(mods):
        g = x[x.modelo == m].set_index("etq").reindex(top)
        ax.barh(y + j * hgt - 0.4 + hgt / 2, g.rel * 100, height=hgt, color=PALETA[j], label=NOMBRES[m])
    ax.set_yticks(y, top)
    ax.set_xlabel("participación en |SHAP| medio (%)")
    ax.legend(fontsize=8, loc="lower right")
    ax.set_title(f"{NIV[niv]}: SHAP de los modelos de árboles (h = {h}, 2025)")
    fig.savefig(ruta)
    plt.close(fig)


def coeficientes(carpeta, niv, modelo, h=1):
    f = carpeta / "explicar" / f"{niv}__{modelo}__h{h}__coeficientes.parquet"
    return pd.read_parquet(f) if f.exists() else None


def fig_coef(carpeta, niv, ruta, h=1):
    fig, ax = plt.subplots(figsize=(8, 6))
    ok = False
    for j, (m, c) in enumerate([("glmm_car_rw2", "#7B3FA0"), ("inla", "#14213D")]):
        t = coeficientes(carpeta, niv, m, h)
        if t is None:
            continue
        ok = True
        y = np.arange(len(t)) + (j - 0.5) * 0.3
        ax.errorbar(
            t.razon, y, xerr=[t.razon - t.ic_lo, t.ic_hi - t.razon], fmt="o", color=c, ms=4, capsize=2, label=NOMBRES[m]
        )
        etq = [ETIQUETAS.get(v, v) for v in t.variable]
    if not ok:
        plt.close(fig)
        return
    ax.axvline(1, color=GRIS, lw=1)
    ax.set_yticks(np.arange(len(etq)), etq)
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_xlabel("razón multiplicativa sobre (1 + tasa EB) por 1 DE, IC 95 %")
    ax.legend(loc="lower right", fontsize=8)
    ax.set_title(f"{NIV[niv]}: GLMM y tipo INLA (h = {h})")
    fig.savefig(ruta)
    plt.close(fig)


def fig_gtwr_car(carpeta, raiz, ruta, h=1):
    b = carpeta / "explicar" / f"municipio__gtwr__h{h}__beta_local.parquet"
    u = carpeta / "explicar" / f"municipio__glmm_car_rw2__h{h}__riesgo_basal.parquet"
    if not (b.exists() and u.exists()):
        return
    g = _geo(raiz, "municipio")
    bl = pd.read_parquet(b)
    ub = pd.read_parquet(u)
    fig, axs = plt.subplots(1, 3, figsize=(14, 6))
    gg = g.merge(ub, on="unidad", how="left")
    gg.plot(
        column="u", cmap="RdBu_r", ax=axs[0], legend=True, legend_kwds={"shrink": 0.5}, missing_kwds={"color": "#EEE"}
    )
    axs[0].set_title("Riesgo basal u_i (CAR de Leroux)")
    for ax, v in zip(axs[1:], ["temp_media_8s", "precip_acum_8s"], strict=True):
        gg = g.merge(bl[["unidad", v]], on="unidad", how="left")
        lim = np.nanquantile(np.abs(gg[v]), 0.95)
        gg.plot(
            column=v,
            cmap="RdBu_r",
            vmin=-lim,
            vmax=lim,
            ax=ax,
            legend=True,
            legend_kwds={"shrink": 0.5},
            missing_kwds={"color": "#EEE"},
        )
        ax.set_title(f"GTWR: efecto local de {ETIQUETAS[v]}")
    for ax in axs:
        ax.set_axis_off()
    fig.savefig(ruta)
    plt.close(fig)


def fig_pronostico(d, raiz, paneles, ruta_mapa, ruta_dpto):
    s = d[(d.modelo == "ensamble") & (d.esquema == "pronostico")]
    m = s[s.nivel == "municipio"]
    if not m.empty:
        g = _geo(raiz, "municipio")
        fig, axs = plt.subplots(1, 4, figsize=(16, 5.5))
        vmax = np.nanquantile(m.yhat, 0.98)
        for ax, h in zip(axs, [1, 2, 3, 4], strict=True):
            gg = g.merge(m[m.h == h][["unidad", "yhat"]], on="unidad", how="left")
            gg.plot(
                column="yhat",
                cmap="YlOrRd",
                vmin=0,
                vmax=vmax,
                ax=ax,
                legend=h == 4,
                legend_kwds={"label": "tasa EB /100 000", "shrink": 0.6},
                missing_kwds={"color": "#EEE"},
            )
            ax.set_title(f"2026-S0{h}")
            ax.set_axis_off()
        fig.suptitle("Pronóstico municipal de la tasa EB (ensamble), semanas 1 a 4 de 2026", x=0.01, ha="left")
        fig.savefig(ruta_mapa)
        plt.close(fig)
    dp = s[s.nivel == "departamento"].copy()
    nom = dict(zip(paneles["departamento"].unidades.unidad, paneles["departamento"].unidades.nombre, strict=True))
    dp["departamento"] = dp.unidad.map(nom).str.title()
    top = dp[dp.h == 1].sort_values("yhat", ascending=False).departamento.head(15)
    fig, ax = plt.subplots(figsize=(9, 5.5))
    for j, h in enumerate([1, 2, 3, 4]):
        g = dp[dp.h == h].set_index("departamento").reindex(top)
        y = np.arange(len(top)) + (j - 1.5) * 0.2
        ax.errorbar(
            g.yhat, y, xerr=[g.yhat - g.lo95, g.hi95 - g.yhat], fmt="o", ms=3, lw=0.8, color=PALETA[j], label=f"S0{h}"
        )
    ax.set_yticks(np.arange(len(top)), top)
    ax.invert_yaxis()
    ax.set_xlabel("tasa EB pronosticada por 100 000 (IC 95 %)")
    ax.legend(title="2026", fontsize=8)
    ax.set_title("Pronóstico departamental con intervalos")
    fig.savefig(ruta_dpto)
    plt.close(fig)
    dp["casos_esperados"] = dp.yhat * dp.pob / 1e5
    for c in ("lo80", "hi80", "lo95", "hi95"):
        dp[f"casos_{c}"] = dp[c] * dp.pob / 1e5
    return dp


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--raiz", default=".")
    ap.add_argument("--corrida", default=None)
    ap.add_argument("--niveles", default=None)
    a = ap.parse_args(argv)
    raiz = Path(a.raiz).resolve()
    base = raiz / "data" / "gold" / "modelos"
    carpeta = base / "corridas" / a.corrida if a.corrida else ultima_corrida(base)
    cfg, _ = cargar_cfg(raiz)
    _estilo()
    out = carpeta / "reporte"
    out.mkdir(exist_ok=True)
    fig = raiz / "docs" / "figuras"
    d, metas = cargar_partes(carpeta, a.niveles.split(",") if a.niveles else None)
    d, miembros = ensamble(d, metas, cfg)
    paneles = {n: leer_panel(base / "panel", n) for n in d.nivel.unique()}
    t = tabla_metricas(d)
    t.to_csv(out / "metricas.csv", index=False)
    dg = diagnosticos(d, paneles)
    dg.to_csv(out / "diagnosticos.csv", index=False)
    res = {"corrida": carpeta.name, "miembros_ensamble": miembros, "niveles": {}}
    for niv in d.nivel.unique():
        fig_mape_horizonte(t, niv, fig / f"mod_mape_horizonte_{niv}.png")
        fig_por_anio(t, niv, fig / f"mod_mape_anio_{niv}.png")
        reparto1 = fig_mapas_mejor(
            d, raiz, niv, fig / f"mod_mapa_error_{niv}.png", fig / f"mod_mapa_mejor_{niv}_h1.png", 1
        )
        reparto4 = fig_mapas_mejor(d, raiz, niv, None, fig / f"mod_mapa_mejor_{niv}_h4.png", 4)
        fig_importancia(carpeta, niv, fig / f"mod_permutacion_{niv}.png")
        fig_shap(carpeta, niv, fig / f"mod_shap_{niv}.png")
        fig_coef(carpeta, niv, fig / f"mod_coeficientes_{niv}.png")
        s = t[(t.nivel == niv) & (t.esquema == "origen") & (t.anio == "todos")]
        piv = s.pivot_table(index="modelo", columns="h", values="mape").sort_values(1)
        piv.to_csv(out / f"mape_{niv}.csv")
        ll = t[(t.nivel == niv) & (t.esquema == "llto") & (t.anio == "todos") & (t.h == 1)].set_index("modelo").mape
        cob = s[s.h == 1].set_index("modelo")[["cob80", "cob95"]] if "cob80" in s else None
        res["niveles"][niv] = {
            "mape_origen": {m: {int(h): float(v) for h, v in r.items()} for m, r in piv.iterrows()},
            "mape_llto_h1": ll.to_dict(),
            "mejor_h1": piv.index[0],
            "mejora_vs_persistencia_h1": float(
                s[(s.h == 1) & (s.modelo == piv.index[0])].mejora_vs_persistencia_pct.iloc[0]
            ),
            "reparto_mejor_h1": reparto1,
            "reparto_mejor_h4": reparto4,
            "cobertura_h1": cob.to_dict("index") if cob is not None else {},
        }
        for m in ("glmm_car_rw2", "inla", "tsir"):
            c = coeficientes(carpeta, niv, m)
            if c is not None:
                c.to_csv(out / f"coeficientes_{niv}_{m}.csv", index=False)
    fig_rango(t, fig / "mod_rango_promedio.png")
    if "departamento" in paneles:
        fig_obs_pred(d, paneles, fig / "mod_observado_pronosticado.png")
        dp = fig_pronostico(d, raiz, paneles, fig / "mod_pronostico_mapa.png", fig / "mod_pronostico_dpto.png")
        dp.to_csv(out / "pronostico_departamento_2026.csv", index=False)
        res["pronostico_top_s01"] = (
            dp[dp.h == 1]
            .sort_values("yhat", ascending=False)
            .head(15)[
                ["departamento", "yhat", "lo80", "hi80", "lo95", "hi95", "casos_esperados", "casos_lo95", "casos_hi95"]
            ]
            .round(2)
            .to_dict("records")
        )
    fig_gtwr_car(carpeta, raiz, fig / "mod_gtwr_car.png")
    pm = d[(d.modelo == "ensamble") & (d.esquema == "pronostico") & (d.nivel == "municipio")]
    if not pm.empty:
        pm.assign(casos_esperados=pm.yhat * pm.pob / 1e5).to_csv(out / "pronostico_municipio_2026.csv", index=False)
    res["diagnosticos"] = dg.round(3).to_dict("records")
    (out / "resumen.json").write_text(json.dumps(res, indent=1, default=float, ensure_ascii=False), encoding="utf-8")
    print(
        json.dumps({k: v for k, v in res.items() if k != "diagnosticos"}, indent=1, default=float, ensure_ascii=False)[
            :4000
        ]
    )


if __name__ == "__main__":
    main()
