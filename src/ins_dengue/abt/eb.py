"""Tasas suavizadas por Bayes empírico (Marshall 1991), por 100 000 habitantes.

Para cada semana se suaviza la tasa cruda r_i = y_i / n_i de cada municipio hacia una media de
referencia m, con un peso que crece con la población:

    s² = Σ n_i (r_i − m)² / Σ n_i  −  m / n̄            (varianza entre áreas; si < 0 → 0)
    C_i = s² / (s² + m / n_i)                         (0 = todo a la media, 1 = tasa cruda)
    EB_i = m + C_i (r_i − m)

m y s² se calculan con todos los municipios de la semana (EB global).

Estabiliza las tasas de municipios pequeños (donde 1 caso es una tasa enorme) sin borrar las señales
de los grandes. Referencia: Marshall RJ (1991), *Applied Statistics* 40:283-294, doi:10.2307/2347593.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PER = 1e5


def _shrink(y: np.ndarray, n: np.ndarray, m: float | np.ndarray, s2: float | np.ndarray) -> np.ndarray:
    r = np.divide(y, n, out=np.zeros_like(y, dtype=float), where=n > 0)
    s2 = np.maximum(s2, 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        c = np.where(n > 0, s2 / (s2 + np.divide(m, n, out=np.full_like(n, np.inf, dtype=float), where=n > 0)), 0.0)
    c = np.nan_to_num(c, nan=0.0)
    return m + c * (r - m)


def eb_global(df: pd.DataFrame, cases: str = "casos_total", pop: str = "pob_total", by: str = "id_tiempo") -> pd.Series:
    """EB global por semana (vectorizado). Devuelve la tasa por 100 000."""
    g = df.groupby(by, sort=False)
    sy, sn = g[cases].transform("sum"), g[pop].transform("sum")
    m = sy / sn
    r = df[cases] / df[pop]
    nbar = sn / g[pop].transform("count")
    s2 = (df[pop] * (r - m) ** 2).groupby(df[by]).transform("sum") / sn - m / nbar
    return pd.Series(
        _shrink(df[cases].to_numpy(float), df[pop].to_numpy(float), m.to_numpy(), s2.to_numpy()) * PER, index=df.index
    )
