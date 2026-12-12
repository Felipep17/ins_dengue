"""Orquestación: descargar → construir silver (validado) → clima → ABT → PostgreSQL."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import time
from collections.abc import Iterator
from pathlib import Path

import duckdb
import geopandas as gpd
import pandas as pd

from ins_dengue.config import Settings
from ins_dengue.domain.epiweek import calendar
from ins_dengue.io.http import Manifest, download
from ins_dengue.quality import checks, contracts
from ins_dengue.schema import all_tables
from ins_dengue.sources import climate_raster, cnpv, dane_population, enso, mgn, sivigila
from ins_dengue.transform import cases

log = logging.getLogger(__name__)
TIMINGS: dict[str, float] = {}


@contextlib.contextmanager
def step(name: str) -> Iterator[None]:
    log.info("▶ %s", name)
    t = time.perf_counter()
    yield
    TIMINGS[name] = round(time.perf_counter() - t, 1)
    log.info("✔ %s (%.1f s)", name, TIMINGS[name])


def save_timings(s: Settings) -> None:
    s.paths.reports.mkdir(parents=True, exist_ok=True)
    f = s.paths.reports / "tiempos.json"
    old = json.loads(f.read_text("utf-8")) if f.is_file() else {}
    old.update(TIMINGS)
    f.write_text(json.dumps(old, indent=2, ensure_ascii=False), "utf-8")


def duck(s: Settings) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"SET memory_limit='{os.environ.get('DUCKDB_MEMORY_LIMIT', '2GB')}'")
    con.execute(f"SET threads={int(os.environ.get('DUCKDB_THREADS', os.cpu_count() or 2))}")
    tmp = s.paths.data_root / ".duckdb_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory='{str(tmp).replace(chr(92), '/')}'")
    return con


def _p(path: Path) -> str:
    return str(path).replace("\\", "/")


# ------------------------------------------------------------------------------------------- descargas
def download_all(s: Settings, only: list[str] | None = None, force: bool = False) -> None:
    s.paths.ensure()
    man = Manifest(s.paths.manifest)
    raw = s.paths.raw
    want = lambda k: not only or k in only
    try:
        if want("enso"):
            with step("descarga ENSO (NOAA)"):
                for key, url in s.section("enso").items():
                    f = download(url, raw / "enso" / url.rsplit("/", 1)[1], force=True)
                    man.record(f"enso/{key}", url, f)
        if want("mgn"):
            with step("descarga MGN"):
                url = s.section("mgn")["url"]
                f = download(url, raw / "mgn" / url.rsplit("/", 1)[1], force=force)
                man.record("mgn", url, f)
        if want("dane"):
            with step("descarga proyecciones DANE"):
                for url in s.section("dane_population")["urls"]:
                    f = download(url, raw / "dane" / url.rsplit("/", 1)[1], force=force)
                    man.record(f"dane/{f.name}", url, f)
        if want("cnpv"):
            with step("descarga NBI CNPV 2018"):
                url = s.section("cnpv")["url"]
                f = download(url, raw / "cnpv" / url.rsplit("/", 1)[1], force=force)
                man.record("cnpv", url, f)
        if want("sivigila"):
            cfg = s.section("sivigila")
            y0, y1 = cfg["years"]
            with step(f"descarga SIVIGILA {y0}-{y1}"):
                for y in range(y0, y1 + 1):  # del más viejo al más reciente
                    for ev in cfg["events"]:
                        url = cfg["url_template"].format(year=y, event=ev)
                        try:
                            f = download(url, raw / "sivigila" / f"Datos_{y}_{ev}.xlsx", force=force)
                            man.record(f"sivigila/{y}_{ev}", url, f)
                        except RuntimeError as e:
                            log.error("%s", e)
    finally:
        man.save()


def climate_raw(s: Settings) -> Path:
    raw = s.section("climate").get("raw", "data/raw/clima")
    return (
        Path(raw)
        if Path(raw).is_absolute()
        else s.paths.raw / "clima"
        if raw == "data/raw/clima"
        else s.paths.data_root / raw
    )


def download_climate(s: Settings, only: list[str] | None = None) -> None:
    from ins_dengue.sources import climate_download

    c = s.section("climate")
    with step("descarga de clima (recortado al extent de Colombia)"):
        climate_download.download_all(
            climate_raw(s), s.climate_sources, c["bbox"], c["start_year"], c["end_year"], only
        )


# ------------------------------------------------------------------------------------------- silver
def _publish(con, s: Settings, name: str, path: Path) -> None:
    contracts.validate(con, contracts.parquet(path), all_tables(s.climate_sources)[name])


def build(s: Settings) -> None:
    s.paths.ensure()
    silver, raw = s.paths.silver, s.paths.raw
    con = duck(s)
    y0, y1 = s.section("sivigila")["years"]

    with step("calendario epidemiológico"):
        cal = calendar(y0, y1)
        cal.to_parquet(silver / "calendario_epi.parquet", index=False)
        _publish(con, s, "calendario_epi", silver / "calendario_epi.parquet")

    with step("municipios (MGN)"):
        src = next((raw / "mgn").glob("*.*"))
        mun = mgn.read_mgn(src)
        mun.to_parquet(silver / "municipios.parquet", index=False)
        _publish(con, s, "municipios", silver / "municipios.parquet")

    with step("casos SIVIGILA"):
        cfg = s.section("sivigila")
        events = {int(k): v for k, v in cfg["events"].items()}
        stamp = silver / "casos_dengue" / ".version"
        for y in range(y0, y1 + 1):
            part = silver / "casos_dengue" / f"anio={y}" / "part.parquet"
            inputs = list((raw / "sivigila").glob(f"Datos_{y}_*.xlsx"))
            fresh = (
                part.is_file()
                and stamp.is_file()
                and stamp.read_text() == sivigila.TRANSFORM_VERSION
                and all(f.stat().st_mtime <= part.stat().st_mtime for f in inputs)
            )
            if not fresh:
                sivigila.build_year(raw / "sivigila", silver / "casos_dengue", y, events)
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(sivigila.TRANSFORM_VERSION)
        _publish(con, s, "casos_dengue", silver / "casos_dengue")

    with step("casos semanales"):
        glob = _p(silver / "casos_dengue" / "*" / "*.parquet")
        cases.build_weekly(
            con,
            glob,
            _p(silver / "municipios.parquet"),
            _p(silver / "calendario_epi.parquet"),
            _p(silver / "casos_semanales.parquet"),
            cfg.get("geography", "residencia"),
            cfg.get("week", "notificacion"),
        )
        _publish(con, s, "casos_semanales", silver / "casos_semanales.parquet")
        unmatched = con.execute(cases.unmatched_sql(glob, _p(silver / "municipios.parquet"))).df()
        unmatched.to_csv(s.paths.reports / "casos_municipio_fuera_mgn.csv", index=False)

    with step("población DANE"):
        frames = [dane_population.read_projection(f) for f in sorted((raw / "dane").glob("*.xlsx"))]
        anual = dane_population.annual(frames)
        anual = anual[anual["cod_mpio"].isin(mun["cod_mpio"])]
        anual.to_parquet(silver / "poblacion_municipal_anual.parquet", index=False)
        _publish(con, s, "poblacion_municipal_anual", silver / "poblacion_municipal_anual.parquet")
        sem = dane_population.weekly(anual, cal)
        grid = mun[["cod_mpio"]].merge(cal[["epi_year", "epi_week"]], how="cross")
        sem = grid.merge(sem, on=["cod_mpio", "epi_year", "epi_week"], how="left")
        sem["existe"] = sem["existe"].astype("boolean").fillna(False).astype(bool)
        sem.to_parquet(silver / "poblacion_municipal_semanal.parquet", index=False)
        _publish(con, s, "poblacion_municipal_semanal", silver / "poblacion_municipal_semanal.parquet")

    with step("NBI CNPV 2018"):
        nbi = cnpv.read_nbi(next((raw / "cnpv").glob("*.xlsx")))
        nbi[nbi["cod_mpio"].isin(mun["cod_mpio"])].to_parquet(silver / "nbi_municipal.parquet", index=False)
        _publish(con, s, "nbi_municipal", silver / "nbi_municipal.parquet")

    with step("ENSO semanal"):
        e = enso.build(raw / "enso", cal)
        e.to_parquet(silver / "enso_semanal.parquet", index=False)
        _publish(con, s, "enso_semanal", silver / "enso_semanal.parquet")


def climate(s: Settings) -> dict:
    c = s.section("climate")
    raw = climate_raw(s)
    mun = gpd.read_parquet(s.paths.silver / "municipios.parquet")
    y0, _ = s.section("sivigila")["years"]
    out = {}
    con = duck(s)
    for src, cfg in s.climate_sources.items():
        with step(f"clima {src}: tablas nativas"):
            out[src] = climate_raster.build_source(raw, s.paths.silver, src, cfg, mun, range(y0, c["end_year"] + 1))
            base = s.paths.silver / f"clima_{src}"
            if (base / "semanal").is_dir():
                for name, path in (
                    (f"clima_{src}_pixeles", base / "pixeles.parquet"),
                    (f"clima_{src}_cruce_municipio", base / "cruce_municipio.parquet"),
                    (f"clima_{src}_semanal", base / "semanal"),
                ):
                    _publish(con, s, name, path)
                if src == "agera5":
                    n = checks.tmin_tmax(con, contracts.parquet(base / "semanal"))
                    if n:
                        log.warning("AgERA5: %d semanas-píxel con Tmín > Tmáx + 0.5 °C (artefacto conocido)", n)
    return out


def lake_location(s: Settings, lake_path: str) -> Path:
    """Archivo o carpeta real de una tabla a partir de su ``lake_path`` documental."""
    rel = lake_path.split("<")[0]
    if "<" in lake_path:
        rel = rel.rsplit("/", 1)[0]
    rel = rel.removeprefix("data/")
    return s.paths.data_root / rel


def validate(s: Settings) -> list[str]:
    con = duck(s)
    errs = []
    for name, t in all_tables(s.climate_sources).items():
        path = lake_location(s, t.lake_path)
        if not path.exists():
            errs.append(f"{name}: no existe ({path})")
            continue
        errs += contracts.violations(con, contracts.parquet(path), t)
    return errs


def build_abt(s: Settings, horizons: tuple[int, ...] = (1, 2, 3, 4)) -> dict[str, Path]:
    from ins_dengue.abt.build import build_all
    from ins_dengue.abt.schema import abt_tables

    con = duck(s)
    with step(f"ABT (base + horizontes {list(horizons)})"):
        out = build_all(s.paths.silver, s.paths.gold, s.climate_sources, con, horizons)
        tables = abt_tables(horizons)
        for name, path in out.items():
            contracts.validate(con, contracts.parquet(path / "*.parquet"), tables[name])
    return out


def load_db(s: Settings, include_abt: bool = False) -> dict[str, int]:
    import psycopg

    from ins_dengue.storage import postgres

    tables = all_tables(s.climate_sources)
    counts = {}
    with step("carga a PostgreSQL/PostGIS"), psycopg.connect(postgres.dsn()) as conn:
        for name, t in tables.items():
            path = lake_location(s, t.lake_path)
            if path.exists():
                counts[name] = postgres.load_table(conn, t, path)
        postgres.load_dictionary(conn, tables)
        if include_abt:
            from ins_dengue.abt.schema import abt_tables

            for name, t in abt_tables().items():
                counts[name] = postgres.load_table(conn, t, s.paths.gold / "abt" / name, schema="abt")
    return counts


def status(s: Settings) -> pd.DataFrame:
    rows = []
    for p in sorted(s.paths.silver.glob("*.parquet")) + sorted(s.paths.silver.glob("*/")):
        from ins_dengue.storage.postgres import parquet_rows

        try:
            rows.append((p.name, parquet_rows(p)))
        except Exception:
            rows.append((p.name, None))
    return pd.DataFrame(rows, columns=["tabla", "filas"])


def clean_tmp(s: Settings) -> None:
    shutil.rmtree(s.paths.data_root / ".duckdb_tmp", ignore_errors=True)
