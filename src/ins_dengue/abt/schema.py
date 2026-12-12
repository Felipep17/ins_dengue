"""Contratos de las 5 tablas del ABT, generados desde el registro de variables (``features.py``)."""

from __future__ import annotations

from ins_dengue.abt.features import FEATURES, ORIGIN_LAGS, PREDICTORS, STATIC, TARGETS, Feature
from ins_dengue.schema import Column, Table

KEYS = ["cod_mpio", "epi_year", "epi_week", "week_start", "id_tiempo", "cod_dpto"]
NULLABLE_GROUPS = {"clima_anomalia"}


def _col(f: Feature, name: str | None = None, desc: str | None = None, origin: str | None = None) -> Column:
    return Column(
        name or f.name,
        f.dtype,
        desc or f.description,
        f.unit,
        nullable=f.nullable or f.group in NULLABLE_GROUPS,
        min=f.min,
        max=f.max,
        pattern=r"^\d{5}$" if f.name == "cod_mpio" else None,
        domain=("nino", "nina", "neutral") if f.name == "enso_estado" else None,
        origin=origin or f.origin,
    )


def base_table() -> Table:
    return Table(
        name="abt_base",
        level="municipal",
        grain="municipio × semana epidemiológica t (todo alineado a t)",
        primary_key=("cod_mpio", "epi_year", "epi_week"),
        source="derivada del data storage (silver): casos, población, NBI, ENSO y clima nativo llevado al municipio",
        description="Base alineada: objetivos, exposición, clima municipal imputado, variables derivadas, ventanas "
        "(solo pasado), anomalías, historia de casos, ENSO y estacionalidad, todo en la semana t. "
        "Excluye municipio-semanas en que el municipio no existía.",
        refresh="`ins-dengue abt` tras actualizar silver",
        module="src/ins_dengue/abt/build.py::build_base",
        lake_path="data/gold/abt/abt_base/epi_year=<año>.parquet",
        columns=tuple(_col(f) for f in FEATURES.values()),
    )


def horizon_table(h: int) -> Table:
    cols = [_col(FEATURES[k]) for k in KEYS]
    cols.append(
        Column(
            "horizonte",
            "INTEGER",
            "Semanas entre el origen (última semana observada) y la semana objetivo",
            "semanas",
            nullable=False,
            min=h,
            max=h,
            origin=f"constante = {h}",
        )
    )
    cols.append(
        Column(
            "id_tiempo_origen",
            "INTEGER",
            "id_tiempo de la semana de origen O = T − horizonte",
            "",
            nullable=False,
            min=0,
            origin="id_tiempo − horizonte",
        )
    )
    cols += [_col(FEATURES[t], desc=f"OBJETIVO en la semana T: {FEATURES[t].description}") for t in TARGETS]
    cols += [_col(FEATURES[c]) for c in STATIC]
    for lag in ORIGIN_LAGS:
        when = "la semana de origen O = T − h" if lag == 0 else f"O − {lag} (= T − {h + lag})"
        for p in PREDICTORS:
            f = FEATURES[p]
            cols.append(
                _col(
                    f,
                    name=f"{p}_o{lag}",
                    desc=f"{f.description} — valor en {when}",
                    origin=f"abt_base.{p} en id_tiempo − {h + lag}",
                )
            )
    return Table(
        name=f"abt_h{h}",
        level="municipal",
        grain=f"municipio × semana objetivo T (pronóstico a {h} semana{'s' if h > 1 else ''})",
        primary_key=("cod_mpio", "epi_year", "epi_week"),
        source="derivada de abt_base",
        description=f"Pronóstico directo a {h} semana(s): objetivos en T; predictores observados en el origen "
        f"O = T − {h} y en las 3 semanas anteriores (sufijos _o0 … _o3). Sin información posterior a O.",
        module="src/ins_dengue/abt/build.py::horizon_sql",
        lake_path=f"data/gold/abt/abt_h{h}/epi_year=<año>.parquet",
        columns=tuple(cols),
    )


def abt_tables(horizons=(1, 2, 3, 4)) -> dict[str, Table]:
    out = {"abt_base": base_table()}
    out.update({f"abt_h{h}": horizon_table(h) for h in horizons})
    return out
