"""Guardar y cargar los modelos entrenados (.joblib) y reconstruirlos para una corrida ya hecha.

Qué se guarda: el modelo final de cada (nivel, modelo, h), el del pronóstico, entrenado con 2007…origen_anio.
El ``Contexto`` (que lleva el panel completo) no va en el archivo: al cargar se engancha uno nuevo, con el panel
guardado de la corrida o con uno más reciente para pronosticar semanas nuevas. Lo mismo vale para los atributos
que un modelo declara en ``_no_guardar`` (se rehacen en ``rehidratar()``).

Contenido del .joblib (un dict): ``modelo`` (el objeto), ``nivel``, ``nombre``, ``h``, ``params``, ``conformal``
(cuantiles de los intervalos), ``entrenado_hasta``, ``cfg``, ``hilos``, ``semilla``, ``corrida``, ``config_hash``,
``ctx_en`` (dónde re-enganchar el contexto), ``versiones``, ``creado`` y, si se reconstruyó, ``verificacion``.

Uso:
    python -m ins_dengue.modelos.persistencia --corrida completa_20261213 [--niveles ...] [--modelos ...]
                                              [--horizontes ...] [--trabajadores 1] [--hilos N]
Reentrena solo el modelo final con los hiperparámetros de ``partes/*.json`` (sin Optuna) y comprueba que su
pronóstico coincide con el guardado en ``partes/*.parquet``. Es reanudable: salta los .joblib que ya existen.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from importlib import metadata
from pathlib import Path

import numpy as np
import pandas as pd

from ins_dengue.modelos.base import Contexto

log = logging.getLogger("ins_dengue.modelos")

LIBRERIAS = ("numpy", "pandas", "scikit-learn", "scipy", "lightgbm", "xgboost", "torch", "joblib")


def ruta_modelo(carpeta: Path, nivel: str, modelo: str, h: int) -> Path:
    return Path(carpeta) / "modelos" / f"{nivel}__{modelo}__h{h}.joblib"


def _propios(v) -> bool:
    """Partes de un modelo en las que hay que buscar el contexto: clases del paquete o que declaran _no_guardar."""
    if isinstance(v, type) or not hasattr(v, "__dict__"):
        return False
    return type(v).__module__.startswith("ins_dengue.") or hasattr(type(v), "_no_guardar")


def _desarmar(obj, ruta: str = "") -> tuple[list[str], list[tuple[object, str, object]]]:
    """Quita del objeto (y de sus partes propias) el Contexto y lo de ``_no_guardar``.

    Devuelve las rutas donde estaba el contexto y lo quitado (para restaurarlo después de guardar)."""
    rutas, quitado = [], []
    for k in list(vars(obj)):
        v = vars(obj)[k]
        if isinstance(v, Contexto) or k in getattr(obj, "_no_guardar", ()):
            if isinstance(v, Contexto):
                rutas.append(f"{ruta}{k}")
            quitado.append((obj, k, v))
            setattr(obj, k, None)
        elif _propios(v):
            r, q = _desarmar(v, f"{ruta}{k}.")
            rutas += r
            quitado += q
    return rutas, quitado


def _versiones() -> dict:
    out = {}
    for lib in LIBRERIAS:
        try:
            out[lib] = metadata.version(lib)
        except metadata.PackageNotFoundError:
            pass
    return out


def guardar_modelo(mod, destino: Path, **meta) -> Path:
    """Guarda ``mod`` sin su contexto. ``meta`` debe traer al menos nivel, nombre, h, cfg, hilos y semilla."""
    import joblib

    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    rutas, quitado = _desarmar(mod)
    try:
        paquete = {
            **meta,
            "modelo": mod,
            "ctx_en": rutas,
            "versiones": _versiones(),
            "creado": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        tmp = destino.with_suffix(".joblib.tmp")
        joblib.dump(paquete, tmp, compress=3)
        os.replace(tmp, destino)
    finally:  # el objeto sigue usable en memoria
        for o, k, v in quitado:
            setattr(o, k, v)
    return destino


def cargar_modelo(ruta: Path, panel=None, raiz: Path | str = ".", hilos: int | None = None) -> tuple[object, dict]:
    """Carga un .joblib y le engancha un contexto.

    ``panel``: un ``Panel`` (p. ej. uno nuevo con semanas recientes); si no se da, se lee el de
    ``{raiz}/data/gold/modelos/panel``. Devuelve ``(modelo, paquete)``; el modelo queda listo para ``predecir``."""
    import joblib

    from ins_dengue.modelos.panel import leer_panel

    paq = joblib.load(ruta)
    if panel is None:
        panel = leer_panel(Path(raiz) / "data" / "gold" / "modelos" / "panel", paq["nivel"])
    ctx = Contexto(panel=panel, h=paq["h"], cfg=paq["cfg"], hilos=hilos or paq["hilos"], semilla=paq["semilla"])
    mod = paq["modelo"]
    for r in paq["ctx_en"]:
        *padres, k = r.split(".")
        o = mod
        for p in padres:
            o = getattr(o, p)
        setattr(o, k, ctx)
    pendientes = [mod] + [v for v in vars(mod).values() if _propios(v)]
    for o in pendientes:
        if hasattr(o, "rehidratar"):
            o.rehidratar()
    return mod, paq


# ------------------------------------------------------------------ reconstrucción de una corrida
def cfg_de_corrida(carpeta: Path) -> tuple[dict, str]:
    """La configuración con la que se corrió (la del manifiesto, no la actual del YAML)."""
    from ins_dengue.modelos.correr import _rapido

    man = json.loads((carpeta / "manifiesto.json").read_text(encoding="utf-8"))
    cfg = man["config"]
    return (_rapido(cfg) if man.get("rapida") else cfg), man.get("config_hash", "")


def reconstruir_trabajo(carpeta: str, nivel: str, modelo: str, h: int, hilos: int | None) -> dict:
    from ins_dengue.modelos.correr import registro
    from ins_dengue.modelos.panel import leer_panel, tabla_horizonte

    carpeta = Path(carpeta)
    destino = ruta_modelo(carpeta, nivel, modelo, h)
    if destino.exists():
        return {"trabajo": destino.stem, "estado": "ya estaba"}
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    t0 = time.time()
    meta = json.loads((carpeta / "partes" / f"{destino.stem}.json").read_text(encoding="utf-8"))
    cfg, chash = cfg_de_corrida(carpeta)
    hilos = int(hilos or meta.get("hilos", 4))
    os.environ.setdefault("OMP_NUM_THREADS", str(hilos))
    semilla = int(cfg["semilla"])
    np.random.seed(semilla)
    panel = leer_panel(carpeta.parent.parent / "panel", nivel)
    ctx = Contexto(panel=panel, h=h, cfg=cfg, hilos=hilos, semilla=semilla)
    tab = tabla_horizonte(panel, h)
    fut = tabla_horizonte(panel, h, futuro=True)
    hasta = int(cfg["pronostico"]["origen_anio"])
    mf = registro()[modelo](ctx).ajustar(tab[tab.anio <= hasta], meta["params"])

    # Verificación: el pronóstico del modelo reconstruido contra el de la corrida.
    pf = np.asarray(mf.predecir(fut), float)
    ref = pd.read_parquet(carpeta / "partes" / f"{destino.stem}.parquet", columns=["esquema", "yhat"])
    ref = ref.loc[ref.esquema == "pronostico", "yhat"].to_numpy(float)
    ver = {"filas": len(pf)}
    if len(ref) == len(pf):
        dif = np.abs(pf - ref)
        ver["dif_abs_max"] = float(np.nanmax(dif)) if len(dif) else 0.0
        ver["dif_rel_max"] = float(np.nanmax(dif / np.maximum(np.abs(ref), 1e-9))) if len(dif) else 0.0
        ver["coincide"] = bool(np.allclose(pf, ref, rtol=1e-4, atol=1e-6, equal_nan=True))
    else:
        ver["coincide"] = False
        ver["nota"] = f"filas distintas: corrida {len(ref)}, reconstruido {len(pf)}"

    guardar_modelo(
        mf,
        destino,
        nivel=nivel,
        nombre=modelo,
        h=h,
        params=meta["params"],
        conformal=meta.get("conformal"),
        entrenado_hasta=hasta,
        cfg=cfg,
        hilos=hilos,
        semilla=semilla,
        corrida=carpeta.name,
        config_hash=chash,
        origen="reconstruido desde partes/*.json",
        verificacion=ver,
    )
    seg = round(time.time() - t0, 1)
    log.info("%s guardado en %.0f s · verificación %s", destino.stem, seg, ver)
    return {"trabajo": destino.stem, "estado": "ok", "segundos": seg, **ver}


def main(argv=None) -> None:
    from ins_dengue.modelos.correr import ORDEN, PESADOS, recursos

    ap = argparse.ArgumentParser(description="Reconstruye los .joblib de una corrida a partir de partes/*.json")
    ap.add_argument("--raiz", default=".")
    ap.add_argument("--corrida", required=True)
    ap.add_argument("--niveles", default=None)
    ap.add_argument("--modelos", default=None)
    ap.add_argument("--horizontes", default=None)
    ap.add_argument("--trabajadores", type=int, default=1)
    ap.add_argument("--hilos", type=int, default=None, help="por defecto, los que usó la corrida en cada trabajo")
    a = ap.parse_args(argv)

    carpeta = Path(a.raiz).resolve() / "data" / "gold" / "modelos" / "corridas" / a.corrida
    (carpeta / "modelos").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(carpeta / "modelos" / "reconstruir.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    trabajos = []
    for f in sorted((carpeta / "partes").glob("*.json")):
        n, m, hh = f.stem.split("__")
        h = int(hh[1:])
        if a.niveles and n not in a.niveles.split(","):
            continue
        if a.modelos and m not in a.modelos.split(","):
            continue
        if a.horizontes and h not in [int(x) for x in a.horizontes.split(",")]:
            continue
        trabajos.append((n, m, h))
    trabajos.sort(key=lambda t: (t[0] != "departamento", PESADOS.get(t[1], 1), ORDEN.index(t[1]), t[2]))
    cpu, ram = recursos()
    log.info(
        "%d modelos por reconstruir · %d trabajadores · %d núcleos · %.1f GB libres",
        len(trabajos),
        a.trabajadores,
        cpu,
        ram,
    )

    estado = []
    with ProcessPoolExecutor(max_workers=a.trabajadores) as ex:
        fut = {ex.submit(reconstruir_trabajo, str(carpeta), n, m, h, a.hilos): (n, m, h) for n, m, h in trabajos}
        for f in as_completed(fut):
            n, m, h = fut[f]
            try:
                r = f.result()
            except Exception as e:
                r = {"trabajo": f"{n}__{m}__h{h}", "estado": "error", "error": repr(e), "traza": traceback.format_exc()}
                log.error("FALLÓ %s %s h=%d: %r", n, m, h, e)
            estado.append(r)
            log.info("[%d/%d] %s", len(estado), len(trabajos), {k: v for k, v in r.items() if k != "traza"})
            (carpeta / "modelos" / "reconstruir_estado.json").write_text(
                json.dumps(estado, indent=1, default=float), encoding="utf-8"
            )
    malos = [r["trabajo"] for r in estado if r["estado"] == "error" or r.get("coincide") is False]
    log.info("listo · %d con error o que no coinciden con la corrida: %s", len(malos), malos)


if __name__ == "__main__":
    main()
