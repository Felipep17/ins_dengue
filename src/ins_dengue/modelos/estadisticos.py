"""Modelos estadísticos y compartimental sobre z = log1p(tasa EB).

* GLMM espacio-temporal: z = Xβ + u_i + s_w + δ_{r,w} + ε, con u ~ CAR de Leroux, s ~ RW2 cíclico (52 semanas) y
  δ_r ~ RW2 cíclico por región (interacción tipo II, Knorr-Held 2000). Modo posterior por mínimos cuadrados
  penalizados; τ_u, ρ, τ_s, τ_st por Optuna minimizando el MAPE. Con la tasa EB (continua) la verosimilitud es
  gaussiana en log1p: la binomial negativa del marco original exige conteos.
* Tipo INLA: el mismo modelo latente gaussiano; θ = (τ_u, ρ, τ_s, τ_st, σ²) por verosimilitud marginal (exacta en el
  caso gaussiano, Rue et al. 2009), promedio bayesiano de los 3 mejores θ y predictiva posterior por simulación.
* GTWR: ridge local por unidad con núcleo bicuadrado adaptativo × decaimiento temporal (Huang et al. 2010).
* TSIR departamental + intensidad espacial municipal (Finkenstädt y Grenfell 2000; Amaral et al. 2023), con el
  reparto municipal contraído hacia el peso poblacional (Bayes empírico) y la tasa EB final por semana.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import scipy.linalg as sla
import scipy.sparse as sp
from scipy import stats

from ins_dengue.abt.eb import eb_global
from ins_dengue.modelos.base import Contexto, Escalador, Modelo, de_z, z_de
from ins_dengue.modelos.panel import CLIMA, DINAMICAS, ENSO

LIN = DINAMICAS + CLIMA + ENSO  # parte fija (las estáticas quedan fuera: las absorbe u_i; Hodges y Reich 2010)
NW = 52
EPS = 1e-4


def _rw2_ciclico(n: int = NW) -> np.ndarray:
    d = np.zeros((n, n))
    for i in range(n):
        d[i, i], d[i, (i + 1) % n], d[i, (i + 2) % n] = 1, -2, 1
    return d.T @ d


class _Latente:
    """Estructura compartida por el GLMM y el tipo INLA."""

    _no_guardar = ("AtA",)  # solo sirve para ajustar; no va en el .joblib

    def __init__(self, ctx: Contexto):
        self.ctx = ctx
        uni = ctx.panel.unidades
        self.uid = {u: i for i, u in enumerate(uni.unidad)}
        self.regiones = sorted(uni.region.astype(str).unique())
        self.rid = {r: i for i, r in enumerate(self.regiones)}
        self.reg_de = dict(zip(uni.unidad, uni.region.astype(str), strict=True))
        U = len(self.uid)
        W = np.zeros((U, U))
        for u, vs in ctx.panel.vecinos.items():
            for v in vs:
                if u in self.uid and v in self.uid:
                    W[self.uid[u], self.uid[v]] = W[self.uid[v], self.uid[u]] = 1
        self.Rcar = np.diag(W.sum(1)) - W
        self.lam = np.clip(np.linalg.eigvalsh(self.Rcar), 0, None)
        self.K = _rw2_ciclico()
        self.kap = np.clip(np.linalg.eigvalsh(self.K), 0, None)
        self.U, self.R = U, len(self.regiones)

    def disenio(self, df: pd.DataFrame, esc: Escalador) -> sp.csr_matrix:
        n = len(df)
        X = np.column_stack([np.ones(n), esc.transformar(df)])
        p = X.shape[1]
        ui = df["unidad"].map(self.uid).to_numpy()
        wi = np.minimum(df["semana"].to_numpy(), NW) - 1
        ri = df["unidad"].map(self.reg_de).map(self.rid).to_numpy()
        rows = np.arange(n)
        one = np.ones(n)
        Uind = sp.csr_matrix((one, (rows, ui)), shape=(n, self.U))
        Sind = sp.csr_matrix((one, (rows, wi)), shape=(n, NW))
        Dind = sp.csr_matrix((one, (rows, ri * NW + wi)), shape=(n, self.R * NW))
        self.p = p
        return sp.hstack([sp.csr_matrix(X), Uind, Sind, Dind], format="csr")

    def Q(self, tu: float, rho: float, ts: float, tst: float, tb: float = 1e-3) -> np.ndarray:
        p, U, R = self.p, self.U, self.R
        m = p + U + NW + R * NW
        Q = np.zeros((m, m))
        Q[:p, :p] = tb * np.eye(p)
        Q[p : p + U, p : p + U] = tu * (rho * self.Rcar + (1 - rho) * np.eye(U))
        o = p + U
        Ks = self.K + EPS * np.eye(NW)
        Q[o : o + NW, o : o + NW] = ts * Ks
        o += NW
        for r in range(R):
            Q[o + r * NW : o + (r + 1) * NW, o + r * NW : o + (r + 1) * NW] = tst * Ks
        return Q

    def logdetQ(self, tu, rho, ts, tst, tb=1e-3) -> float:
        p, U, R = self.p, self.U, self.R
        ld = p * np.log(tb) + U * np.log(tu) + np.sum(np.log(rho * self.lam + 1 - rho))
        lk = np.sum(np.log(self.kap + EPS))
        return float(ld + NW * np.log(ts) + lk + R * (NW * np.log(tst) + lk))

    def preparar(self, tr: pd.DataFrame) -> None:
        self.esc = Escalador(LIN).ajustar(tr)
        A = self.disenio(tr, self.esc)
        z = z_de(tr["y"].to_numpy())
        self.AtA = (A.T @ A).toarray()
        self.Atz = np.asarray(A.T @ z).ravel()
        self.ztz = float(z @ z)
        self.n = len(z)
        X = A[:, : self.p].toarray()
        beta, *_ = np.linalg.lstsq(X, z, rcond=None)
        self.s2_ols = float(np.mean((z - X @ beta) ** 2))

    def resolver(self, tu, rho, ts, tst, s2):
        M = self.AtA / s2 + self.Q(tu, rho, ts, tst)
        cf = sla.cho_factor(M, lower=True, check_finite=False)
        x = sla.cho_solve(cf, self.Atz / s2, check_finite=False)
        return x, cf, M

    def lml(self, tu, rho, ts, tst, s2) -> tuple[float, np.ndarray, tuple]:
        x, cf, _ = self.resolver(tu, rho, ts, tst, s2)
        b = self.Atz / s2
        logdetM = 2 * np.sum(np.log(np.diag(cf[0])))
        v = 0.5 * self.logdetQ(tu, rho, ts, tst) - 0.5 * logdetM - 0.5 * self.n * np.log(2 * np.pi * s2)
        v -= 0.5 * (self.ztz / s2 - b @ x)
        return float(v), x, cf

    def coeficientes(self, x: np.ndarray, cf) -> pd.DataFrame:
        p = self.p
        E = np.zeros((len(x), p))
        E[np.arange(p), np.arange(p)] = 1
        cov = sla.cho_solve(cf, E, check_finite=False)[:p]
        se = np.sqrt(np.clip(np.diag(cov[:, :p]), 0, None))
        b = x[:p]
        zst = b / se
        return pd.DataFrame(
            {
                "variable": ["intercepto", *LIN],
                "beta": b,
                "ee": se,
                "razon": np.exp(b),
                "ic_lo": np.exp(b - 1.96 * se),
                "ic_hi": np.exp(b + 1.96 * se),
                "p": 2 * stats.norm.sf(np.abs(zst)),
            }
        ).iloc[1:]


class GLMM(Modelo):
    nombre, familia = "glmm_car_rw2", "Estadístico espacio-temporal"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.lat = _Latente(ctx)
        self._prep_key = None

    def espacio(self, trial) -> dict:
        return {
            "tu": trial.suggest_float("tu", 1e-2, 1e3, log=True),
            "rho": trial.suggest_float("rho", 0.05, 0.99),
            "ts": trial.suggest_float("ts", 1e-1, 1e5, log=True),
            "tst": trial.suggest_float("tst", 1e-1, 1e5, log=True),
        }

    def ajustar(self, tr, params, val=None):
        key = (len(tr), int(tr["id_obj"].sum() % 1_000_003))
        if key != self._prep_key:
            self.lat.preparar(tr)
            self._prep_key = key
        s2 = self.lat.s2_ols
        self.x, self.cf, _ = self.lat.resolver(params["tu"], params["rho"], params["ts"], params["tst"], s2)
        self.s2 = s2
        return self

    def predecir(self, df):
        A = self.lat.disenio(df, self.lat.esc)
        return de_z(A @ self.x)

    def explicar(self):
        lat = self.lat
        u = self.x[lat.p : lat.p + lat.U]
        return {
            "coeficientes": self.lat.coeficientes(self.x, self.cf),
            "riesgo_basal": pd.DataFrame({"unidad": list(lat.uid), "u": u}),
        }


class TipoINLA(Modelo):
    nombre, familia = "inla", "Estadístico bayesiano"
    criterio = "logml"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.lat = _Latente(ctx)
        self._prep_key = None

    def espacio(self, trial) -> dict:
        return {
            "tu": trial.suggest_float("tu", 1e-2, 1e3, log=True),
            "rho": trial.suggest_float("rho", 0.05, 0.99),
            "ts": trial.suggest_float("ts", 1e-1, 1e5, log=True),
            "tst": trial.suggest_float("tst", 1e-1, 1e5, log=True),
            "s2f": trial.suggest_float("s2f", 0.3, 1.5),  # σ² = s2f × varianza residual de MCO
        }

    def _prep(self, tr):
        key = (len(tr), int(tr["id_obj"].sum() % 1_000_003))
        if key != self._prep_key:
            self.lat.preparar(tr)
            self._prep_key = key

    def ajustar(self, tr, params, val=None):
        """``params``: {"thetas": [θ...], "pesos": [...]} (BMA) o un θ suelto (durante Optuna)."""
        self._prep(tr)
        thetas = params.get("thetas") or [params]
        pesos = params.get("pesos") or [1.0]
        self.fits = []
        for th in thetas:
            s2 = th["s2f"] * self.lat.s2_ols
            v, x, cf = self.lat.lml(th["tu"], th["rho"], th["ts"], th["tst"], s2)
            self.fits.append((x, cf, s2, v))
        self.pesos = np.asarray(pesos, float) / np.sum(pesos)
        return self

    def logml(self) -> float:
        return self.fits[0][3]

    def _muestras(self, df, n=None):
        n = n or int(self.ctx.cfg["modelos"]["inla"].get("muestras", 400))
        rng = np.random.default_rng(self.ctx.semilla)
        A = self.lat.disenio(df, self.lat.esc)
        out = []
        for (x, cf, s2, _), w in zip(self.fits, self.pesos, strict=True):
            k = max(1, round(n * w))
            L = np.tril(cf[0])
            eps = rng.standard_normal((len(x), k))
            dx = sla.solve_triangular(L.T, eps, lower=False, check_finite=False)
            eta = (A @ (x[:, None] + dx)) + rng.normal(0, np.sqrt(s2), (A.shape[0], k))
            out.append(eta)
        return np.hstack(out)

    def predecir(self, df):
        eta = np.zeros(len(df))
        for (x, _, _, _), w in zip(self.fits, self.pesos, strict=True):
            eta += w * (self.lat.disenio(df, self.lat.esc) @ x)
        return de_z(eta)

    def intervalos(self, df):
        out = {}
        for i in range(0, len(df), 20000):
            e = de_z(self._muestras(df.iloc[i : i + 20000]))
            for a in (0.80, 0.95):
                t = int(a * 100)
                out.setdefault(f"lo{t}", []).append(np.quantile(e, (1 - a) / 2, axis=1))
                out.setdefault(f"hi{t}", []).append(np.quantile(e, (1 + a) / 2, axis=1))
        return pd.DataFrame({k: np.concatenate(v) for k, v in out.items()})

    def explicar(self):
        # Posterior de β como mezcla de las gaussianas de cada θ.
        tabs = [self.lat.coeficientes(x, cf) for x, cf, _, _ in self.fits]
        w = self.pesos
        b = sum(wi * t["beta"].to_numpy() for wi, t in zip(w, tabs, strict=True))
        var = (
            sum(wi * (t["ee"].to_numpy() ** 2 + t["beta"].to_numpy() ** 2) for wi, t in zip(w, tabs, strict=True))
            - b**2
        )
        se = np.sqrt(np.clip(var, 0, None))
        t = tabs[0].copy()
        t["beta"], t["ee"] = b, se
        t["razon"], t["ic_lo"], t["ic_hi"] = np.exp(b), np.exp(b - 1.96 * se), np.exp(b + 1.96 * se)
        t["p"] = 2 * stats.norm.sf(np.abs(b / se))
        lat = self.lat
        u = sum(wi * f[0][lat.p : lat.p + lat.U] for wi, f in zip(w, self.fits, strict=True))
        return {"coeficientes": t, "riesgo_basal": pd.DataFrame({"unidad": list(lat.uid), "u": u})}


class GTWR(Modelo):
    nombre, familia = "gtwr", "Estadístico local"

    def espacio(self, trial):
        kmax = 80 if self.ctx.nivel == "municipio" else 15
        kmin = 10 if self.ctx.nivel == "municipio" else 4
        return {
            "k": trial.suggest_int("k", kmin, kmax),
            "bt": trial.suggest_float("bt", 26, 520, log=True),
            "lam": trial.suggest_float("lam", 1e-3, 1e2, log=True),
        }

    def ajustar(self, tr, params, val=None):
        cols = self.ctx.cfg["modelos"]["gtwr"]["variables"]
        self.esc = Escalador(cols).ajustar(tr)
        uni = self.ctx.panel.unidades.set_index("unidad")
        X = np.column_stack([np.ones(len(tr)), self.esc.transformar(tr)])
        z = z_de(tr["y"].to_numpy())
        t = tr["id_obj"].to_numpy(float)
        u = tr["unidad"].to_numpy()
        orden = np.argsort(u, kind="stable")
        u_s = u[orden]
        cortes = np.flatnonzero(np.r_[True, u_s[1:] != u_s[:-1], True])
        idx = {u_s[cortes[i]]: orden[cortes[i] : cortes[i + 1]] for i in range(len(cortes) - 1)}
        ent = np.array(list(idx))
        lat0 = np.deg2rad(uni["lat"].mean())
        xy_all = uni[["lon", "lat"]].to_numpy() * [np.cos(lat0), 1.0]
        pos = {c: i for i, c in enumerate(uni.index)}
        xy_ent = xy_all[[pos[c] for c in ent]]
        k, bt, lam = int(params["k"]), float(params["bt"]), float(params["lam"])
        tref = t.max()
        wt = np.exp(-(tref - t) / bt)
        pen = lam * np.eye(X.shape[1])
        pen[0, 0] = 0
        self.beta, self.tval = {}, {}
        kk = min(k, len(ent))
        for c in uni.index:
            d = np.hypot(*(xy_ent - xy_all[pos[c]]).T)
            near = np.argpartition(d, kk - 1)[:kk]
            b = max(d[near].max(), 1e-6) * 1.0001
            rows, ws = [], []
            for j in near:
                ws_ = (1 - (d[j] / b) ** 2) ** 2
                r = idx[ent[j]]
                rows.append(r)
                ws.append(ws_ * wt[r])
            r = np.concatenate(rows)
            w = np.concatenate(ws)
            Xr, zr = X[r], z[r]
            XtW = Xr.T * w
            Mi = XtW @ Xr + pen
            try:
                bi = np.linalg.solve(Mi, XtW @ zr)
                res = zr - Xr @ bi
                s2 = float(np.sum(w * res**2) / max(np.sum(w) - X.shape[1], 1))
                se = np.sqrt(np.clip(np.diag(np.linalg.inv(Mi)) * s2, 1e-12, None))
            except np.linalg.LinAlgError:
                bi, se = np.zeros(X.shape[1]), np.ones(X.shape[1])
            self.beta[c], self.tval[c] = bi, bi / se
        self.cols = cols
        return self

    def predecir(self, df):
        X = np.column_stack([np.ones(len(df)), self.esc.transformar(df)])
        B = np.vstack([self.beta[c] for c in df["unidad"]])
        return de_z(np.sum(X * B, axis=1))

    def explicar(self):
        names = ["intercepto", *self.cols]
        b = pd.DataFrame.from_dict(self.beta, orient="index", columns=names)
        t = pd.DataFrame.from_dict(self.tval, orient="index", columns=names)
        b.index.name = t.index.name = "unidad"
        return {"beta_local": b.reset_index(), "t_local": t.reset_index()}


# ---------------------------------------------------------------- TSIR
def series_dpto(ctx: Contexto, excluir: set[str] | None = None) -> pd.DataFrame:
    """Serie semanal departamental (casos, población, lluvia y temperatura de 8 semanas ponderadas por población)."""
    if ctx.nivel == "departamento":
        b = ctx.panel.base.rename(columns={"unidad": "dpto"})
        if excluir:
            b = b[~b.dpto.isin(excluir)]
        return b[["dpto", "id_tiempo", "casos", "pob", "precip_acum_8s", "temp_media_8s"]].copy()
    b = ctx.panel.base.merge(ctx.panel.unidades[["unidad", "cod_dpto"]], on="unidad")
    if excluir:
        b = b[~b.unidad.isin(excluir)]
    b = b.assign(_pr=b.precip_acum_8s * b.pob, _te=b.temp_media_8s * b.pob)
    g = b.groupby(["cod_dpto", "id_tiempo"], as_index=False)[["casos", "pob", "_pr", "_te"]].sum()
    g["precip_acum_8s"], g["temp_media_8s"] = g._pr / g.pob, g._te / g.pob
    return g.rename(columns={"cod_dpto": "dpto"}).drop(columns=["_pr", "_te"])


class TSIR(Modelo):
    nombre, familia = "tsir", "Mecanístico (compartimental)"
    _no_guardar = ("serie",)  # predecir rehace la serie desde el panel

    def espacio(self, trial):
        p = {"kappa": trial.suggest_float("kappa", 1.0, 60.0, log=True)}
        if self.ctx.nivel == "municipio":
            p["L"] = trial.suggest_int("L", 4, 52)
            p["k2"] = trial.suggest_float("k2", 1.0, 2000.0, log=True)
        return p

    @staticmethod
    def _armonicos(w):
        a = 2 * np.pi * np.asarray(w) / 52.18
        return np.column_stack([np.sin(a), np.cos(a), np.sin(2 * a), np.cos(2 * a)])

    def _prep_serie(self, s: pd.DataFrame, kappa: float) -> pd.DataFrame:
        s = s.sort_values(["dpto", "id_tiempo"]).copy()
        s["c52"] = s.groupby("dpto")["casos"].transform(lambda x: x.rolling(52, min_periods=1).sum())
        s["frac_s"] = np.clip(1 - kappa * s.c52 / s.pob, 0.01, 1)
        s["logI"] = np.log1p(s.casos)
        return s

    def ajustar(self, tr, params, val=None):
        ctx = self.ctx
        self.kappa = float(params["kappa"])
        anios = set(tr["anio"].unique())
        excl = set(ctx.unidades) - set(tr["unidad"].unique())
        s = self._prep_serie(series_dpto(ctx, excl), self.kappa)
        _, sem = _sem(ctx, s.id_tiempo.to_numpy())
        s["sem"] = sem
        s["anio"] = _sem(ctx, s.id_tiempo.to_numpy())[0]
        nx = s.groupby("dpto").shift(-1)
        d = s.assign(y1=nx["logI"], sem1=nx["sem"], anio1=nx["anio"]).dropna(subset=["y1"])
        d = d[d.anio1.isin(anios)]
        self.cl_mu = d[["precip_acum_8s", "temp_media_8s"]].mean().to_numpy()
        self.cl_sd = d[["precip_acum_8s", "temp_media_8s"]].std().to_numpy() + 1e-9
        self.dptos = sorted(d.dpto.unique())
        X, names = self._X(d, d["sem1"].to_numpy())
        y = d["y1"].to_numpy()
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        res = y - X @ beta
        dof = max(len(y) - X.shape[1], 1)
        s2 = float(res @ res / dof)
        cov = s2 * np.linalg.pinv(X.T @ X)
        self.beta, self.se, self.names = beta, np.sqrt(np.clip(np.diag(cov), 0, None)), names
        self.max_hist = d.groupby("dpto")["casos"].max().to_dict()
        self.serie = s
        if ctx.nivel == "municipio":
            self.L, self.k2 = int(params["L"]), float(params["k2"])
        return self

    def _X(self, d, sem_obj):
        D = np.column_stack([(d["dpto"].to_numpy() == k).astype(float) for k in self.dptos])
        cl = (d[["precip_acum_8s", "temp_media_8s"]].to_numpy() - self.cl_mu) / self.cl_sd
        X = np.column_stack([D, self._armonicos(sem_obj), d["logI"].to_numpy(), np.log(d["frac_s"].to_numpy()), cl])
        names = [f"dpto_{k}" for k in self.dptos] + ["sen1", "cos1", "sen2", "cos2"]
        names += ["log I_t (α)", "log S_t/N_t (γ)", "lluvia 8 sem.", "temperatura 8 sem."]
        return X, names

    def _iterar(self, origen: pd.DataFrame, h: int) -> np.ndarray:
        """origen: filas (dpto, id_origen) con logI, frac_s, clima, c52, pob → casos en O + h."""
        nd = len(self.dptos)
        b = self.beta
        dmap = {k: i for i, k in enumerate(self.dptos)}
        a_d = np.array([b[dmap[k]] if k in dmap else np.mean(b[:nd]) for k in origen["dpto"]])
        cl = (origen[["precip_acum_8s", "temp_media_8s"]].to_numpy() - self.cl_mu) / self.cl_sd
        logI = origen["logI"].to_numpy().copy()
        c52 = origen["c52"].to_numpy().copy()
        pob = origen["pob"].to_numpy()
        cap = np.array(
            [2 * self.max_hist.get(k, np.expm1(li) * 4 + 10) for k, li in zip(origen["dpto"], logI, strict=True)]
        )
        t0 = origen["id_origen"].to_numpy()
        for step in range(1, h + 1):
            _, sem = _sem(self.ctx, t0 + step)
            fs = np.clip(1 - self.kappa * c52 / pob, 0.01, 1)
            eta = (
                a_d
                + self._armonicos(sem) @ b[nd : nd + 4]
                + b[nd + 4] * logI
                + b[nd + 5] * np.log(fs)
                + cl @ b[nd + 6 :]
            )
            I = np.minimum(np.expm1(eta), cap)
            c52 = c52 + I - c52 / 52
            logI = np.log1p(I)
        return np.expm1(logI)

    def _dpto_pred(self, df: pd.DataFrame) -> pd.DataFrame:
        ctx = self.ctx
        s = self._prep_serie(series_dpto(ctx), self.kappa)  # observado completo en el origen
        dcol = "unidad" if ctx.nivel == "departamento" else "cod_dpto"
        if ctx.nivel == "municipio":
            df = df.merge(ctx.panel.unidades[["unidad", "cod_dpto"]], on="unidad", how="left")
        o = df[[dcol, "id_origen", "h"]].drop_duplicates().rename(columns={dcol: "dpto"})
        o = o.merge(s.rename(columns={"id_tiempo": "id_origen"}), on=["dpto", "id_origen"], how="left")
        o["casos_pred"] = self._iterar(o, int(o["h"].iloc[0]))
        return o[["dpto", "id_origen", "casos_pred"]]

    def predecir(self, df):
        ctx = self.ctx
        dp = self._dpto_pred(df)
        if ctx.nivel == "departamento":
            m = df.merge(dp.rename(columns={"dpto": "unidad"}), on=["unidad", "id_origen"], how="left")
            casos = m["casos_pred"].to_numpy()
        else:
            b = ctx.panel.base.merge(ctx.panel.unidades[["unidad", "cod_dpto"]], on="unidad")
            b = b.sort_values(["unidad", "id_tiempo"])
            b["cL"] = b.groupby("unidad")["casos"].transform(lambda x: x.rolling(self.L, min_periods=1).sum())
            b["cLd"] = b.groupby(["cod_dpto", "id_tiempo"])["cL"].transform("sum")
            b["pob_d"] = b.groupby(["cod_dpto", "id_tiempo"])["pob"].transform("sum")
            b["share"] = (b.cL + self.k2 * b.pob / b.pob_d) / (b.cLd + self.k2)
            m = df.merge(ctx.panel.unidades[["unidad", "cod_dpto"]], on="unidad", how="left")
            m = m.merge(
                b[["unidad", "id_tiempo", "share"]].rename(columns={"id_tiempo": "id_origen"}),
                on=["unidad", "id_origen"],
                how="left",
            )
            m = m.merge(dp.rename(columns={"dpto": "cod_dpto"}), on=["cod_dpto", "id_origen"], how="left")
            casos = (m["casos_pred"] * m["share"]).to_numpy()
        pob = df["pob"].to_numpy()
        tmp = pd.DataFrame({"c": np.nan_to_num(casos), "p": pob, "t": df["id_obj"].to_numpy()})
        return eb_global(tmp, cases="c", pop="p", by="t").to_numpy()

    def explicar(self):
        nd = len(self.dptos)
        sl = slice(nd + 4, None)
        b, se = self.beta[sl], self.se[sl]
        zz = b / np.where(se > 0, se, np.nan)
        return {
            "coeficientes": pd.DataFrame(
                {"variable": self.names[sl], "beta": b, "ee": se, "p": 2 * stats.norm.sf(np.abs(zz))}
            )
        }


def _sem(ctx: Contexto, t: np.ndarray):
    from ins_dengue.modelos.panel import semana_epi

    if "_cal" not in ctx.extra:
        ctx.extra["_cal"] = ctx.panel.base[["id_tiempo", "epi_year", "epi_week"]].drop_duplicates("id_tiempo")
    return semana_epi(np.asarray(t), ctx.extra["_cal"])
