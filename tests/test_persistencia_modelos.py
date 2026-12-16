"""Guardar/cargar modelos: el .joblib no lleva el contexto (panel) y al cargar se re-engancha."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("joblib")

from ins_dengue.modelos.base import Contexto, Escalador, Modelo
from ins_dengue.modelos.persistencia import cargar_modelo, guardar_modelo


class _Parte:
    """Parte interna con su propia referencia al contexto (como _Latente en el GLMM)."""

    _no_guardar = ("pesado",)

    def __init__(self, ctx):
        self.ctx = ctx
        self.pesado = np.ones(10)


class _Lineal(Modelo):
    nombre = "lineal"

    def ajustar(self, tr, params, val=None):
        self.esc = Escalador(["x"]).ajustar(tr)
        self.parte = _Parte(self.ctx)
        self.b = float(params["b"])
        self.rehidratado = False
        return self

    def predecir(self, df):
        return self.b * self.esc.transformar(df)[:, 0] + len(self.ctx.unidades)

    def rehidratar(self):
        self.rehidratado = True


def _panel():
    return SimpleNamespace(nivel="departamento", unidades=pd.DataFrame({"unidad": ["05", "08", "11"]}))


def test_ida_y_vuelta(tmp_path):
    ctx = Contexto(panel=_panel(), h=1, cfg={"semilla": 1}, hilos=1, semilla=1)
    df = pd.DataFrame({"x": np.arange(6.0)})
    m = _Lineal(ctx).ajustar(df, {"b": 2.0})
    esperado = m.predecir(df)
    ruta = guardar_modelo(
        m, tmp_path / "m.joblib", nivel="departamento", nombre="lineal", h=1, cfg={}, hilos=1, semilla=1
    )

    # el objeto en memoria queda intacto
    assert m.ctx is ctx and m.parte.ctx is ctx and m.parte.pesado is not None

    import joblib

    paq = joblib.load(ruta)
    assert paq["modelo"].ctx is None and paq["modelo"].parte.ctx is None and paq["modelo"].parte.pesado is None
    assert sorted(paq["ctx_en"]) == ["ctx", "parte.ctx"]

    m2, paq2 = cargar_modelo(ruta, panel=_panel())
    assert m2.ctx is m2.parte.ctx and m2.ctx.h == 1
    assert m2.rehidratado
    np.testing.assert_allclose(m2.predecir(df), esperado)
    assert "versiones" in paq2 and paq2["nombre"] == "lineal"


def test_redes_serializables(tmp_path):
    torch = pytest.importorskip("torch")
    import joblib

    from ins_dengue.modelos.redes import RedLSTM, RedMLP

    for net, x in (
        (RedMLP(5, 8, 4, 0.1), (torch.randn(3, 5),)),
        (RedLSTM(3, 4, 2, 0.1), (torch.randn(3, 6, 3), torch.randn(3, 2))),
    ):
        net.eval()
        joblib.dump(net, tmp_path / "n.joblib")
        n2 = joblib.load(tmp_path / "n.joblib")
        n2.eval()
        assert torch.allclose(net(*x), n2(*x))
