"""Modelos de aprendizaje automático y profundo sobre el mismo vector de predictores.

Pérdidas: L2 / L1 / Huber sobre z = log1p(tasa EB) o Poisson / Tweedie sobre la tasa; Optuna elige la pérdida
(como en el marco original). Sin lon/lat salvo en la ablación ``lightgbm_lonlat``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ins_dengue.modelos.base import Escalador, Modelo, de_z, z_de
from ins_dengue.modelos.metricas import mape
from ins_dengue.modelos.panel import CANALES_LSTM, ESTATICAS, FEATURES, LONLAT

PERDIDAS_LOG = ("l2", "l1", "huber")


class _Tabular(Modelo):
    cols = FEATURES

    def X(self, df: pd.DataFrame) -> np.ndarray:
        return df[self.cols].to_numpy(dtype=np.float32)


class LightGBM(_Tabular):
    nombre, familia = "lightgbm", "ML · boosting"

    def espacio(self, trial):
        return {
            "perdida": trial.suggest_categorical("perdida", ["l2", "l1", "huber", "poisson", "tweedie"]),
            "num_leaves": trial.suggest_int("num_leaves", 15, 255, log=True),
            "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.2, log=True),
            "min_data_in_leaf": trial.suggest_int("min_data_in_leaf", 20, 500, log=True),
            "feature_fraction": trial.suggest_float("feature_fraction", 0.5, 1.0),
            "bagging_fraction": trial.suggest_float("bagging_fraction", 0.5, 1.0),
            "lambda_l2": trial.suggest_float("lambda_l2", 1e-3, 10, log=True),
            "tweedie_variance_power": trial.suggest_float("tweedie_variance_power", 1.1, 1.9),
        }

    def ajustar(self, tr, params, val=None):
        import lightgbm as lgb

        self.p = dict(params)
        perd = self.p.pop("perdida")
        rondas = int(self.p.pop("rondas", self.ctx.cfg["modelos"][self.nombre.split("_")[0]]["rondas_max"]))
        self.log = perd in PERDIDAS_LOG
        obj = {"l2": "regression", "l1": "regression_l1", "huber": "huber"}.get(perd, perd)
        prm = {
            **self.p,
            "objective": obj,
            "bagging_freq": 1,
            "verbose": -1,
            "num_threads": self.ctx.hilos,
            "seed": self.ctx.semilla,
        }
        if perd != "tweedie":
            prm.pop("tweedie_variance_power", None)
        y = z_de(tr["y"]) if self.log else tr["y"].to_numpy()
        dtr = lgb.Dataset(self.X(tr), y, free_raw_data=True)
        cb, valid = [], []
        if val is not None:
            yv = z_de(val["y"]) if self.log else val["y"].to_numpy()
            valid = [lgb.Dataset(self.X(val), yv, reference=dtr)]
            cb = [lgb.early_stopping(50, verbose=False)]
        self.m = lgb.train(prm, dtr, num_boost_round=rondas, valid_sets=valid, callbacks=cb)
        self.rondas = self.m.best_iteration or rondas
        return self

    def predecir(self, df):
        p = self.m.predict(self.X(df), num_iteration=self.rondas)
        return de_z(p) if self.log else np.maximum(p, 0)

    def explicar(self):
        return {"_arbol": self.m}


class LightGBMLonLat(LightGBM):
    nombre = "lightgbm_lonlat"
    cols = FEATURES + LONLAT


class XGBoost(_Tabular):
    nombre, familia = "xgboost", "ML · boosting"

    def espacio(self, trial):
        return {
            "perdida": trial.suggest_categorical("perdida", ["l2", "l1", "huber", "poisson", "tweedie"]),
            "max_depth": trial.suggest_int("max_depth", 3, 10),
            "eta": trial.suggest_float("eta", 0.02, 0.2, log=True),
            "min_child_weight": trial.suggest_float("min_child_weight", 1, 200, log=True),
            "subsample": trial.suggest_float("subsample", 0.5, 1.0),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.5, 1.0),
            "lambda": trial.suggest_float("lambda", 1e-3, 10, log=True),
            "tweedie_variance_power": trial.suggest_float("tweedie_variance_power", 1.1, 1.9),
        }

    def ajustar(self, tr, params, val=None):
        import xgboost as xgb

        p = dict(params)
        perd = p.pop("perdida")
        rondas = int(p.pop("rondas", self.ctx.cfg["modelos"]["xgboost"]["rondas_max"]))
        self.log = perd in PERDIDAS_LOG
        obj = {
            "l2": "reg:squarederror",
            "l1": "reg:absoluteerror",
            "huber": "reg:pseudohubererror",
            "poisson": "count:poisson",
            "tweedie": "reg:tweedie",
        }[perd]
        if perd != "tweedie":
            p.pop("tweedie_variance_power", None)
        prm = {**p, "objective": obj, "tree_method": "hist", "nthread": self.ctx.hilos, "seed": self.ctx.semilla}
        y = z_de(tr["y"]) if self.log else tr["y"].to_numpy()
        dtr = xgb.DMatrix(self.X(tr), y, feature_names=list(self.cols))
        ev, es = [], None
        if val is not None:
            yv = z_de(val["y"]) if self.log else val["y"].to_numpy()
            ev = [(xgb.DMatrix(self.X(val), yv, feature_names=list(self.cols)), "val")]
            es = 50
        self.m = xgb.train(prm, dtr, num_boost_round=rondas, evals=ev, early_stopping_rounds=es, verbose_eval=False)
        self.rondas = (self.m.best_iteration + 1) if val is not None else rondas
        return self

    def predecir(self, df):
        import xgboost as xgb

        p = self.m.predict(xgb.DMatrix(self.X(df), feature_names=list(self.cols)), iteration_range=(0, self.rondas))
        return de_z(p) if self.log else np.maximum(p, 0)

    def explicar(self):
        return {"_arbol": self.m}


class RandomForest(_Tabular):
    nombre, familia = "random_forest", "ML · bagging"

    def espacio(self, trial):
        return {
            "max_depth": trial.suggest_categorical("max_depth", [8, 12, 16, 24, 0]),
            "min_samples_leaf": trial.suggest_int("min_samples_leaf", 1, 60, log=True),
            "max_features": trial.suggest_float("max_features", 0.2, 1.0),
        }

    def ajustar(self, tr, params, val=None):
        from sklearn.ensemble import RandomForestRegressor

        cfg = self.ctx.cfg["modelos"]["random_forest"]
        sub = cfg.get("submuestra_municipio", 0.15) if self.ctx.nivel == "municipio" else None
        n = int(params.get("arboles", cfg.get("arboles", 300)))
        if val is not None:  # durante Optuna: menos árboles (el ranking de hiperparámetros se conserva)
            n = min(n, 100)
        self.m = RandomForestRegressor(
            n_estimators=n,
            max_depth=int(params["max_depth"]) or None,
            min_samples_leaf=int(params["min_samples_leaf"]),
            max_features=float(params["max_features"]),
            max_samples=sub,
            n_jobs=self.ctx.hilos,
            random_state=self.ctx.semilla,
        )
        self.m.fit(self.X(tr), z_de(tr["y"]))
        return self

    def predecir(self, df):
        return de_z(self.m.predict(self.X(df)))

    def explicar(self):
        return {"_arbol": self.m}


# ------------------------------------------------------------------ redes (PyTorch, CPU)
def _torch(hilos):
    import torch

    torch.set_num_threads(max(1, hilos))
    return torch


def _perdida(torch, nombre):
    if nombre == "l1":
        return torch.nn.L1Loss()
    if nombre == "l2":
        return torch.nn.MSELoss()
    return torch.nn.PoissonNLLLoss(log_input=True, full=False)


def _entrenar(torch, net, lotes_tr, eval_fn, lr, wd, epocas, perd, paciencia=4):
    opt = torch.optim.Adam(net.parameters(), lr=lr, weight_decay=wd)
    fl = _perdida(torch, perd)
    mejor, estado, sin_mejora = np.inf, None, 0
    for _ in range(epocas):
        net.train()
        for xb, yb in lotes_tr():
            opt.zero_grad()
            loss = fl(net(*xb).squeeze(-1), yb)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
            opt.step()
        if eval_fn is None:
            continue
        net.eval()
        m = eval_fn()
        if m < mejor - 1e-4:
            mejor, sin_mejora = m, 0
            estado = {k: v.detach().clone() for k, v in net.state_dict().items()}
        else:
            sin_mejora += 1
            if sin_mejora >= paciencia:
                break
    if estado is not None:
        net.load_state_dict(estado)
    return net


def _separar_parada(tr: pd.DataFrame, val: pd.DataFrame | None):
    """Sin validación explícita: el último año del entrenamiento hace de parada temprana."""
    if val is not None:
        return tr, val
    ult = tr["anio"].max()
    return tr[tr.anio < ult], tr[tr.anio == ult]


class MLP(Modelo):
    nombre, familia = "mlp", "Aprendizaje profundo"

    def espacio(self, trial):
        return {
            "perdida": trial.suggest_categorical("perdida", ["l1", "l2", "poisson"]),
            "h1": trial.suggest_categorical("h1", [64, 128, 256]),
            "h2": trial.suggest_categorical("h2", [32, 64, 128]),
            "dropout": trial.suggest_float("dropout", 0.0, 0.4),
            "lr": trial.suggest_float("lr", 1e-4, 3e-3, log=True),
            "wd": trial.suggest_float("wd", 1e-6, 1e-3, log=True),
        }

    def ajustar(self, tr, params, val=None):
        torch = _torch(self.ctx.hilos)
        torch.manual_seed(self.ctx.semilla)
        self.p = params
        tr2, va = _separar_parada(tr, val)
        self.esc = Escalador(FEATURES).ajustar(tr2)
        p = len(FEATURES)
        net = torch.nn.Sequential(
            torch.nn.Linear(p, params["h1"]),
            torch.nn.ReLU(),
            torch.nn.Dropout(params["dropout"]),
            torch.nn.Linear(params["h1"], params["h2"]),
            torch.nn.ReLU(),
            torch.nn.Dropout(params["dropout"]),
            torch.nn.Linear(params["h2"], 1),
        )

        class _N(torch.nn.Module):
            def __init__(s, f):
                super().__init__()
                s.f = f

            def forward(s, x):
                return s.f(x)

        net = _N(net)
        self.poi = params["perdida"] == "poisson"
        X = torch.tensor(self.esc.transformar(tr2), dtype=torch.float32)
        y = torch.tensor(tr2["y"].to_numpy() if self.poi else z_de(tr2["y"]), dtype=torch.float32)
        rng = np.random.default_rng(self.ctx.semilla)

        def lotes():
            idx = rng.permutation(len(X))
            for i in range(0, len(idx), 2048):
                j = torch.as_tensor(idx[i : i + 2048])
                yield (X[j],), y[j]

        self.net = net

        def ev():
            return mape(va["y"].to_numpy(), self.predecir(va), va["casos"].to_numpy())[0]

        epocas = int(self.ctx.cfg["modelos"]["mlp"]["epocas_max"])
        self.net = _entrenar(torch, net, lotes, ev, params["lr"], params["wd"], epocas, params["perdida"])
        return self

    def predecir(self, df):
        torch = _torch(self.ctx.hilos)
        self.net.eval()
        with torch.no_grad():
            X = torch.tensor(self.esc.transformar(df), dtype=torch.float32)
            out = np.concatenate([self.net(X[i : i + 65536]).squeeze(-1).numpy() for i in range(0, len(X), 65536)])
        return np.exp(out) if self.poi else de_z(out)


class LSTM(Modelo):
    """Red recurrente sobre las últimas L semanas (tasa EB, vecinos, lluvia, temperatura, humedad, Niño 3.4) más una
    rama densa con lo estático y la semana objetivo."""

    nombre, familia = "lstm", "Aprendizaje profundo"
    CANALES = ("z", "z_vec", *CANALES_LSTM)
    ESTAT = (*ESTATICAS, "sen_obj", "cos_obj")

    def espacio(self, trial):
        return {
            "perdida": trial.suggest_categorical("perdida", ["l1", "l2", "poisson"]),
            "oculta": trial.suggest_categorical("oculta", [16, 32, 64]),
            "dropout": trial.suggest_float("dropout", 0.0, 0.3),
            "lr": trial.suggest_float("lr", 3e-4, 3e-3, log=True),
            "wd": trial.suggest_float("wd", 1e-6, 1e-3, log=True),
        }

    def _tensor_series(self, anios_ent):
        b = self.ctx.panel.base
        if getattr(self, "_S", None) is None:
            uni = self.ctx.panel.unidades.unidad.tolist()
            self.uid = {u: i for i, u in enumerate(uni)}
            T = int(b.id_tiempo.max()) + 1
            S = np.full((len(uni), T, len(self.CANALES)), np.nan, dtype=np.float32)
            ui = b.unidad.map(self.uid).to_numpy()
            ti = b.id_tiempo.to_numpy()
            vals = np.column_stack([np.log1p(b.y), np.log1p(b.y_vec.fillna(b.y)), *(b[c] for c in CANALES_LSTM)])
            S[ui, ti] = vals
            # huecos: arrastre hacia adelante por unidad y canal
            for c in range(S.shape[2]):
                x = S[:, :, c]
                mask = np.isnan(x)
                idx = np.where(~mask, np.arange(x.shape[1]), 0)
                np.maximum.accumulate(idx, axis=1, out=idx)
                S[:, :, c] = np.nan_to_num(x[np.arange(x.shape[0])[:, None], idx])
            self._S_raw = S
        en = b.epi_year.isin(anios_ent).to_numpy()
        ui = b.unidad.map(self.uid).to_numpy()[en]
        ti = b.id_tiempo.to_numpy()[en]
        v = self._S_raw[ui, ti]
        self.mu_s, self.sd_s = v.mean(0), v.std(0) + 1e-6
        self._S = (self._S_raw - self.mu_s) / self.sd_s

    def _ventanas(self, df, torch, perm_canal=None, rng=None):
        L = int(self.ctx.cfg["modelos"]["lstm"]["ventana"])
        u = df["unidad"].map(self.uid).to_numpy()
        o = df["id_origen"].to_numpy()
        t = o[:, None] - np.arange(L - 1, -1, -1)[None, :]
        t = np.clip(t, 0, None)
        W = self._S[u[:, None], t].copy()
        if perm_canal is not None:
            W[:, :, perm_canal] = W[rng.permutation(len(W)), :, perm_canal]
        st = self.esc.transformar(df)
        return torch.tensor(W, dtype=torch.float32), torch.tensor(st, dtype=torch.float32)

    def ajustar(self, tr, params, val=None):
        torch = _torch(self.ctx.hilos)
        torch.manual_seed(self.ctx.semilla)
        cfg = self.ctx.cfg["modelos"]["lstm"]
        tr2, va = _separar_parada(tr, val)
        sub = cfg.get("submuestra_municipio")
        if self.ctx.nivel == "municipio" and sub and len(tr2) > sub:
            tr2 = tr2.sample(int(sub), random_state=self.ctx.semilla)
        self._S = None
        self._tensor_series(set(tr2.anio.unique()))
        self.esc = Escalador(self.ESTAT).ajustar(tr2)
        C, H, ns = len(self.CANALES), int(params["oculta"]), len(self.ESTAT)
        drop = float(params["dropout"])

        class Net(torch.nn.Module):
            def __init__(s):
                super().__init__()
                s.rnn = torch.nn.LSTM(C, H, batch_first=True)
                s.est = torch.nn.Sequential(torch.nn.Linear(ns, 16), torch.nn.ReLU())
                s.cab = torch.nn.Sequential(
                    torch.nn.Dropout(drop), torch.nn.Linear(H + 16, 32), torch.nn.ReLU(), torch.nn.Linear(32, 1)
                )

            def forward(s, w, e):
                _, (hN, _) = s.rnn(w)
                return s.cab(torch.cat([hN[-1], s.est(e)], dim=1))

        net = Net()
        self.poi = params["perdida"] == "poisson"
        W, E = self._ventanas(tr2, torch)
        y = torch.tensor(tr2["y"].to_numpy() if self.poi else z_de(tr2["y"]), dtype=torch.float32)
        rng = np.random.default_rng(self.ctx.semilla)

        def lotes():
            idx = rng.permutation(len(y))
            for i in range(0, len(idx), 1024):
                j = torch.as_tensor(idx[i : i + 1024])
                yield (W[j], E[j]), y[j]

        self.net = net

        def ev():
            return mape(va["y"].to_numpy(), self.predecir(va), va["casos"].to_numpy())[0]

        self.net = _entrenar(
            torch, net, lotes, ev, params["lr"], params["wd"], int(cfg["epocas_max"]), params["perdida"], 3
        )
        return self

    def predecir(self, df, perm_canal=None, rng=None):
        torch = _torch(self.ctx.hilos)
        self.net.eval()
        out = []
        with torch.no_grad():
            for i in range(0, len(df), 50000):
                W, E = self._ventanas(df.iloc[i : i + 50000], torch, perm_canal, rng)
                out.append(self.net(W, E).squeeze(-1).numpy())
        o = np.concatenate(out)
        return np.exp(o) if self.poi else de_z(o)


class PLS2(Modelo):
    """Mínimos cuadrados parciales con respuesta múltiple (PLS2; Wold et al. 2001): un solo modelo predice
    z = log1p(tasa EB) en O+1, …, O+4 a la vez a partir de los predictores en O, y se usa la columna del
    horizonte evaluado. Para no filtrar el futuro, solo entran filas cuyos cuatro objetivos caen en los años de
    entrenamiento. Optuna elige el número de componentes."""

    nombre, familia = "pls2", "Estadístico multivariado"
    HS = (1, 2, 3, 4)

    def espacio(self, trial):
        return {"componentes": trial.suggest_int("componentes", 2, 20)}

    def _Y(self, df: pd.DataFrame) -> pd.DataFrame:
        b = self.ctx.panel.base[["unidad", "id_tiempo", "y", "epi_year"]]
        out = df[["unidad", "id_origen"]].reset_index(drop=True)
        for k in self.HS:
            m = b.rename(columns={"y": f"y{k}", "epi_year": f"a{k}"})
            m = m.assign(id_origen=m["id_tiempo"] - k).drop(columns="id_tiempo")
            out = out.merge(m, on=["unidad", "id_origen"], how="left")
        return out

    def ajustar(self, tr, params, val=None):
        from sklearn.cross_decomposition import PLSRegression

        anios = set(tr["anio"].unique())
        Y = self._Y(tr)
        ok = np.ones(len(tr), bool)
        for k in self.HS:
            ok &= Y[f"y{k}"].notna().to_numpy() & Y[f"a{k}"].isin(anios).to_numpy()
        tr2 = tr[ok]
        Yz = np.column_stack([z_de(Y.loc[ok, f"y{k}"].to_numpy()) for k in self.HS])
        self.esc = Escalador(FEATURES).ajustar(tr2)
        X = self.esc.transformar(tr2)
        self.my, self.sy = Yz.mean(0), Yz.std(0) + 1e-9
        nc = int(min(params["componentes"], X.shape[1]))
        self.m = PLSRegression(n_components=nc, scale=False).fit(X, (Yz - self.my) / self.sy)
        self.col = self.HS.index(self.ctx.h)
        return self

    def predecir(self, df):
        p = self.m.predict(self.esc.transformar(df)) * self.sy + self.my
        return de_z(p[:, self.col])

    def explicar(self):
        # VIP (importancia de la variable en la proyección; Wold et al. 2001) y coeficientes por horizonte.
        T, W, Q = self.m.x_scores_, self.m.x_weights_, self.m.y_loadings_
        p, _a = W.shape
        ss = np.sum(T**2, axis=0) * np.sum(Q**2, axis=0)
        wn = (W / np.linalg.norm(W, axis=0)) ** 2
        vip = np.sqrt(p * (wn @ ss) / ss.sum())
        coef = np.asarray(self.m.coef_)
        coef = coef.T if coef.shape[0] != p else coef
        tab = pd.DataFrame({"variable": FEATURES, "vip": vip})
        for j, k in enumerate(self.HS):
            tab[f"coef_h{k}"] = coef[:, j]
        return {"vip": tab}
