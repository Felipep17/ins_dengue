"""Imputación de clima municipal semanal (sin tocar los casos: ahí la ausencia es 0, no NA).

1. **Spline PCHIP en el tiempo** (interpolación cúbica de Hermite que preserva la forma: no inventa
   picos ni lluvia negativa) dentro de cada municipio, para huecos de hasta ``max_gap`` semanas.
   En los bordes de la serie (sin dato a un lado) se repite el valor válido más cercano, hasta
   ``max_gap`` semanas.
2. **Vecino más cercano en el espacio**: si un municipio no tiene ningún dato de una variable (p. ej.
   San Andrés y Providencia en AgERA5) o le quedan huecos largos, toma la serie del municipio con dato
   más cercano por distancia entre puntos representativos.

Cada variable imputada trae ``<var>_imp``: 0 observado, 1 spline/borde temporal, 2 vecino espacial.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator


def _pchip_column(y: np.ndarray, max_gap: int) -> tuple[np.ndarray, np.ndarray]:
    out, flag = y.copy(), np.zeros(len(y), dtype="int8")
    ok = ~np.isnan(y)
    if ok.sum() < 2:
        return out, flag
    idx = np.arange(len(y))
    na = ~ok
    run_id = np.cumsum(np.r_[True, na[1:] != na[:-1]])
    run_len = pd.Series(run_id).map(pd.Series(run_id).value_counts()).to_numpy()
    first, last = idx[ok][0], idx[ok][-1]
    inside = na & (idx > first) & (idx < last) & (run_len <= max_gap)
    if inside.any():
        out[inside] = PchipInterpolator(idx[ok], y[ok], extrapolate=False)(idx[inside])
        flag[inside] = 1
    edge_lo = na & (idx < first) & (first - idx <= max_gap)
    edge_hi = na & (idx > last) & (idx - last <= max_gap)
    out[edge_lo], out[edge_hi] = y[first], y[last]
    flag[edge_lo | edge_hi] = 1
    return out, flag


def impute(df: pd.DataFrame, variables: list[str], centroids: pd.DataFrame, max_gap: int = 8) -> pd.DataFrame:
    """``df``: rejilla completa cod_mpio × id_tiempo. Devuelve df con variables imputadas y flags."""
    df = df.sort_values(["cod_mpio", "id_tiempo"]).reset_index(drop=True)
    cent = centroids.set_index("cod_mpio")[["x", "y"]]
    for var in variables:
        if var not in df.columns:
            df[var] = np.nan
        wide = df.pivot(index="id_tiempo", columns="cod_mpio", values=var)
        vals, flags = np.array(wide.to_numpy(float), copy=True), np.zeros(wide.shape, dtype="int8")
        for j in range(vals.shape[1]):
            vals[:, j], flags[:, j] = _pchip_column(vals[:, j], max_gap)
        cols = wide.columns.to_numpy()
        xy = cent.reindex(cols).to_numpy()
        still = np.isnan(vals)
        for j in np.where(still.any(axis=0))[0]:
            order = np.argsort(np.hypot(*(xy - xy[j]).T))[1:]
            for i in np.where(still[:, j])[0]:
                donors = order[~np.isnan(vals[i, order])]
                if donors.size:
                    vals[i, j] = vals[i, donors[0]]
                    flags[i, j] = 2
        long_v = pd.DataFrame(vals, index=wide.index, columns=cols).stack(future_stack=True).rename(var)
        long_f = pd.DataFrame(flags, index=wide.index, columns=cols).stack(future_stack=True).rename(f"{var}_imp")
        filled = pd.concat([long_v, long_f], axis=1).reset_index().rename(columns={"level_1": "cod_mpio"})
        df = df.drop(columns=[var]).merge(filled, on=["id_tiempo", "cod_mpio"], how="left")
        df[f"{var}_imp"] = df[f"{var}_imp"].fillna(0).astype("int8")
    return df.sort_values(["cod_mpio", "id_tiempo"]).reset_index(drop=True)
