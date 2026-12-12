"""Genera ``docs/DICCIONARIO_ABT.md`` desde el registro de variables (``abt/features.py``) y los contratos
del ABT (``abt/schema.py``). Determinista (sin fechas ni conteos): ``ins-dengue docs --check`` falla si
quedó desactualizado."""

from __future__ import annotations

from ins_dengue.abt.features import ORIGIN_LAGS, PREDICTORS, STATIC, TARGETS, F
from ins_dengue.abt.schema import NULLABLE_GROUPS, abt_tables

GROUPS = {
    "llave": "Llaves e índices",
    "objetivo": "Objetivos (lo que se pronostica)",
    "exposicion": "Exposición / denominador",
    "clima": "Clima municipal semanal (join espacial municipio × píxel)",
    "calidad": "Banderas de calidad (imputación)",
    "clima_derivada": "Clima: características derivadas (feature engineering)",
    "clima_ventana": "Clima: ventanas móviles (solo pasado)",
    "clima_anomalia": "Clima: anomalías frente a la climatología",
    "casos_historia": "Historia de casos (autorregresivas)",
    "enso": "El Niño / La Niña (nacional, sin fuga de información)",
    "estacional": "Estacionalidad",
    "espacial": "Atributos espaciales (para modelos espacio-temporales)",
    "estatica": "Covariables estáticas del municipio",
}

HEADER = """# Diccionario del ABT — tablas para modelar dengue municipal semanal

> **Generado automáticamente** desde `src/ins_dengue/abt/features.py` y `src/ins_dengue/abt/schema.py`
> con `uv run ins-dengue docs`. No lo edites a mano. `ins-dengue docs --check` (y la CI) fallan si quedó
> desactualizado.

## Las 5 tablas

| Tabla | Grano (una fila =) | Qué contiene | Ubicación |
|---|---|---|---|
{tables}

* **Unidad de modelado**: municipio (`cod_mpio`) × semana epidemiológica MMWR (`epi_year`, `epi_week`,
  con índice consecutivo `id_tiempo`, 0 = 2007-W01). Las semanas sin notificación valen **0 casos**.
* **Pronóstico directo** por horizonte: con la información disponible en la semana actual *O* se
  pronostica *T = O + h* para h = 1, 2, 3, 4, una tabla por horizonte. En `abt_h{{h}}` el objetivo está
  en la fila *T* y cada predictor dinámico aparece 4 veces, en el origen y sus 3 semanas previas:
  sufijos {suffixes}. Ninguna columna usa información posterior a *O*.
* **Llave** de todas: (`cod_mpio`, `epi_year`, `epi_week`) ⇔ (`cod_mpio`, `id_tiempo`). `abt_h{{h}}` se une
  a `abt_base` por (`cod_mpio`, `id_tiempo`) en *T* (objetivos) o por (`cod_mpio`, `id_tiempo_origen`) en *O*.
* **Espacial**: `cod_mpio` une con `municipios` (geometría MGN en el data storage) y `lon`/`lat`/`area_km2`
  van en la tabla; con eso se arma cualquier estructura de vecindad cuando se modele.
* **Exclusiones**: municipio-semanas en que el municipio aún no existía (sin población publicada).
  `abt_h{{h}}` además pierde las primeras {first} semanas de cada serie (no tienen origen completo).
* **Carga eficiente**: Parquet zstd particionado por año (`epi_year=YYYY.parquet`). Use
  `ins_dengue.abt.io.load_abt("abt_h1", years=[...], columns=[...], municipios=[...])`, que solo lee
  los años y las columnas pedidas (DuckDB con poda de particiones y proyección de columnas).

## Decisiones de construcción

* **Clima municipal**: media ponderada por la fracción del área del municipio que cae en cada píxel
  nativo (cruce `clima_<fuente>_cruce_municipio`, área en EPSG:9377), renormalizada sobre los píxeles
  con dato. IMERG (0.1°) y AgERA5 (0.1°, desfasado 0.05°) se agregan por separado y luego se unen
  por municipio-semana, sin remuestrear una rejilla sobre otra.
* **Lluvia y ET₀ son acumulados** (mm/semana): suma de los 7 días; si a la semana le faltan días
  (≥ 4 presentes) se reescala ×7/n; con < 4 días queda nula y se imputa. Las ventanas de lluvia son
  **sumas**, nunca promedios. Temperatura, humedad y VPD son medias.
* **Imputación**: spline monótona PCHIP sobre la serie semanal del municipio en huecos de hasta
  8 semanas (bandera `<var>_imp` = 1); si no hay serie (San Andrés y Providencia no tienen celdas
  AgERA5 terrestres) se copia el municipio más cercano (bandera 2).
* **Tasa EB**: Bayes empírico global de Marshall (1991), por semana, hacia la tasa nacional de esa
  semana; reduce el ruido de municipios pequeños sin tocar los grandes.
* **Ventanas móviles** al inicio de la serie (2007) usan las semanas disponibles (`min_periods = 1`);
  `casos_acum_52s` es parcial durante 2007.
* **Climatología de referencia** fija 2007-2019 para anomalías, P90 y P20. Si su periodo de prueba
  cae antes de 2020, recalcúlela solo con años de entrenamiento.
* **ENSO** alineado por fecha de publicación (tiempo real): no usa valores revisados después.

## Variables (registro completo)

Columna **En `abt_h{{h}}`**: *objetivo T* (se pone en la semana objetivo), *rezagada* (aparece como
`<var>_o0` … `<var>_o3`), *estática* (una vez, no cambia en el tiempo), *llave*, o *solo base*.
"""


def _role(f) -> str:
    if f.group == "llave":
        return "llave"
    roles = []
    if f.name in TARGETS:
        roles.append("objetivo T")
    if f.name in PREDICTORS:
        roles.append("rezagada")
    if f.name in STATIC:
        roles.append("estática")
    return " + ".join(roles) or "solo base"


def _rule(f) -> str:
    parts = []
    if f.min is not None:
        parts.append(f"≥ {f.min:g}")
    if f.max is not None:
        parts.append(f"≤ {f.max:g}")
    parts.append("admite nulo" if (f.nullable or f.group in NULLABLE_GROUPS) else "sin nulos")
    return ", ".join(parts)


def render() -> str:
    tables = abt_tables()
    rows = [
        f"| `{t.name}` | {t.grain} | {len(t.columns)} columnas. {t.description} | `{t.lake_path}` |"
        for t in tables.values()
    ]
    first = max(ORIGIN_LAGS) + 1
    out = [
        HEADER.format(
            tables="\n".join(rows), suffixes=", ".join(f"`_o{lag}`" for lag in ORIGIN_LAGS), first=f"h + {first - 1}"
        )
    ]
    for g, title in GROUPS.items():
        fs = [f for f in F if f.group == g]
        if not fs:
            continue
        out += [
            f"### {title}",
            "",
            "| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |",
            "|---|---|---|---|---|---|---|",
        ]
        out += [
            f"| `{f.name}` | {f.dtype} | {f.unit} | {f.description} | {f.origin} | {_role(f)} | {_rule(f)} |"
            for f in fs
        ]
        out.append("")
    extra = [
        "### Columnas propias de `abt_h{h}`",
        "",
        "| Columna | Descripción |",
        "|---|---|",
        "| `horizonte` | h, constante en la tabla (semanas entre el origen y el objetivo) |",
        "| `id_tiempo_origen` | id_tiempo de la semana de origen O = T − h |",
    ]
    extra += [
        f"| `<var>_o{lag}` | valor de `<var>` en " + ("O = T − h" if lag == 0 else f"O − {lag} = T − h − {lag}") + " |"
        for lag in ORIGIN_LAGS
    ]
    return "\n".join(out + extra) + "\n"
