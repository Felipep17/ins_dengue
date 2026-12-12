"""Registro de variables del ABT: nombre, qué es, de dónde sale y si varía en el tiempo.

Es la fuente de verdad del ABT: de aquí salen el cálculo (``build.py``), los rezagos de las ABT por
horizonte, los contratos y el diccionario. Una variable que no está aquí no entra al ABT.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Feature:
    name: str
    dtype: str  # FLOAT, INTEGER, SMALLINT, TINYINT, VARCHAR, BOOLEAN, DATE
    unit: str
    description: str
    origin: str
    group: str  # llave, objetivo, exposicion, clima, clima_derivada, clima_ventana, clima_anomalia,
    #             casos_historia, espacial, enso, estacional, estatica, calidad
    dynamic: bool  # True: cambia semana a semana → se rezaga en las ABT por horizonte
    nullable: bool = False
    min: float | None = None
    max: float | None = None


F: list[Feature] = []


def add(*args, **kw) -> None:
    F.append(Feature(*args, **kw))


# ---------------------------------------------------------------- llaves e índices
add("cod_mpio", "VARCHAR", "", "Código DIVIPOLA del municipio", "municipios.cod_mpio", "llave", False)
add(
    "epi_year",
    "SMALLINT",
    "",
    "Año epidemiológico MMWR de la fila",
    "calendario_epi",
    "llave",
    False,
    min=2007,
    max=2100,
)
add("epi_week", "TINYINT", "", "Semana epidemiológica MMWR de la fila", "calendario_epi", "llave", False, min=1, max=53)
add("week_start", "DATE", "", "Domingo que abre la semana", "calendario_epi", "llave", False)
add(
    "id_tiempo",
    "INTEGER",
    "",
    "Índice consecutivo de la semana (0 = 2007-W01)",
    "calendario_epi.week_index",
    "llave",
    False,
    min=0,
)
add("cod_dpto", "VARCHAR", "", "Código DIVIPOLA del departamento", "municipios.cod_dpto", "llave", False)

# ---------------------------------------------------------------- objetivos (semana t)
add(
    "casos_total",
    "INTEGER",
    "casos",
    "Casos de dengue + dengue grave (210 + 220) notificados en la semana; 0 si no hubo",
    "casos_semanales.casos_total",
    "objetivo",
    True,
    min=0,
)
add(
    "casos_dengue_grave",
    "INTEGER",
    "casos",
    "Casos de dengue grave (220)",
    "casos_semanales.casos_dengue_grave",
    "objetivo",
    True,
    min=0,
)
add(
    "muertes_dengue",
    "INTEGER",
    "muertes",
    "Mortalidad por dengue (580)",
    "casos_semanales.muertes_dengue",
    "objetivo",
    True,
    min=0,
)
add(
    "tasa_cruda_100k",
    "FLOAT",
    "casos por 100 000 hab.",
    "casos_total / pob_total × 10⁵",
    "derivada",
    "objetivo",
    True,
    min=0,
)
add(
    "tasa_eb_global_100k",
    "FLOAT",
    "casos por 100 000 hab.",
    "Tasa suavizada por Bayes empírico (Marshall) hacia la media nacional de la semana",
    "derivada: abt/eb.py::eb_global sobre casos_total y pob_total",
    "objetivo",
    True,
    min=0,
)

# ---------------------------------------------------------------- exposición
add(
    "pob_total",
    "FLOAT",
    "personas",
    "Población interpolada a la semana (denominador; usar log como offset)",
    "poblacion_municipal_semanal.pob_total",
    "exposicion",
    True,
    min=1,
)
add(
    "log_pob",
    "FLOAT",
    "log(personas)",
    "ln(pob_total): offset de modelos de conteo (Poisson/NB)",
    "derivada",
    "exposicion",
    True,
)
add(
    "prop_urbana",
    "FLOAT",
    "fracción",
    "Población en cabecera / total",
    "poblacion_municipal_semanal.prop_urbana",
    "exposicion",
    True,
    min=0,
    max=1,
)
add("densidad_hab_km2", "FLOAT", "hab./km²", "pob_total / area_km2", "derivada", "exposicion", True, min=0)

# ---------------------------------------------------------------- clima municipal (semana t)
CLIMATE = {
    "precip_mm": (
        "mm/semana",
        "Lluvia ACUMULADA en la semana (lámina media municipal ponderada por área)",
        "IMERG V07",
    ),
    "temp_media_c": ("°C", "Temperatura media del aire a 2 m (media semanal)", "AgERA5"),
    "temp_max_c": ("°C", "Temperatura máxima diaria (media semanal)", "AgERA5"),
    "temp_min_c": ("°C", "Temperatura mínima diaria (media semanal)", "AgERA5"),
    "punto_rocio_c": ("°C", "Punto de rocío a 2 m (media semanal)", "AgERA5"),
    "hr_max_pct": ("%", "Humedad relativa máxima diaria (media semanal)", "AgERA5"),
    "hr_min_pct": ("%", "Humedad relativa mínima diaria (media semanal)", "AgERA5"),
    "vpd_hpa": ("hPa", "Déficit de presión de vapor a la hora de Tmáx (media semanal)", "AgERA5"),
    "et0_mm": ("mm/semana", "Evapotranspiración de referencia ACUMULADA en la semana", "AgERA5"),
}
for v, (u, d, src) in CLIMATE.items():
    add(
        v,
        "FLOAT",
        u,
        d,
        f"clima_{'imerg' if src.startswith('IMERG') else 'agera5'}_semanal.{v} → media ponderada por "
        f"clima_*_cruce_municipio.peso; imputada (ver {v}_imp)",
        "clima",
        True,
    )
    add(
        f"{v}_imp",
        "TINYINT",
        "",
        f"Imputación de {v}: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino",
        "derivada: abt/impute.py",
        "calidad",
        True,
        min=0,
        max=2,
    )

# ---------------------------------------------------------------- clima derivada
add(
    "rango_termico_c",
    "FLOAT",
    "°C",
    "temp_max_c − temp_min_c (oscilación diaria media)",
    "derivada",
    "clima_derivada",
    True,
)
add(
    "balance_hidrico_mm",
    "FLOAT",
    "mm/semana",
    "precip_mm − et0_mm (exceso > 0, déficit < 0); base de índices tipo SPEI",
    "derivada",
    "clima_derivada",
    True,
)
add(
    "aptitud_termica",
    "FLOAT",
    "0-1",
    "Aptitud térmica relativa para la transmisión por Aedes aegypti: curva de Brière "
    "con mínimo 17.8 °C, máximo 34.6 °C y óptimo ≈ 29 °C (envolvente de Mordecai et al. 2017), normalizada a 1",
    "derivada de temp_media_c",
    "clima_derivada",
    True,
    min=0,
    max=1,
)
add(
    "presion_vapor_hpa",
    "FLOAT",
    "hPa",
    "Presión de vapor real (humedad absoluta) desde el punto de rocío, fórmula de "
    "Magnus: 6.112·exp(17.67·Td / (Td + 243.5))",
    "derivada de punto_rocio_c",
    "clima_derivada",
    True,
    min=0,
)
add(
    "grados_dia",
    "FLOAT",
    "°C·día",
    "Grados-día de desarrollo sobre 17.8 °C en la semana: max(temp_media_c − 17.8, 0) × 7 "
    "(el calor acelera el ciclo del vector y la incubación extrínseca del virus)",
    "derivada de temp_media_c",
    "clima_derivada",
    True,
    min=0,
)
add(
    "idoneidad_clima",
    "FLOAT",
    "0-1",
    "aptitud_termica × hr_min_pct / 100: idoneidad conjunta de temperatura y humedad",
    "derivada",
    "clima_derivada",
    True,
    min=0,
    max=1,
)
add(
    "lluvia_extrema",
    "TINYINT",
    "0/1",
    "1 si precip_mm supera el percentil 90 del municipio para esa época (referencia 2007-2019)",
    "derivada",
    "clima_derivada",
    True,
    min=0,
    max=1,
)
add(
    "semanas_secas_consec",
    "SMALLINT",
    "semanas",
    "Semanas consecutivas, hasta t, con precip_mm bajo el percentil 20 del "
    "municipio (referencia 2007-2019): sequía y almacenamiento de agua",
    "derivada",
    "clima_derivada",
    True,
    min=0,
)
add(
    "precip_acum_2s",
    "FLOAT",
    "mm",
    "Lluvia ACUMULADA en las 2 semanas que terminan en t (suma)",
    "derivada",
    "clima_ventana",
    True,
)
for w in (4, 8):
    add(
        f"grados_dia_acum_{w}s",
        "FLOAT",
        "°C·día",
        f"Grados-día acumulados en {w} semanas",
        "derivada",
        "clima_ventana",
        True,
    )
add("vpd_4s", "FLOAT", "hPa", "Media de vpd_hpa en 4 semanas", "derivada", "clima_ventana", True)
for w in (4, 8, 12):
    add(
        f"precip_acum_{w}s",
        "FLOAT",
        "mm",
        f"Lluvia ACUMULADA en las {w} semanas que terminan en t (suma)",
        "derivada",
        "clima_ventana",
        True,
    )
    add(
        f"balance_acum_{w}s",
        "FLOAT",
        "mm",
        f"Balance hídrico acumulado en {w} semanas (suma)",
        "derivada",
        "clima_ventana",
        True,
    )
    add(f"temp_media_{w}s", "FLOAT", "°C", f"Media de temp_media_c en {w} semanas", "derivada", "clima_ventana", True)
    add(f"hr_min_{w}s", "FLOAT", "%", f"Media de hr_min_pct en {w} semanas", "derivada", "clima_ventana", True)
for v in ("precip_mm", "temp_media_c", "hr_min_pct"):
    add(
        f"{v}_anom_z",
        "FLOAT",
        "desv. estándar",
        f"Anomalía estandarizada de {v} frente a la climatología del municipio "
        "para esa semana del año (referencia fija 2007-2019, sin datos del periodo de prueba)",
        "derivada",
        "clima_anomalia",
        True,
    )

# ---------------------------------------------------------------- historia de casos
add("log1p_casos", "FLOAT", "", "ln(1 + casos_total)", "derivada", "casos_historia", True)
add("casos_acum_4s", "FLOAT", "casos", "Casos en las 4 semanas que terminan en t", "derivada", "casos_historia", True)
add("casos_acum_8s", "FLOAT", "casos", "Casos en las 8 semanas que terminan en t", "derivada", "casos_historia", True)
add(
    "casos_acum_52s",
    "FLOAT",
    "casos",
    "Casos en las 52 semanas que terminan en t (proxy de inmunidad reciente)",
    "derivada",
    "casos_historia",
    True,
)
add(
    "tasa_eb_global_4s",
    "FLOAT",
    "casos por 100 000 hab.",
    "Media de tasa_eb_global_100k en 4 semanas",
    "derivada",
    "casos_historia",
    True,
)

# ---------------------------------------------------------------- espacial
add("lon", "FLOAT", "grados", "Longitud del punto representativo del municipio", "municipios.lon", "espacial", False)
add("lat", "FLOAT", "grados", "Latitud del punto representativo del municipio", "municipios.lat", "espacial", False)
add("area_km2", "FLOAT", "km²", "Área municipal (EPSG:9377)", "municipios.area_km2", "espacial", False)

# ---------------------------------------------------------------- ENSO (nacional, sin fuga)
for v, d in (
    ("nino34_ssta", "Anomalía semanal SST Niño 3.4"),
    ("nino12_ssta", "Anomalía semanal SST Niño 1+2"),
    ("oni", "ONI publicado a la fecha"),
    ("mei_v2", "MEI v2 publicado a la fecha"),
):
    add(v, "FLOAT", "°C" if v != "mei_v2" else "adim.", d, f"enso_semanal.{v}", "enso", True)
add("nino34_ssta_12s", "FLOAT", "°C", "Media de nino34_ssta en 12 semanas", "derivada", "enso", True)
add(
    "enso_estado",
    "VARCHAR",
    "",
    "nino / nina / neutral según el ONI publicado (tiempo real)",
    "enso_semanal.enso_estado",
    "enso",
    True,
)

# ---------------------------------------------------------------- estacionalidad y estáticas
add("sen_semana", "FLOAT", "", "sin(2π·epi_week/52.18)", "derivada", "estacional", True, min=-1, max=1)
add("cos_semana", "FLOAT", "", "cos(2π·epi_week/52.18)", "derivada", "estacional", True, min=-1, max=1)
add(
    "nbi_total",
    "FLOAT",
    "%",
    "Personas con NBI (CNPV 2018); nulo si el municipio no existía en 2018",
    "nbi_municipal.nbi_total",
    "estatica",
    False,
    nullable=True,
)
add(
    "nbi_servicios",
    "FLOAT",
    "%",
    "Componente servicios del NBI (agua/saneamiento)",
    "nbi_municipal.nbi_total_servicios",
    "estatica",
    False,
    nullable=True,
)

FEATURES = {f.name: f for f in F}
#: Rezagos en las ABT por horizonte: valores en el origen t y las 3 semanas previas (4 en total).
ORIGIN_LAGS = (0, 1, 2, 3)
#: Objetivos que se ponen en t+h; el resto de columnas dinámicas son predictores (origen y rezagos).
TARGETS = [f.name for f in F if f.group == "objetivo"]
STATIC = [f.name for f in F if not f.dynamic and f.group != "llave"]
PREDICTORS = [f.name for f in F if f.dynamic and f.group not in {"objetivo", "calidad"}] + [
    "casos_total",
    "tasa_eb_global_100k",
]  # la historia del objetivo también predice
