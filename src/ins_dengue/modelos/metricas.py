"""MAPE (semanas con ≥ 1 caso) e intervalos conformales Mondrian por tramos de la predicción."""

from __future__ import annotations

import numpy as np
import pandas as pd


def mascara_eval(casos: np.ndarray, y: np.ndarray) -> np.ndarray:
    return (np.asarray(casos) >= 1) & np.isfinite(y) & (np.asarray(y) > 0)


def mape(y: np.ndarray, yhat: np.ndarray, casos: np.ndarray) -> tuple[float, int]:
    y, yhat = np.asarray(y, float), np.asarray(yhat, float)
    m = mascara_eval(casos, y) & np.isfinite(yhat)
    if not m.any():
        return float("nan"), 0
    return float(np.mean(np.abs(y[m] - yhat[m]) / y[m]) * 100), int(m.sum())


class Conformal:
    """Cuantiles de r = log1p(y) − log1p(ŷ) en validación, por quintil de ŷ (Angelopoulos y Bates 2023)."""

    def __init__(self, niveles=(0.80, 0.95), tramos: int = 5):
        self.niveles, self.tramos = tuple(niveles), tramos

    def ajustar(self, y: np.ndarray, yhat: np.ndarray) -> Conformal:
        y, yhat = np.asarray(y, float), np.maximum(np.asarray(yhat, float), 0)
        ok = np.isfinite(y) & np.isfinite(yhat)
        y, yhat = y[ok], yhat[ok]
        r = np.log1p(y) - np.log1p(yhat)
        self.cortes = np.unique(np.quantile(yhat, np.linspace(0, 1, self.tramos + 1)[1:-1]))
        b = np.searchsorted(self.cortes, yhat)
        self.q = {}
        for a in self.niveles:
            lo, hi = (1 - a) / 2, (1 + a) / 2
            glob = (np.quantile(r, lo), np.quantile(r, hi))
            self.q[a] = [
                (np.quantile(r[b == k], lo), np.quantile(r[b == k], hi)) if (b == k).sum() >= 30 else glob
                for k in range(len(self.cortes) + 1)
            ]
        return self

    def intervalos(self, yhat: np.ndarray) -> pd.DataFrame:
        yhat = np.maximum(np.asarray(yhat, float), 0)
        b = np.searchsorted(self.cortes, yhat)
        out = {}
        for a in self.niveles:
            q = np.array(self.q[a])
            z = np.log1p(yhat)
            tag = round(a * 100)
            out[f"lo{tag}"] = np.maximum(np.expm1(z + q[b, 0]), 0)
            out[f"hi{tag}"] = np.expm1(z + q[b, 1])
        return pd.DataFrame(out)

    def a_dict(self) -> dict:
        return {
            "cortes": self.cortes.tolist(),
            "q": {str(a): [list(map(float, x)) for x in v] for a, v in self.q.items()},
        }


def cobertura(y: np.ndarray, lo: np.ndarray, hi: np.ndarray, casos: np.ndarray) -> float:
    m = mascara_eval(casos, y)
    return float(np.mean((y[m] >= lo[m]) & (y[m] <= hi[m])) * 100) if m.any() else float("nan")
