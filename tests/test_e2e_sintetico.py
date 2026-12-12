"""De punta a punta con datos sintéticos: clima diario (NetCDF) → tablas nativas → silver → ABT validado."""

import duckdb
import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import xarray as xr
from shapely.geometry import box

from ins_dengue.abt.build import build_all
from ins_dengue.abt.schema import abt_tables
from ins_dengue.domain.epiweek import calendar
from ins_dengue.quality.contracts import parquet, validate
from ins_dengue.schema import all_tables
from ins_dengue.sources import climate_raster

SOURCES = {
    "imerg": {"res": 0.1, "variables": {"precipitation": {"column": "precip_mm", "agg": "sum"}}},
    "agera5": {
        "res": 0.1,
        "variables": {
            "temp_mean_2m": {"column": "temp_media_c", "agg": "mean"},
            "temp_max_2m": {"column": "temp_max_c", "agg": "mean"},
            "temp_min_2m": {"column": "temp_min_c", "agg": "mean"},
            "dewpoint_temp_2m": {"column": "punto_rocio_c", "agg": "mean"},
            "relative_humidity_2m_max": {"column": "hr_max_pct", "agg": "mean"},
            "relative_humidity_2m_min": {"column": "hr_min_pct", "agg": "mean"},
            "vapour_pressure_deficit_tmax": {"column": "vpd_hpa", "agg": "mean"},
            "reference_evapotranspiration": {"column": "et0_mm", "agg": "sum"},
        },
    },
}
Y0, Y1 = 2007, 2009


def _daily(raw, src, lons, lats, variables, rng):
    for y in range(Y0 - 1, Y1 + 2):
        t = pd.date_range(f"{y}-01-01", f"{y}-12-31", freq="D")
        data = {}
        for v in variables:
            base = {
                "precipitation": 6,
                "temp_mean_2m": 24,
                "temp_max_2m": 30,
                "temp_min_2m": 19,
                "dewpoint_temp_2m": 18,
                "relative_humidity_2m_max": 95,
                "relative_humidity_2m_min": 55,
                "vapour_pressure_deficit_tmax": 15,
                "reference_evapotranspiration": 4,
            }[v]
            arr = base + rng.gamma(2, 1, (len(t), len(lats), len(lons))) - 2
            if v == "precipitation":
                arr = np.clip(arr, 0, None)
            data[v] = (("time", "lat", "lon"), arr.astype("float32"))
        if src == "agera5" and y == Y0:
            data["temp_mean_2m"][1][100:115] = np.nan  # dos semanas sin dato en todos los píxeles: las rellena PCHIP
        (raw / src).mkdir(parents=True, exist_ok=True)
        xr.Dataset(data, coords={"time": t, "lat": lats, "lon": lons}).to_netcdf(raw / src / f"{src}_{y}.nc")


@pytest.fixture(scope="module")
def lake(tmp_path_factory):
    rng = np.random.default_rng(0)
    root = tmp_path_factory.mktemp("lake")
    raw, silver, gold = root / "raw" / "clima", root / "silver", root / "gold"
    silver.mkdir(parents=True)
    polys = {
        "76001": box(-76.6, 3.3, -76.4, 3.5),
        "76111": box(-76.4, 3.3, -76.2, 3.5),
        "76892": box(-76.6, 3.5, -76.4, 3.7),
    }
    mun = gpd.GeoDataFrame(
        {
            "cod_mpio": list(polys),
            "cod_dpto": "76",
            "municipio": ["CALI", "BUGA", "YUMBO"],
            "departamento": "VALLE DEL CAUCA",
        },
        geometry=list(polys.values()),
        crs="EPSG:4326",
    )
    mun["area_km2"] = mun.to_crs("EPSG:9377").area / 1e6
    rp = mun.representative_point()
    mun["lon"], mun["lat"] = rp.x, rp.y
    mun.to_parquet(silver / "municipios.parquet")
    _daily(
        raw,
        "imerg",
        np.round(np.arange(-76.75, -76.05, 0.1), 2),
        np.round(np.arange(3.15, 3.85, 0.1), 2),
        SOURCES["imerg"]["variables"],
        rng,
    )
    _daily(
        raw,
        "agera5",
        np.round(np.arange(-76.8, -76.0, 0.1), 1),
        np.round(np.arange(3.1, 3.9, 0.1), 1),
        SOURCES["agera5"]["variables"],
        rng,
    )
    for src, cfg in SOURCES.items():
        climate_raster.build_source(raw, silver, src, cfg, mun, range(Y0, Y1 + 1))
    cal = calendar(Y0, Y1)
    cal.to_parquet(silver / "calendario_epi.parquet")
    grid = mun[["cod_mpio"]].merge(cal[["epi_year", "epi_week"]], how="cross")
    lam = np.where(grid["cod_mpio"] == "76001", 20, 2)
    cs = grid.assign(
        casos_dengue=rng.poisson(lam),
        casos_dengue_grave=rng.poisson(0.1, len(grid)),
        muertes_dengue=rng.poisson(0.01, len(grid)),
    )
    cs["casos_total"] = cs["casos_dengue"] + cs["casos_dengue_grave"]
    cs.to_parquet(silver / "casos_semanales.parquet")
    pop = grid.assign(pob_total=np.where(grid["cod_mpio"] == "76001", 2.2e6, 1.2e5), prop_urbana=0.9, existe=True)
    pop.loc[(pop.cod_mpio == "76892") & (pop.epi_year == Y0), ["existe", "pob_total"]] = [
        False,
        np.nan,
    ]  # aún no existía
    pop.to_parquet(silver / "poblacion_municipal_semanal.parquet")
    e = cal[["epi_year", "epi_week"]].assign(
        nino12_ssta=0.1,
        nino34_ssta=np.sin(np.arange(len(cal)) / 20),
        oni=0.6,
        mei_v2=0.3,
        enso_estado="nino",
        enso_fase_oficial="nino",
    )
    e.to_parquet(silver / "enso_semanal.parquet")
    pd.DataFrame(
        {
            "cod_mpio": ["76001", "76111"],
            "nbi_total": [10.0, 20.0],
            "nbi_cabecera": 5.0,
            "nbi_rural": 30.0,
            "nbi_miseria": 2.0,
            "nbi_total_servicios": [3.0, 8.0],
        }
    ).to_parquet(silver / "nbi_municipal.parquet")
    out = build_all(silver, gold, SOURCES, duckdb.connect())
    return {"silver": silver, "out": out, "cases": cs}


def test_native_climate_tables_meet_contracts(lake):
    con, tables = duckdb.connect(), all_tables(SOURCES)
    for src in SOURCES:
        base = lake["silver"] / f"clima_{src}"
        validate(con, parquet(base / "semanal"), tables[f"clima_{src}_semanal"])
        validate(con, parquet(base / "cruce_municipio.parquet"), tables[f"clima_{src}_cruce_municipio"])
        w = pd.read_parquet(base / "cruce_municipio.parquet").groupby("cod_mpio")["peso"].sum()
        assert np.allclose(w, 1)


def test_weekly_rain_is_sum_of_days(lake):
    s = pd.read_parquet(lake["silver"] / "clima_imerg" / "semanal" / f"epi_year={Y0}.parquet")
    assert (s["precip_mm_ndays"] == 7).all()
    lon, lat = s["lon"].iloc[0], s["lat"].iloc[0]
    raw = lake["silver"].parent / "raw" / "clima" / "imerg"
    days = xr.concat([xr.open_dataset(raw / f"imerg_{y}.nc")["precipitation"] for y in (Y0 - 1, Y0)], dim="time")
    px = days.sel(lon=lon, lat=lat)
    week1 = float(px.sel(time=slice("2006-12-31", "2007-01-06")).sum())  # la semana 1 de 2007 empieza en 2006
    row = s[(s.lon == lon) & (s.lat == lat) & (s.epi_week == 1)]
    assert row["precip_mm"].iloc[0] == pytest.approx(week1, rel=1e-5)


def test_abt_tables_meet_contracts(lake):
    con = duckdb.connect()
    tables = abt_tables()
    for name, path in lake["out"].items():
        validate(con, parquet(path / "*.parquet"), tables[name])
    base = pd.read_parquet(lake["out"]["abt_base"])
    assert len(base) == 3 * len(calendar(Y0, Y1)) - len(calendar(Y0, Y0))  # 76892 no existía en 2007
    assert (base["temp_media_c_imp"] == 1).sum() > 0  # el hueco se imputó
    assert (
        base["casos_total"].sum()
        == lake["cases"]
        .loc[~((lake["cases"].cod_mpio == "76892") & (lake["cases"].epi_year == Y0)), "casos_total"]
        .sum()
    )


def test_horizon_lags_against_base(lake):
    base = pd.read_parquet(lake["out"]["abt_base"]).set_index(["cod_mpio", "id_tiempo"])
    for h in (1, 4):
        a = pd.read_parquet(lake["out"][f"abt_h{h}"])
        k = a.set_index(["cod_mpio", "id_tiempo"]).index
        for lag in (0, 3):
            src = base.reindex(list(zip(a["cod_mpio"], a["id_tiempo"] - h - lag, strict=True)))
            assert np.allclose(a[f"precip_acum_4s_o{lag}"].to_numpy(), src["precip_acum_4s"].to_numpy(), equal_nan=True)
            assert (a[f"casos_total_o{lag}"].to_numpy() == src["casos_total"].to_numpy()).all()
        assert (base.reindex(k)["casos_total"].to_numpy() == a["casos_total"].to_numpy()).all()
