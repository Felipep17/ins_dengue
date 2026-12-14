"""Contexto e interfaz común de los modelos."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ins_dengue.modelos.panel import ESTATICAS, LOG_VARS, Panel


@dataclass
class Contexto:
    panel: Panel
    h: int
    cfg: dict
    hilos: int = 4
    semilla: int = 2026
    panel_dpto: Panel | None = None  # el TSIR municipal reparte un total departamental
    extra: dict = field(default_factory=dict)

    @property
    def nivel(self) -> str:
        return self.panel.nivel

    @property
    def unidades(self) -> list[str]:
        return self.panel.unidades.unidad.tolist()


class Escalador:
    """log1p en las variables de tasa y estandarización con media y DE del entrenamiento."""

    def __init__(self, cols: list[str]):
        self.cols = list(cols)

    def _raw(self, df: pd.DataFrame) -> np.ndarray:
        x = df[self.cols].to_numpy(dtype=np.float64, copy=True)
        for j, c in enumerate(self.cols):
            if c in LOG_VARS:
                x[:, j] = np.log1p(np.maximum(x[:, j], 0))
        return x

    def ajustar(self, df: pd.DataFrame) -> Escalador:
        x = self._raw(df)
        self.mu = np.nanmean(x, axis=0)
        sd = np.nanstd(x, axis=0)
        self.sd = np.where(sd > 1e-9, sd, 1.0)
        return self

    def transformar(self, df: pd.DataFrame) -> np.ndarray:
        x = (self._raw(df) - self.mu) / self.sd
        return np.nan_to_num(x, nan=0.0).astype(np.float64)


class Modelo:
    nombre = "modelo"
    familia = ""
    ajusta_con_optuna = True
    criterio = "mape"  # "logml" en el tipo INLA

    def __init__(self, ctx: Contexto):
        self.ctx = ctx

    def espacio(self, trial) -> dict:
        return {}

    def ajustar(self, tr: pd.DataFrame, params: dict, val: pd.DataFrame | None = None) -> Modelo:
        raise NotImplementedError

    def predecir(self, df: pd.DataFrame) -> np.ndarray:
        raise NotImplementedError

    # Opcionales
    def intervalos(self, df: pd.DataFrame) -> pd.DataFrame | None:
        return None

    def explicar(self) -> dict:
        return {}

    def logml(self) -> float:
        raise NotImplementedError


def z_de(y: np.ndarray) -> np.ndarray:
    return np.log1p(np.maximum(np.asarray(y, float), 0))


def de_z(z: np.ndarray) -> np.ndarray:
    return np.maximum(np.expm1(np.asarray(z, float)), 0)


ESTATICAS_ = ESTATICAS
