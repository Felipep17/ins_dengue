"""Orquestador: preparar paneles, correr cada (nivel, modelo, horizonte) y guardar partes versionadas.

Protocolo idéntico para todos los modelos:
1. Ajuste: Optuna (TPE, semilla) entrena ≤ 2020 y minimiza el MAPE de 2021 (el tipo INLA maximiza la verosimilitud
   marginal del entrenamiento). Con el mejor θ se guardan las predicciones de 2021: alimentan los intervalos
   conformales y el ranking del ensamble.
2. Origen expansivo: cada año Y de 2022 a 2025 se pronostica con un modelo entrenado con los años < Y.
3. LLTO: 5 zonas × 4 años; se excluyen del entrenamiento la zona y el año evaluados.
4. Pronóstico 2026-S01…S04: modelo entrenado con 2007-2025, origen en la última semana de 2025.

Uso (Windows o Linux):  python -m ins_dengue.modelos.correr [--niveles departamento] [--modelos lightgbm,gtwr]
                         [--horizontes 1,2] [--rapido] [--trabajadores 4]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import platform
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from ins_dengue.modelos.base import Contexto
from ins_dengue.modelos.metricas import Conformal, mape

log = logging.getLogger("ins_dengue.modelos")

REFERENCIAS = ("climatologia", "persistencia")
ORDEN = [
    "climatologia",
    "persistencia",
    "glmm_car_rw2",
    "inla",
    "gtwr",
    "tsir",
    "lightgbm",
    "xgboost",
    "random_forest",
    "mlp",
    "lstm",
    "lightgbm_lonlat",
    "pls2",
]
PESADOS = {"lstm": 4, "mlp": 3, "random_forest": 2, "xgboost": 2, "lightgbm": 2, "lightgbm_lonlat": 2}


# ------------------------------------------------------------------ referencias
class Climatologia:
    nombre, familia, ajusta_con_optuna, criterio = "climatologia", "Referencia", False, "mape"

    def __init__(self, ctx):
        self.ctx = ctx

    def ajustar(self, tr, params, val=None):
        b = self.ctx.panel.base
        unidades = set(tr.unidad.unique())
        anios = set(tr.anio.unique())
        b = b[b.epi_year.isin(anios) & b.unidad.isin(unidades)]
        z = np.log1p(b.y)
        sem = np.minimum(b.epi_week, 52)
        g = pd.DataFrame({"unidad": b.unidad, "sem": sem, "z": z})
        partes = []
        for d in (-1, 0, 1):  # misma semana ±1 (circular)
            partes.append(g.assign(sem=((g["sem"] - 1 + d) % 52) + 1))
        gg = pd.concat(partes)
        self.tab = gg.groupby(["unidad", "sem"])["z"].mean()
        self.nac = gg.groupby("sem")["z"].mean()
        return self

    def predecir(self, df):
        sem = np.minimum(df["semana"].to_numpy(), 52)
        idx = pd.MultiIndex.from_arrays([df["unidad"].to_numpy(), sem])
        z = self.tab.reindex(idx).to_numpy()
        fb = self.nac.reindex(sem).to_numpy()
        return np.expm1(np.where(np.isfinite(z), z, fb))

    def intervalos(self, df):
        return None

    def explicar(self):
        return {}


class Persistencia(Climatologia):
    nombre = "persistencia"

    def ajustar(self, tr, params, val=None):
        return self

    def predecir(self, df):
        return df["y_o0"].to_numpy(dtype=float)


def registro():
    from ins_dengue.modelos import estadisticos as e
    from ins_dengue.modelos import ml

    return {
        "climatologia": Climatologia,
        "persistencia": Persistencia,
        "glmm_car_rw2": e.GLMM,
        "inla": e.TipoINLA,
        "gtwr": e.GTWR,
        "tsir": e.TSIR,
        "lightgbm": ml.LightGBM,
        "lightgbm_lonlat": ml.LightGBMLonLat,
        "xgboost": ml.XGBoost,
        "random_forest": ml.RandomForest,
        "mlp": ml.MLP,
        "lstm": ml.LSTM,
        "pls2": ml.PLS2,
    }


# ------------------------------------------------------------------ utilidades
def cargar_cfg(raiz: Path) -> tuple[dict, str]:
    txt = (raiz / "config" / "modelos.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(txt), hashlib.sha256(txt.encode()).hexdigest()[:12]


def _rapido(cfg: dict) -> dict:
    """Corrida de humo: pocos ensayos y épocas (solo para depurar)."""
    cfg = json.loads(json.dumps(cfg))
    for m in cfg["modelos"].values():
        for k, v in {"trials": 2, "epocas_max": 2, "rondas_max": 60, "arboles": 20, "muestras": 50}.items():
            if k in m:
                m[k] = v
    cfg["validacion"]["origen_expansivo"] = [2025]
    cfg["validacion"]["llto"]["anios"] = [2025]
    cfg["optuna_submuestra_municipio"] = 60000
    cfg["modelos"]["lstm"]["submuestra_municipio"] = 30000
    return cfg


def _parte(carpeta: Path, nivel: str, modelo: str, h: int) -> Path:
    return carpeta / "partes" / f"{nivel}__{modelo}__h{h}.parquet"


def _filas(df: pd.DataFrame, yhat: np.ndarray, esquema: str, modelo: str, intervalos=None) -> pd.DataFrame:
    out = df[["unidad", "id_origen", "id_obj", "anio", "semana", "h", "zona", "y", "casos", "pob"]].copy()
    out["yhat"] = np.asarray(yhat, float)
    out["esquema"], out["modelo"] = esquema, modelo
    if intervalos is not None:
        for c in intervalos.columns:
            out[c] = intervalos[c].to_numpy()
    return out


# ------------------------------------------------------------------ un trabajo
def correr_trabajo(raiz: str, carpeta: str, nivel: str, modelo: str, h: int, hilos: int, rapido: bool) -> dict:
    import optuna

    from ins_dengue.modelos.panel import leer_panel, tabla_horizonte

    raiz, carpeta = Path(raiz), Path(carpeta)
    destino = _parte(carpeta, nivel, modelo, h)
    if destino.exists():
        return {"trabajo": destino.stem, "estado": "ya estaba"}
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.environ.setdefault("OMP_NUM_THREADS", str(hilos))
    cfg, _ = cargar_cfg(raiz)
    if rapido:
        cfg = _rapido(cfg)
    semilla = int(cfg["semilla"])
    np.random.seed(semilla)
    t0 = time.time()
    pdir = carpeta.parent.parent / "panel"
    panel = leer_panel(pdir, nivel)
    ctx = Contexto(panel=panel, h=h, cfg=cfg, hilos=hilos, semilla=semilla)
    tab = tabla_horizonte(panel, h)
    fut = tabla_horizonte(panel, h, futuro=True)
    M = registro()[modelo]
    val_cfg = cfg["validacion"]
    a_hasta, a_val = val_cfg["ajuste"]["entrena_hasta"], val_cfg["ajuste"]["valida"]
    mcfg = cfg["modelos"].get(modelo, cfg["modelos"].get(modelo.split("_")[0], {}))
    partes, meta = [], {"nivel": nivel, "modelo": modelo, "h": h, "hilos": hilos}

    tr = tab[tab.anio <= a_hasta]
    va = tab[tab.anio == a_val]

    ck = carpeta / "partes" / "_ck" / destino.stem  # puntos de control: cada paso terminado se reanuda
    ck.mkdir(parents=True, exist_ok=True)

    def _paso(nombre: str, fn):
        f = ck / f"{nombre}.parquet"
        if f.exists():
            return pd.read_parquet(f)
        df = fn()
        df.to_parquet(f.with_suffix(".tmp"), index=False)
        os.replace(f.with_suffix(".tmp"), f)
        return df

    # 1) Ajuste de hiperparámetros
    m0 = M(ctx)
    params: dict = {}
    fparams = ck / "params.json"
    if fparams.exists():
        guardado = json.loads(fparams.read_text(encoding="utf-8"))
        params, meta["optuna"] = guardado["params"], guardado.get("optuna", [])
    elif getattr(m0, "ajusta_con_optuna", True):
        trials = int(mcfg.get("trials", 10))
        sub = cfg.get("optuna_submuestra_municipio")
        tr_opt = tr
        if nivel == "municipio" and sub and len(tr) > sub and modelo not in ("glmm_car_rw2", "inla", "gtwr", "tsir"):
            tr_opt = tr.sample(int(sub), random_state=semilla)
        sampler = optuna.samplers.TPESampler(seed=semilla)
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        if m0.criterio == "logml":
            study = optuna.create_study(direction="maximize", sampler=sampler)
            mm = M(ctx)

            def obj(trial):
                p = mm.espacio(trial)
                mm.ajustar(tr, p)
                return mm.logml()

            study.optimize(obj, n_trials=trials, catch=(Exception,))
            top = sorted([t for t in study.trials if t.value is not None], key=lambda t: -t.value)
            top = top[: int(mcfg.get("bma_top", 3))]
            lv = np.array([t.value for t in top])
            w = np.exp(lv - lv.max())
            params = {"thetas": [t.params for t in top], "pesos": (w / w.sum()).tolist(), "logml": lv.tolist()}
        else:
            study = optuna.create_study(direction="minimize", sampler=sampler)
            mm = M(ctx)

            def obj(trial):
                p = mm.espacio(trial)
                mm.ajustar(tr_opt, p, val=va)
                if hasattr(mm, "rondas"):
                    trial.set_user_attr("rondas", int(mm.rondas))
                v = mape(va["y"].to_numpy(), mm.predecir(va), va["casos"].to_numpy())[0]
                return v if np.isfinite(v) else 1e9

            study.optimize(obj, n_trials=trials, catch=(Exception,))
            params = dict(study.best_trial.params)
            if "rondas" in study.best_trial.user_attrs:
                params["rondas"] = int(study.best_trial.user_attrs["rondas"] * 1.1) + 1
        meta["optuna"] = [{"valor": t.value, **t.params} for t in study.trials]
    if not fparams.exists():
        fparams.write_text(
            json.dumps({"params": params, "optuna": meta.get("optuna", [])}, default=float), encoding="utf-8"
        )
    meta["params"] = params
    log.info("%s %s h=%d: parámetros %s (%.0f s)", nivel, modelo, h, params, time.time() - t0)

    aj = _paso("ajuste", lambda: _filas(va, M(ctx).ajustar(tr, params).predecir(va), "ajuste", modelo))
    pv = aj["yhat"].to_numpy()
    meta["mape_ajuste"], meta["n_ajuste"] = mape(va["y"].to_numpy(), pv, va["casos"].to_numpy())
    conf = Conformal(cfg["intervalos"]["niveles"], int(cfg["intervalos"]["tramos"])).ajustar(va["y"].to_numpy(), pv)
    meta["conformal"] = conf.a_dict()
    aj = aj.copy()
    for c, v in conf.intervalos(pv).items():
        aj[c] = v.to_numpy()
    partes.append(aj)

    def _ints(mod, df, yhat):
        it = mod.intervalos(df)
        return it if it is not None else conf.intervalos(yhat)

    # 2) Origen expansivo
    perm = {}
    for Y in val_cfg["origen_expansivo"]:
        te = tab[tab.anio == Y]
        if te.empty:
            continue
        fperm = ck / "permutacion.json"
        quiere_perm = Y == max(val_cfg["origen_expansivo"]) and h in (1, 4) and modelo in PESADOS

        def _origen(Y=Y, te=te):
            mY = M(ctx).ajustar(tab[tab.anio < Y], params)
            p = mY.predecir(te)
            if quiere_perm:
                try:
                    fperm.write_text(json.dumps(importancia_permutacion(mY, te, p, cfg, semilla), default=float))
                except Exception as e:
                    log.warning("permutación falló: %r", e)
            return _filas(te, p, "origen", modelo, _ints(mY, te, p))

        o = _paso(f"origen_{Y}", _origen)
        partes.append(o)
        p = o["yhat"].to_numpy()
        if quiere_perm and fperm.exists():
            perm = json.loads(fperm.read_text())
        log.info("%s %s h=%d: origen %d MAPE %.1f", nivel, modelo, h, Y, mape(te["y"], p, te["casos"])[0])

    # 3) LLTO
    llto = val_cfg["llto"]
    if h in llto["horizontes"]:
        for Y in llto["anios"]:
            for zz in sorted(tab.zona.unique()):
                ent = tab[(tab.anio != Y) & (tab.zona != zz) & (tab.anio <= max(llto["anios"]))]
                te = tab[(tab.anio == Y) & (tab.zona == zz)]
                if te.empty:
                    continue

                def _llto(ent=ent, te=te):
                    p = M(ctx).ajustar(ent, params).predecir(te)
                    return _filas(te, p, "llto", modelo, conf.intervalos(p))

                partes.append(_paso(f"llto_{Y}_{zz}", _llto))
        log.info("%s %s h=%d: LLTO listo", nivel, modelo, h)

    # 4) Pronóstico 2026
    mf = M(ctx).ajustar(tab[tab.anio <= cfg["pronostico"]["origen_anio"]], params)
    pf = mf.predecir(fut)
    partes.append(_filas(fut, pf, "pronostico", modelo, _ints(mf, fut, pf)))

    out = pd.concat(partes, ignore_index=True)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp")
    out.to_parquet(tmp, index=False)
    os.replace(tmp, destino)
    try:  # modelo final (el del pronóstico) en .joblib; si falla, se rehace con ins_dengue.modelos.persistencia
        from ins_dengue.modelos.persistencia import guardar_modelo, ruta_modelo

        guardar_modelo(
            mf,
            ruta_modelo(carpeta, nivel, modelo, h),
            nivel=nivel,
            nombre=modelo,
            h=h,
            params=params,
            conformal=meta["conformal"],
            entrenado_hasta=int(cfg["pronostico"]["origen_anio"]),
            cfg=cfg,
            hilos=hilos,
            semilla=semilla,
            corrida=carpeta.name,
            config_hash=cargar_cfg(raiz)[1],
            origen="corrida",
        )
    except Exception as e:
        log.warning("%s: no se pudo guardar el .joblib: %r", destino.stem, e)
        meta["joblib_error"] = repr(e)
    try:
        # Explicabilidad
        expl = mf.explicar() if hasattr(mf, "explicar") else {}
        edir = carpeta / "explicar"
        edir.mkdir(parents=True, exist_ok=True)
        for k, v in expl.items():
            if k == "_arbol":
                sv = shap_arboles(v, mf, tab[tab.anio == cfg["pronostico"]["origen_anio"]], cfg, semilla)
                if sv is not None:
                    sv.to_parquet(edir / f"{nivel}__{modelo}__h{h}__shap.parquet", index=False)
            elif isinstance(v, pd.DataFrame):
                v.to_parquet(edir / f"{nivel}__{modelo}__h{h}__{k}.parquet", index=False)
        if perm:
            pd.DataFrame(perm).to_parquet(edir / f"{nivel}__{modelo}__h{h}__permutacion.parquet", index=False)
    except Exception as e:  # la explicabilidad nunca tumba un modelo ya validado
        log.warning("%s: explicabilidad falló: %r", destino.stem, e)
        meta["explicabilidad_error"] = repr(e)
    meta["segundos"] = round(time.time() - t0, 1)
    (carpeta / "partes" / f"{destino.stem}.json").write_text(
        json.dumps(meta, default=float, indent=1), encoding="utf-8"
    )
    log.info("%s listo en %.0f s", destino.stem, meta["segundos"])
    return {"trabajo": destino.stem, "estado": "ok", "segundos": meta["segundos"], "mape_ajuste": meta["mape_ajuste"]}


def importancia_permutacion(mod, te: pd.DataFrame, base_pred: np.ndarray, cfg: dict, semilla: int) -> dict:
    from ins_dengue.modelos import ml
    from ins_dengue.modelos.panel import FEATURES, LONLAT

    rng = np.random.default_rng(semilla)
    reps = int(cfg["explicabilidad"]["permutacion_repeticiones"])
    te = te if len(te) <= 60000 else te.sample(60000, random_state=semilla)
    y, c = te["y"].to_numpy(), te["casos"].to_numpy()
    m0 = mape(y, mod.predecir(te), c)[0]
    filas = []
    if isinstance(mod, ml.LSTM):
        for k, ch in enumerate(mod.CANALES):
            d = np.mean([mape(y, mod.predecir(te, perm_canal=k, rng=rng), c)[0] - m0 for _ in range(reps)])
            filas.append({"variable": f"canal:{ch}", "aumento_mape": d})
        cols = mod.ESTAT
    else:
        cols = [x for x in FEATURES + LONLAT if x in te.columns and (not hasattr(mod, "cols") or x in mod.cols)]
        if hasattr(mod, "esc") and not hasattr(mod, "cols"):
            cols = mod.esc.cols
    for col in cols:
        ds = []
        for _ in range(reps):
            t2 = te.copy()
            t2[col] = rng.permutation(t2[col].to_numpy())
            ds.append(mape(y, mod.predecir(t2), c)[0] - m0)
        filas.append({"variable": col, "aumento_mape": float(np.mean(ds))})
    return {"variable": [f["variable"] for f in filas], "aumento_mape": [f["aumento_mape"] for f in filas]}


def shap_arboles(arbol, mod, df: pd.DataFrame, cfg: dict, semilla: int) -> pd.DataFrame | None:
    """TreeSHAP nativo (Lundberg et al. 2020) de LightGBM y XGBoost; el Random Forest queda con la permutación."""
    n = int(cfg["explicabilidad"]["shap_muestra"])
    d = df.sample(min(n, len(df)), random_state=semilla)
    X = mod.X(d)
    if mod.nombre.startswith("xgboost"):
        import xgboost as xgb

        sv = arbol.predict(xgb.DMatrix(X, feature_names=list(mod.cols)), pred_contribs=True)[:, :-1]
    elif mod.nombre.startswith("lightgbm"):
        sv = arbol.predict(X, pred_contrib=True, num_iteration=mod.rondas)[:, :-1]
    else:
        return None
    return pd.DataFrame({"variable": list(mod.cols), "shap_medio_abs": np.abs(sv).mean(0)})


# ------------------------------------------------------------------ orquestación
def preparar(raiz: Path, carpeta_modelos: Path, cfg: dict) -> None:
    from ins_dengue.modelos.panel import construir_panel, guardar_panel

    pdir = carpeta_modelos / "panel"
    for nivel in cfg["niveles"]:
        if (pdir / f"base_{nivel}.parquet").exists():
            continue
        p = construir_panel(raiz / "data", nivel, int(cfg["semilla"]), int(cfg["validacion"]["llto"]["zonas"]))
        guardar_panel(p, pdir)


def recursos() -> tuple[int, float]:
    cpu = os.cpu_count() or 2
    ram = 0.0
    try:
        if platform.system() == "Windows":
            import ctypes

            class M(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            m = M()
            m.dwLength = ctypes.sizeof(M)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            ram = m.ullAvailPhys / 2**30
        else:
            ram = os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**30
    except Exception:
        ram = 8.0
    return cpu, ram


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raiz", default=".")
    ap.add_argument("--corrida", default=None, help="id de una corrida para reanudarla")
    ap.add_argument("--niveles", default=None)
    ap.add_argument("--modelos", default=None)
    ap.add_argument("--horizontes", default=None)
    ap.add_argument("--trabajadores", type=int, default=None)
    ap.add_argument("--rapido", action="store_true")
    a = ap.parse_args(argv)

    raiz = Path(a.raiz).resolve()
    cfg, chash = cargar_cfg(raiz)
    base_dir = raiz / "data" / "gold" / "modelos"
    cid = a.corrida or ("rapida_" if a.rapido else "") + time.strftime("%Y%m%d_%H%M%S") + "_" + chash
    carpeta = base_dir / "corridas" / cid
    (carpeta / "partes").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(carpeta / "corrida.log", encoding="utf-8"), logging.StreamHandler()],
    )
    cpu, ram = recursos()
    if platform.system() == "Windows":  # que Windows no se suspenda mientras corre (ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        try:
            import ctypes

            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        except Exception:
            pass
    log.info("corrida %s · %d núcleos · %.1f GB RAM libre · %s", cid, cpu, ram, platform.platform())
    t0 = time.time()
    preparar(raiz, base_dir, cfg)
    log.info("paneles listos (%.0f s)", time.time() - t0)

    niveles = a.niveles.split(",") if a.niveles else cfg["niveles"]
    modelos = a.modelos.split(",") if a.modelos else ORDEN
    hs = [int(x) for x in a.horizontes.split(",")] if a.horizontes else cfg["horizontes"]
    trab = a.trabajadores or max(1, min(cpu // 4, int(ram // 3.5)))
    hilos = max(1, cpu // trab)
    manifiesto = {
        "corrida": cid,
        "config_hash": chash,
        "config": cfg,
        "rapida": a.rapido,
        "plataforma": platform.platform(),
        "python": platform.python_version(),
        "nucleos": cpu,
        "ram_libre_gb": round(ram, 1),
        "trabajadores": trab,
        "hilos_por_trabajo": hilos,
        "inicio": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    (carpeta / "manifiesto.json").write_text(json.dumps(manifiesto, indent=1, default=str), encoding="utf-8")

    trabajos = [(n, m, h) for n in niveles for m in modelos for h in hs]
    # Primero departamento (rápido), luego municipio de lo liviano a lo pesado.
    trabajos.sort(key=lambda t: (t[0] != "departamento", PESADOS.get(t[1], 1), t[2]))
    log.info("%d trabajos · %d en paralelo × %d hilos", len(trabajos), trab, hilos)
    estado = []
    with ProcessPoolExecutor(max_workers=trab) as ex:
        fut = {
            ex.submit(correr_trabajo, str(raiz), str(carpeta), n, m, h, hilos, a.rapido): (n, m, h)
            for n, m, h in trabajos
        }
        for f in as_completed(fut):
            n, m, h = fut[f]
            try:
                r = f.result()
            except Exception as e:  # un modelo que falla no detiene la corrida
                r = {"trabajo": f"{n}__{m}__h{h}", "estado": "error", "error": repr(e), "traza": traceback.format_exc()}
                log.error("FALLÓ %s %s h=%d: %r", n, m, h, e)
            estado.append(r)
            log.info("[%d/%d] %s", len(estado), len(trabajos), r)
            (carpeta / "estado.json").write_text(json.dumps(estado, indent=1, default=float), encoding="utf-8")
    manifiesto["fin"] = time.strftime("%Y-%m-%d %H:%M:%S")
    manifiesto["minutos"] = round((time.time() - t0) / 60, 1)
    (carpeta / "manifiesto.json").write_text(json.dumps(manifiesto, indent=1, default=str), encoding="utf-8")
    log.info("corrida terminada en %.1f min", manifiesto["minutos"])


if __name__ == "__main__":
    main()
