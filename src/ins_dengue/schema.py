"""Contratos de datos: la fuente de verdad de cada tabla del data storage.

Cada columna declara tipo, unidad, reglas y **origen** (campo de la fuente o fórmula). De aquí salen la
validación bloqueante (``quality/contracts.py``), el diccionario (``docs/DICCIONARIO_DATOS.md``), los
comentarios de PostgreSQL y el diagrama entidad-relación.
"""

from __future__ import annotations

from dataclasses import dataclass

PG_TYPES = {
    "VARCHAR": "text",
    "SMALLINT": "smallint",
    "TINYINT": "smallint",
    "INTEGER": "integer",
    "BIGINT": "bigint",
    "FLOAT": "real",
    "DOUBLE": "double precision",
    "DATE": "date",
    "TIMESTAMP": "timestamp",
    "BOOLEAN": "boolean",
    "GEOMETRY": "geometry(MultiPolygon,4326)",
}


@dataclass(frozen=True)
class Column:
    name: str
    dtype: str
    description: str
    unit: str = ""
    nullable: bool = True
    min: float | None = None
    max: float | None = None
    domain: tuple | None = None
    pattern: str | None = None
    origin: str = ""

    @property
    def pg_type(self) -> str:
        return PG_TYPES[self.dtype]

    def rule(self) -> str:
        parts = [] if self.nullable else ["no nulo"]
        if self.min is not None:
            parts.append(f"≥ {self.min:g}")
        if self.max is not None:
            parts.append(f"≤ {self.max:g}")
        if self.domain:
            parts.append("∈ {" + ", ".join(str(d) for d in self.domain) + "}")
        if self.pattern:
            parts.append(f"patrón `{self.pattern}`")
        return ", ".join(parts) or "—"


@dataclass(frozen=True)
class Table:
    name: str
    level: str  # caso | municipal | nacional | raster
    grain: str
    primary_key: tuple[str, ...]
    source: str
    description: str
    columns: tuple[Column, ...]
    urls: tuple[str, ...] = ()
    raw_files: str = ""
    module: str = ""
    lake_path: str = ""
    refresh: str = ""
    notes: tuple[str, ...] = ()

    @property
    def names(self) -> list[str]:
        return [c.name for c in self.columns]

    def column(self, name: str) -> Column:
        for c in self.columns:
            if c.name == name:
                return c
        raise KeyError(f"{self.name} no tiene la columna {name}")


C = Column
MPIO = C(
    "cod_mpio",
    "VARCHAR",
    "Código DIVIPOLA del municipio (5 dígitos)",
    nullable=False,
    pattern=r"^\d{5}$",
    origin="DIVIPOLA",
)
YEAR = C(
    "epi_year", "SMALLINT", "Año epidemiológico MMWR", nullable=False, min=2005, max=2100, origin="calendario MMWR"
)
WEEK = C(
    "epi_week",
    "TINYINT",
    "Semana epidemiológica MMWR (domingo-sábado)",
    nullable=False,
    min=1,
    max=53,
    origin="calendario MMWR",
)
LON = C(
    "lon",
    "DOUBLE",
    "Longitud del centro del píxel nativo (WGS84)",
    "grados",
    nullable=False,
    min=-180,
    max=180,
    origin="rejilla nativa de la fuente",
)
LAT = C(
    "lat",
    "DOUBLE",
    "Latitud del centro del píxel nativo (WGS84)",
    "grados",
    nullable=False,
    min=-90,
    max=90,
    origin="rejilla nativa de la fuente",
)

MUNICIPIOS = Table(
    "municipios",
    "municipal",
    "un municipio",
    ("cod_mpio",),
    "DANE — Marco Geoestadístico Nacional (MGN), nivel municipio",
    "Polígonos municipales (WGS84) con atributos; la llave espacial de todo el storage.",
    (
        MPIO,
        C(
            "cod_dpto",
            "VARCHAR",
            "Código DIVIPOLA del departamento",
            nullable=False,
            pattern=r"^\d{2}$",
            origin="MGN.DPTO_CCDGO",
        ),
        C("municipio", "VARCHAR", "Nombre del municipio", nullable=False, origin="MGN.MPIO_CNMBR"),
        C("departamento", "VARCHAR", "Nombre del departamento", nullable=False, origin="MGN.DPT_CNMBR / DPTO_CNMBR"),
        C(
            "area_km2",
            "DOUBLE",
            "Área del municipio en EPSG:9377 (MAGNA-SIRGAS origen nacional)",
            "km²",
            nullable=False,
            min=0,
            origin="geometry → EPSG:9377 → area / 1e6",
        ),
        C(
            "lon",
            "DOUBLE",
            "Longitud del punto representativo (dentro del polígono)",
            "grados",
            nullable=False,
            origin="representative_point()",
        ),
        C(
            "lat",
            "DOUBLE",
            "Latitud del punto representativo",
            "grados",
            nullable=False,
            origin="representative_point()",
        ),
        C("geometry", "GEOMETRY", "Polígono municipal (EPSG:4326)", nullable=False, origin="MGN, reproyectado a WGS84"),
    ),
    module="src/ins_dengue/sources/mgn.py",
    lake_path="data/silver/municipios.parquet",
    refresh="anual (MGN)",
)

CALENDARIO = Table(
    "calendario_epi",
    "nacional",
    "una semana epidemiológica",
    ("epi_year", "epi_week"),
    "Regla MMWR (CDC), la que usa el INS",
    "Calendario de semanas epidemiológicas con fechas e índice consecutivo.",
    (
        YEAR,
        WEEK,
        C("week_start", "DATE", "Domingo que abre la semana", nullable=False, origin="regla MMWR"),
        C("week_end", "DATE", "Sábado que cierra la semana", nullable=False, origin="week_start + 6 días"),
        C("week_index", "INTEGER", "Índice consecutivo (0 = 2007-W01)", nullable=False, min=0, origin="orden"),
    ),
    module="src/ins_dengue/domain/epiweek.py",
    lake_path="data/silver/calendario_epi.parquet",
)

CASOS = Table(
    "casos_dengue",
    "caso",
    "un caso notificado",
    (),
    "INS — SIVIGILA, microdatos públicos (eventos 210, 220, 580)",
    "Registro individual limpio. Sin datos que identifiquen a la persona.",
    (
        C("cod_eve", "SMALLINT", "Código del evento", nullable=False, domain=(210, 220, 580), origin="COD_EVE"),
        C(
            "evento",
            "VARCHAR",
            "Nombre del evento",
            nullable=False,
            domain=("dengue", "dengue_grave", "mortalidad_dengue"),
            origin="config: sivigila.events",
        ),
        C("anio_archivo", "SMALLINT", "Año del archivo publicado", nullable=False, origin="nombre del archivo"),
        C("fec_not", "DATE", "Fecha de notificación", origin="FEC_NOT"),
        C("ini_sin", "DATE", "Fecha de inicio de síntomas", origin="INI_SIN"),
        C(
            "epi_year",
            "SMALLINT",
            "Año epidemiológico de notificación",
            nullable=False,
            min=2006,
            max=2100,
            origin="ANO",
        ),
        C(
            "epi_week",
            "TINYINT",
            "Semana epidemiológica de notificación",
            nullable=False,
            min=1,
            max=53,
            origin="SEMANA",
        ),
        C(
            "epi_year_sintomas",
            "SMALLINT",
            "Año epidemiológico de inicio de síntomas",
            min=2005,
            max=2100,
            origin="MMWR(INI_SIN)",
        ),
        C(
            "epi_week_sintomas",
            "TINYINT",
            "Semana epidemiológica de inicio de síntomas",
            min=1,
            max=53,
            origin="MMWR(INI_SIN)",
        ),
        C(
            "edad_anios",
            "FLOAT",
            "Edad en años (nulo si > 110)",
            "años",
            min=0,
            max=110,
            origin="EDAD convertida con UNI_MED",
        ),
        C("sexo", "VARCHAR", "Sexo", domain=("F", "M"), origin="SEXO (I → nulo)"),
        C(
            "area",
            "TINYINT",
            "Área de residencia: 1 cabecera, 2 centro poblado, 3 rural disperso",
            domain=(1, 2, 3),
            origin="AREA",
        ),
        C(
            "cod_mpio_residencia",
            "VARCHAR",
            "Municipio de residencia (nulo si reside en el exterior o el código no existe)",
            pattern=r"^\d{5}$",
            origin="COD_DPTO_R + COD_MUN_R",
        ),
        C(
            "cod_mpio_ocurrencia",
            "VARCHAR",
            "Municipio de ocurrencia / notificación",
            pattern=r"^\d{5}$",
            origin="COD_DPTO_O + COD_MUN_O",
        ),
        C("ajuste", "VARCHAR", "Código de ajuste del caso (clasificación final)", origin="AJUSTE"),
    ),
    module="src/ins_dengue/sources/sivigila.py",
    lake_path="data/silver/casos_dengue/anio=<año>/*.parquet",
    raw_files="data/raw/sivigila/Datos_<año>_<evento>.xlsx",
    refresh="anual (cierre de año)",
    notes=("Se excluyen casos descartados por ajuste (6 = descartado, D = error de digitación).",),
)

CASOS_SEM = Table(
    "casos_semanales",
    "municipal",
    "municipio × semana epidemiológica (rejilla completa)",
    ("cod_mpio", "epi_year", "epi_week"),
    "derivada de casos_dengue",
    "Conteos semanales por municipio de residencia y semana de notificación; 0 cuando no hubo casos.",
    (
        MPIO,
        YEAR,
        WEEK,
        C(
            "casos_dengue",
            "INTEGER",
            "Casos de dengue (210)",
            "casos",
            nullable=False,
            min=0,
            origin="conteo cod_eve=210",
        ),
        C(
            "casos_dengue_grave",
            "INTEGER",
            "Casos de dengue grave (220)",
            "casos",
            nullable=False,
            min=0,
            origin="conteo cod_eve=220",
        ),
        C("casos_total", "INTEGER", "Dengue + dengue grave", "casos", nullable=False, min=0, origin="210 + 220"),
        C(
            "muertes_dengue",
            "INTEGER",
            "Mortalidad por dengue (580)",
            "muertes",
            nullable=False,
            min=0,
            origin="conteo cod_eve=580",
        ),
    ),
    module="src/ins_dengue/transform/cases.py",
    lake_path="data/silver/casos_semanales.parquet",
)

POB_ANUAL = Table(
    "poblacion_municipal_anual",
    "municipal",
    "municipio × año",
    ("cod_mpio", "anio"),
    "DANE — proyecciones de población municipal por área (CNPV 2018)",
    "Población al 30 de junio por área; `existe` = el DANE publica población para ese municipio ese año.",
    (
        MPIO,
        C("anio", "SMALLINT", "Año", nullable=False, min=2005, max=2042, origin="AÑO"),
        C("pob_total", "DOUBLE", "Población total", "personas", min=0, origin="Total"),
        C("pob_cabecera", "DOUBLE", "Población en cabecera municipal", "personas", min=0, origin="Cabecera Municipal"),
        C(
            "pob_rural",
            "DOUBLE",
            "Centros poblados y rural disperso",
            "personas",
            min=0,
            origin="Centros Poblados y Rural Disperso",
        ),
        C("prop_urbana", "DOUBLE", "pob_cabecera / pob_total", "fracción", min=0, max=1, origin="derivada"),
        C(
            "existe",
            "BOOLEAN",
            "El municipio existía (población publicada > 0)",
            nullable=False,
            origin="pob_total > 0",
        ),
    ),
    module="src/ins_dengue/sources/dane_population.py",
    lake_path="data/silver/poblacion_municipal_anual.parquet",
)

POB_SEM = Table(
    "poblacion_municipal_semanal",
    "municipal",
    "municipio × semana epidemiológica",
    ("cod_mpio", "epi_year", "epi_week"),
    "derivada de poblacion_municipal_anual",
    "Población interpolada linealmente entre los 30 de junio de años consecutivos, al miércoles de cada semana.",
    (
        MPIO,
        YEAR,
        WEEK,
        C("pob_total", "DOUBLE", "Población interpolada", "personas", min=0, origin="interpolación lineal"),
        C(
            "prop_urbana",
            "DOUBLE",
            "Proporción urbana interpolada",
            "fracción",
            min=0,
            max=1,
            origin="interpolación lineal",
        ),
        C(
            "existe",
            "BOOLEAN",
            "El municipio existía ese año",
            nullable=False,
            origin="poblacion_municipal_anual.existe",
        ),
    ),
    module="src/ins_dengue/sources/dane_population.py",
    lake_path="data/silver/poblacion_municipal_semanal.parquet",
)

NBI = Table(
    "nbi_municipal",
    "municipal",
    "un municipio",
    ("cod_mpio",),
    "DANE — CNPV 2018, NBI",
    "Necesidades Básicas Insatisfechas (porcentaje de personas), total y componentes.",
    (
        MPIO,
        C("nbi_total", "DOUBLE", "Personas con NBI", "%", min=0, max=100, origin="Prop de Personas en NBI (%) — Total"),
        C("nbi_cabecera", "DOUBLE", "Personas con NBI en cabecera", "%", min=0, max=100, origin="Cabecera"),
        C(
            "nbi_rural",
            "DOUBLE",
            "Personas con NBI en centros poblados y rural disperso",
            "%",
            min=0,
            max=100,
            origin="Resto",
        ),
        C("nbi_miseria", "DOUBLE", "Personas en miseria", "%", min=0, max=100, origin="Prop de Personas en miseria"),
        C(
            "nbi_total_servicios",
            "DOUBLE",
            "Componente servicios (agua, saneamiento)",
            "%",
            min=0,
            max=100,
            origin="Componente Servicios",
        ),
    ),
    module="src/ins_dengue/sources/cnpv.py",
    lake_path="data/silver/nbi_municipal.parquet",
    refresh="censal",
)

ENSO = Table(
    "enso_semanal",
    "nacional",
    "una semana epidemiológica",
    ("epi_year", "epi_week"),
    "NOAA CPC y PSL",
    "Índices ENSO alineados a la semana por fecha de publicación: cada semana lleva el último valor publicado "
    "antes de su sábado (sin fuga de información).",
    (
        YEAR,
        WEEK,
        C("nino12_ssta", "DOUBLE", "Anomalía SST Niño 1+2 (semanal OISST)", "°C", origin="CPC wksst9120 Nino12 SSTA"),
        C("nino34_ssta", "DOUBLE", "Anomalía SST Niño 3.4 (semanal OISST)", "°C", origin="CPC wksst9120 Nino34 SSTA"),
        C(
            "oni",
            "DOUBLE",
            "Oceanic Niño Index publicado (último trimestre disponible)",
            "°C",
            origin="CPC oni.ascii ANOM",
        ),
        C(
            "mei_v2",
            "DOUBLE",
            "Multivariate ENSO Index v2 publicado (último bimestre)",
            "adim.",
            origin="PSL meiv2.data",
        ),
        C(
            "enso_estado",
            "VARCHAR",
            "Estado en tiempo real según el ONI publicado (±0.5 °C)",
            nullable=False,
            domain=("nino", "nina", "neutral"),
            origin="derivada de oni",
        ),
        C(
            "enso_fase_oficial",
            "VARCHAR",
            "Fase oficial retrospectiva (≥ 5 trimestres seguidos ±0.5 °C). NO usar como "
            "predictor: usa información futura",
            domain=("nino", "nina", "neutral"),
            origin="derivada de ONI histórico",
        ),
    ),
    module="src/ins_dengue/sources/enso.py",
    lake_path="data/silver/enso_semanal.parquet",
    refresh="semanal",
)


def climate_tables(sources: dict[str, dict]) -> dict[str, Table]:
    out: dict[str, Table] = {}
    for src, cfg in sources.items():
        res = cfg.get("res", 0.1)
        out[f"clima_{src}_pixeles"] = Table(
            f"clima_{src}_pixeles",
            "raster",
            f"un píxel nativo de {res}°",
            ("lon", "lat"),
            cfg.get("provider", src),
            f"Píxeles de {src} dentro del extent de Colombia.",
            (LON, LAT),
            module="src/ins_dengue/sources/climate_raster.py",
            lake_path=f"data/silver/clima_{src}/pixeles.parquet",
        )
        cols = [LON, LAT, YEAR, WEEK]
        for var, rule in cfg.get("variables", {}).items():
            agg = "suma de los días" if rule["agg"] == "sum" else "media de los días"
            cols.append(
                C(
                    rule["column"],
                    "FLOAT",
                    f"{var}: {agg} de la semana",
                    rule.get("unit", ""),
                    origin=f"{src}.{var} diario → {agg}",
                )
            )
            cols.append(
                C(
                    f"{rule['column']}_ndays",
                    "TINYINT",
                    f"Días con dato de {rule['column']} en la semana",
                    "días",
                    nullable=False,
                    min=0,
                    max=7,
                    origin="conteo",
                )
            )
        out[f"clima_{src}_semanal"] = Table(
            f"clima_{src}_semanal",
            "raster",
            "píxel × semana epidemiológica",
            ("lon", "lat", "epi_year", "epi_week"),
            cfg.get("provider", src),
            f"Agregado semanal de {src} en su resolución nativa (sin remuestrear).",
            tuple(cols),
            module="src/ins_dengue/sources/climate_raster.py",
            lake_path=f"data/silver/clima_{src}/semanal/epi_year=<año>.parquet",
            notes=("Las variables de tipo suma (lluvia, ET₀) son acumulados semanales: nunca se promedian.",),
        )
        out[f"clima_{src}_cruce_municipio"] = Table(
            f"clima_{src}_cruce_municipio",
            "raster",
            "municipio × píxel que lo toca",
            ("cod_mpio", "lon", "lat"),
            f"derivada de municipios × clima_{src}_pixeles",
            "Fracción del área del municipio que cae en cada píxel (EPSG:9377). Suma 1 por municipio.",
            (
                MPIO,
                LON,
                LAT,
                C(
                    "peso",
                    "DOUBLE",
                    "Fracción del área municipal en el píxel",
                    "fracción",
                    nullable=False,
                    min=0,
                    max=1,
                    origin="área(municipio ∩ píxel) / área(municipio)",
                ),
            ),
            module="src/ins_dengue/sources/climate_raster.py",
            lake_path=f"data/silver/clima_{src}/cruce_municipio.parquet",
        )
    return out


BASE_TABLES = {t.name: t for t in (MUNICIPIOS, CALENDARIO, CASOS, CASOS_SEM, POB_ANUAL, POB_SEM, NBI, ENSO)}


def all_tables(climate_sources: dict[str, dict] | None = None) -> dict[str, Table]:
    out = dict(BASE_TABLES)
    out.update(climate_tables(climate_sources or {}))
    return out


#: De dónde sale cada tabla (para el manifiesto de corrida).
LINEAGE: dict[str, list[str]] = {
    "municipios": ["raw/mgn"],
    "calendario_epi": [],
    "casos_dengue": ["raw/sivigila"],
    "casos_semanales": ["casos_dengue", "municipios", "calendario_epi"],
    "poblacion_municipal_anual": ["raw/dane"],
    "poblacion_municipal_semanal": ["poblacion_municipal_anual"],
    "nbi_municipal": ["raw/cnpv"],
    "enso_semanal": ["raw/enso", "calendario_epi"],
}

TABLES = BASE_TABLES  # compatibilidad
