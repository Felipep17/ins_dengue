# Diccionario de datos — data storage de dengue

> **Generado automáticamente** desde `src/ins_dengue/schema.py` con `uv run ins-dengue docs`.
> No lo edites a mano: cambia el contrato y regenera. `uv run pytest` falla si quedó desactualizado.

Convenciones:

* **Llaves**: `cod_mpio` (DIVIPOLA, texto de 5 dígitos), `epi_year` + `epi_week` (semana MMWR, domingo-sábado),
  `lon` + `lat` (centro del píxel nativo, WGS84). Ninguna tabla está unida a otra: los joins viven en el ABT.
* **Tipos** lógicos de Parquet/DuckDB; entre paréntesis, el tipo en PostgreSQL.
* **Reglas**: lo que valida el contrato antes de publicar la tabla (un incumplimiento detiene el pipeline).
* **Niveles**: `caso` (registro individual), `municipal`, `nacional` (igual para todo el país) y `raster` (píxel).

## Índice

| Tabla | Nivel | Grano | Llave |
|---|---|---|---|
| [`casos_dengue`](#casos_dengue) | caso | un caso notificado | — |
| [`casos_semanales`](#casos_semanales) | municipal | municipio × semana epidemiológica (rejilla completa) | cod_mpio, epi_year, epi_week |
| [`municipios`](#municipios) | municipal | un municipio | cod_mpio |
| [`nbi_municipal`](#nbi_municipal) | municipal | un municipio | cod_mpio |
| [`poblacion_municipal_anual`](#poblacion_municipal_anual) | municipal | municipio × año | cod_mpio, anio |
| [`poblacion_municipal_semanal`](#poblacion_municipal_semanal) | municipal | municipio × semana epidemiológica | cod_mpio, epi_year, epi_week |
| [`calendario_epi`](#calendario_epi) | nacional | una semana epidemiológica | epi_year, epi_week |
| [`enso_semanal`](#enso_semanal) | nacional | una semana epidemiológica | epi_year, epi_week |
| [`clima_agera5_cruce_municipio`](#clima_agera5_cruce_municipio) | raster | municipio × píxel que lo toca | cod_mpio, lon, lat |
| [`clima_agera5_pixeles`](#clima_agera5_pixeles) | raster | un píxel nativo de 0.1° | lon, lat |
| [`clima_agera5_semanal`](#clima_agera5_semanal) | raster | píxel × semana epidemiológica | lon, lat, epi_year, epi_week |
| [`clima_imerg_cruce_municipio`](#clima_imerg_cruce_municipio) | raster | municipio × píxel que lo toca | cod_mpio, lon, lat |
| [`clima_imerg_pixeles`](#clima_imerg_pixeles) | raster | un píxel nativo de 0.1° | lon, lat |
| [`clima_imerg_semanal`](#clima_imerg_semanal) | raster | píxel × semana epidemiológica | lon, lat, epi_year, epi_week |

## `casos_dengue`

Registro individual limpio. Sin datos que identifiquen a la persona.

| | |
|---|---|
| **Nivel** | caso |
| **Grano (una fila =)** | un caso notificado |
| **Llave primaria** | — (sin llave natural) |
| **Fuente** | INS — SIVIGILA, microdatos públicos (eventos 210, 220, 580) |
| **Actualización** | anual (cierre de año) |
| **Archivos crudos** | `data/raw/sivigila/Datos_<año>_<evento>.xlsx` |
| **Código que la produce** | `src/ins_dengue/sources/sivigila.py` |
| **Ubicación en el lago** | `data/silver/casos_dengue/anio=<año>/*.parquet` |
| **Tabla en PostgreSQL** | `dengue.casos_dengue` |

> Se excluyen casos descartados por ajuste (6 = descartado, D = error de digitación).

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `cod_eve` | SMALLINT (smallint) |  | Código del evento | COD_EVE | no nulo, ∈ {210, 220, 580} |
| `evento` | VARCHAR (text) |  | Nombre del evento | config: sivigila.events | no nulo, ∈ {dengue, dengue_grave, mortalidad_dengue} |
| `anio_archivo` | SMALLINT (smallint) |  | Año del archivo publicado | nombre del archivo | no nulo |
| `fec_not` | DATE (date) |  | Fecha de notificación | FEC_NOT | — |
| `ini_sin` | DATE (date) |  | Fecha de inicio de síntomas | INI_SIN | — |
| `epi_year` | SMALLINT (smallint) |  | Año epidemiológico de notificación | ANO | no nulo, ≥ 2006, ≤ 2100 |
| `epi_week` | TINYINT (smallint) |  | Semana epidemiológica de notificación | SEMANA | no nulo, ≥ 1, ≤ 53 |
| `epi_year_sintomas` | SMALLINT (smallint) |  | Año epidemiológico de inicio de síntomas | MMWR(INI_SIN) | ≥ 2005, ≤ 2100 |
| `epi_week_sintomas` | TINYINT (smallint) |  | Semana epidemiológica de inicio de síntomas | MMWR(INI_SIN) | ≥ 1, ≤ 53 |
| `edad_anios` | FLOAT (real) | años | Edad en años (nulo si > 110) | EDAD convertida con UNI_MED | ≥ 0, ≤ 110 |
| `sexo` | VARCHAR (text) |  | Sexo | SEXO (I → nulo) | ∈ {F, M} |
| `area` | TINYINT (smallint) |  | Área de residencia: 1 cabecera, 2 centro poblado, 3 rural disperso | AREA | ∈ {1, 2, 3} |
| `cod_mpio_residencia` | VARCHAR (text) |  | Municipio de residencia (nulo si reside en el exterior o el código no existe) | COD_DPTO_R + COD_MUN_R | patrón `^\d{5}$` |
| `cod_mpio_ocurrencia` | VARCHAR (text) |  | Municipio de ocurrencia / notificación | COD_DPTO_O + COD_MUN_O | patrón `^\d{5}$` |
| `ajuste` | VARCHAR (text) |  | Código de ajuste del caso (clasificación final) | AJUSTE | — |

## `casos_semanales`

Conteos semanales por municipio de residencia y semana de notificación; 0 cuando no hubo casos.

| | |
|---|---|
| **Nivel** | municipal |
| **Grano (una fila =)** | municipio × semana epidemiológica (rejilla completa) |
| **Llave primaria** | `cod_mpio`, `epi_year`, `epi_week` |
| **Fuente** | derivada de casos_dengue |
| **Código que la produce** | `src/ins_dengue/transform/cases.py` |
| **Ubicación en el lago** | `data/silver/casos_semanales.parquet` |
| **Tabla en PostgreSQL** | `dengue.casos_semanales` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `cod_mpio` 🔑 | VARCHAR (text) |  | Código DIVIPOLA del municipio (5 dígitos) | DIVIPOLA | no nulo, patrón `^\d{5}$` |
| `epi_year` 🔑 | SMALLINT (smallint) |  | Año epidemiológico MMWR | calendario MMWR | no nulo, ≥ 2005, ≤ 2100 |
| `epi_week` 🔑 | TINYINT (smallint) |  | Semana epidemiológica MMWR (domingo-sábado) | calendario MMWR | no nulo, ≥ 1, ≤ 53 |
| `casos_dengue` | INTEGER (integer) | casos | Casos de dengue (210) | conteo cod_eve=210 | no nulo, ≥ 0 |
| `casos_dengue_grave` | INTEGER (integer) | casos | Casos de dengue grave (220) | conteo cod_eve=220 | no nulo, ≥ 0 |
| `casos_total` | INTEGER (integer) | casos | Dengue + dengue grave | 210 + 220 | no nulo, ≥ 0 |
| `muertes_dengue` | INTEGER (integer) | muertes | Mortalidad por dengue (580) | conteo cod_eve=580 | no nulo, ≥ 0 |

## `municipios`

Polígonos municipales (WGS84) con atributos; la llave espacial de todo el storage.

| | |
|---|---|
| **Nivel** | municipal |
| **Grano (una fila =)** | un municipio |
| **Llave primaria** | `cod_mpio` |
| **Fuente** | DANE — Marco Geoestadístico Nacional (MGN), nivel municipio |
| **Actualización** | anual (MGN) |
| **Código que la produce** | `src/ins_dengue/sources/mgn.py` |
| **Ubicación en el lago** | `data/silver/municipios.parquet` |
| **Tabla en PostgreSQL** | `dengue.municipios` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `cod_mpio` 🔑 | VARCHAR (text) |  | Código DIVIPOLA del municipio (5 dígitos) | DIVIPOLA | no nulo, patrón `^\d{5}$` |
| `cod_dpto` | VARCHAR (text) |  | Código DIVIPOLA del departamento | MGN.DPTO_CCDGO | no nulo, patrón `^\d{2}$` |
| `municipio` | VARCHAR (text) |  | Nombre del municipio | MGN.MPIO_CNMBR | no nulo |
| `departamento` | VARCHAR (text) |  | Nombre del departamento | MGN.DPT_CNMBR / DPTO_CNMBR | no nulo |
| `area_km2` | DOUBLE (double precision) | km² | Área del municipio en EPSG:9377 (MAGNA-SIRGAS origen nacional) | geometry → EPSG:9377 → area / 1e6 | no nulo, ≥ 0 |
| `lon` | DOUBLE (double precision) | grados | Longitud del punto representativo (dentro del polígono) | representative_point() | no nulo |
| `lat` | DOUBLE (double precision) | grados | Latitud del punto representativo | representative_point() | no nulo |
| `geometry` | GEOMETRY (geometry(MultiPolygon,4326)) |  | Polígono municipal (EPSG:4326) | MGN, reproyectado a WGS84 | no nulo |

## `nbi_municipal`

Necesidades Básicas Insatisfechas (porcentaje de personas), total y componentes.

| | |
|---|---|
| **Nivel** | municipal |
| **Grano (una fila =)** | un municipio |
| **Llave primaria** | `cod_mpio` |
| **Fuente** | DANE — CNPV 2018, NBI |
| **Actualización** | censal |
| **Código que la produce** | `src/ins_dengue/sources/cnpv.py` |
| **Ubicación en el lago** | `data/silver/nbi_municipal.parquet` |
| **Tabla en PostgreSQL** | `dengue.nbi_municipal` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `cod_mpio` 🔑 | VARCHAR (text) |  | Código DIVIPOLA del municipio (5 dígitos) | DIVIPOLA | no nulo, patrón `^\d{5}$` |
| `nbi_total` | DOUBLE (double precision) | % | Personas con NBI | Prop de Personas en NBI (%) — Total | ≥ 0, ≤ 100 |
| `nbi_cabecera` | DOUBLE (double precision) | % | Personas con NBI en cabecera | Cabecera | ≥ 0, ≤ 100 |
| `nbi_rural` | DOUBLE (double precision) | % | Personas con NBI en centros poblados y rural disperso | Resto | ≥ 0, ≤ 100 |
| `nbi_miseria` | DOUBLE (double precision) | % | Personas en miseria | Prop de Personas en miseria | ≥ 0, ≤ 100 |
| `nbi_total_servicios` | DOUBLE (double precision) | % | Componente servicios (agua, saneamiento) | Componente Servicios | ≥ 0, ≤ 100 |

## `poblacion_municipal_anual`

Población al 30 de junio por área; `existe` = el DANE publica población para ese municipio ese año.

| | |
|---|---|
| **Nivel** | municipal |
| **Grano (una fila =)** | municipio × año |
| **Llave primaria** | `cod_mpio`, `anio` |
| **Fuente** | DANE — proyecciones de población municipal por área (CNPV 2018) |
| **Código que la produce** | `src/ins_dengue/sources/dane_population.py` |
| **Ubicación en el lago** | `data/silver/poblacion_municipal_anual.parquet` |
| **Tabla en PostgreSQL** | `dengue.poblacion_municipal_anual` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `cod_mpio` 🔑 | VARCHAR (text) |  | Código DIVIPOLA del municipio (5 dígitos) | DIVIPOLA | no nulo, patrón `^\d{5}$` |
| `anio` 🔑 | SMALLINT (smallint) |  | Año | AÑO | no nulo, ≥ 2005, ≤ 2042 |
| `pob_total` | DOUBLE (double precision) | personas | Población total | Total | ≥ 0 |
| `pob_cabecera` | DOUBLE (double precision) | personas | Población en cabecera municipal | Cabecera Municipal | ≥ 0 |
| `pob_rural` | DOUBLE (double precision) | personas | Centros poblados y rural disperso | Centros Poblados y Rural Disperso | ≥ 0 |
| `prop_urbana` | DOUBLE (double precision) | fracción | pob_cabecera / pob_total | derivada | ≥ 0, ≤ 1 |
| `existe` | BOOLEAN (boolean) |  | El municipio existía (población publicada > 0) | pob_total > 0 | no nulo |

## `poblacion_municipal_semanal`

Población interpolada linealmente entre los 30 de junio de años consecutivos, al miércoles de cada semana.

| | |
|---|---|
| **Nivel** | municipal |
| **Grano (una fila =)** | municipio × semana epidemiológica |
| **Llave primaria** | `cod_mpio`, `epi_year`, `epi_week` |
| **Fuente** | derivada de poblacion_municipal_anual |
| **Código que la produce** | `src/ins_dengue/sources/dane_population.py` |
| **Ubicación en el lago** | `data/silver/poblacion_municipal_semanal.parquet` |
| **Tabla en PostgreSQL** | `dengue.poblacion_municipal_semanal` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `cod_mpio` 🔑 | VARCHAR (text) |  | Código DIVIPOLA del municipio (5 dígitos) | DIVIPOLA | no nulo, patrón `^\d{5}$` |
| `epi_year` 🔑 | SMALLINT (smallint) |  | Año epidemiológico MMWR | calendario MMWR | no nulo, ≥ 2005, ≤ 2100 |
| `epi_week` 🔑 | TINYINT (smallint) |  | Semana epidemiológica MMWR (domingo-sábado) | calendario MMWR | no nulo, ≥ 1, ≤ 53 |
| `pob_total` | DOUBLE (double precision) | personas | Población interpolada | interpolación lineal | ≥ 0 |
| `prop_urbana` | DOUBLE (double precision) | fracción | Proporción urbana interpolada | interpolación lineal | ≥ 0, ≤ 1 |
| `existe` | BOOLEAN (boolean) |  | El municipio existía ese año | poblacion_municipal_anual.existe | no nulo |

## `calendario_epi`

Calendario de semanas epidemiológicas con fechas e índice consecutivo.

| | |
|---|---|
| **Nivel** | nacional |
| **Grano (una fila =)** | una semana epidemiológica |
| **Llave primaria** | `epi_year`, `epi_week` |
| **Fuente** | Regla MMWR (CDC), la que usa el INS |
| **Código que la produce** | `src/ins_dengue/domain/epiweek.py` |
| **Ubicación en el lago** | `data/silver/calendario_epi.parquet` |
| **Tabla en PostgreSQL** | `dengue.calendario_epi` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `epi_year` 🔑 | SMALLINT (smallint) |  | Año epidemiológico MMWR | calendario MMWR | no nulo, ≥ 2005, ≤ 2100 |
| `epi_week` 🔑 | TINYINT (smallint) |  | Semana epidemiológica MMWR (domingo-sábado) | calendario MMWR | no nulo, ≥ 1, ≤ 53 |
| `week_start` | DATE (date) |  | Domingo que abre la semana | regla MMWR | no nulo |
| `week_end` | DATE (date) |  | Sábado que cierra la semana | week_start + 6 días | no nulo |
| `week_index` | INTEGER (integer) |  | Índice consecutivo (0 = 2007-W01) | orden | no nulo, ≥ 0 |

## `enso_semanal`

Índices ENSO alineados a la semana por fecha de publicación: cada semana lleva el último valor publicado antes de su sábado (sin fuga de información).

| | |
|---|---|
| **Nivel** | nacional |
| **Grano (una fila =)** | una semana epidemiológica |
| **Llave primaria** | `epi_year`, `epi_week` |
| **Fuente** | NOAA CPC y PSL |
| **Actualización** | semanal |
| **Código que la produce** | `src/ins_dengue/sources/enso.py` |
| **Ubicación en el lago** | `data/silver/enso_semanal.parquet` |
| **Tabla en PostgreSQL** | `dengue.enso_semanal` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `epi_year` 🔑 | SMALLINT (smallint) |  | Año epidemiológico MMWR | calendario MMWR | no nulo, ≥ 2005, ≤ 2100 |
| `epi_week` 🔑 | TINYINT (smallint) |  | Semana epidemiológica MMWR (domingo-sábado) | calendario MMWR | no nulo, ≥ 1, ≤ 53 |
| `nino12_ssta` | DOUBLE (double precision) | °C | Anomalía SST Niño 1+2 (semanal OISST) | CPC wksst9120 Nino12 SSTA | — |
| `nino34_ssta` | DOUBLE (double precision) | °C | Anomalía SST Niño 3.4 (semanal OISST) | CPC wksst9120 Nino34 SSTA | — |
| `oni` | DOUBLE (double precision) | °C | Oceanic Niño Index publicado (último trimestre disponible) | CPC oni.ascii ANOM | — |
| `mei_v2` | DOUBLE (double precision) | adim. | Multivariate ENSO Index v2 publicado (último bimestre) | PSL meiv2.data | — |
| `enso_estado` | VARCHAR (text) |  | Estado en tiempo real según el ONI publicado (±0.5 °C) | derivada de oni | no nulo, ∈ {nino, nina, neutral} |
| `enso_fase_oficial` | VARCHAR (text) |  | Fase oficial retrospectiva (≥ 5 trimestres seguidos ±0.5 °C). NO usar como predictor: usa información futura | derivada de ONI histórico | ∈ {nino, nina, neutral} |

## `clima_agera5_cruce_municipio`

Fracción del área del municipio que cae en cada píxel (EPSG:9377). Suma 1 por municipio.

| | |
|---|---|
| **Nivel** | raster |
| **Grano (una fila =)** | municipio × píxel que lo toca |
| **Llave primaria** | `cod_mpio`, `lon`, `lat` |
| **Fuente** | derivada de municipios × clima_agera5_pixeles |
| **Código que la produce** | `src/ins_dengue/sources/climate_raster.py` |
| **Ubicación en el lago** | `data/silver/clima_agera5/cruce_municipio.parquet` |
| **Tabla en PostgreSQL** | `dengue.clima_agera5_cruce_municipio` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `cod_mpio` 🔑 | VARCHAR (text) |  | Código DIVIPOLA del municipio (5 dígitos) | DIVIPOLA | no nulo, patrón `^\d{5}$` |
| `lon` 🔑 | DOUBLE (double precision) | grados | Longitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -180, ≤ 180 |
| `lat` 🔑 | DOUBLE (double precision) | grados | Latitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -90, ≤ 90 |
| `peso` | DOUBLE (double precision) | fracción | Fracción del área municipal en el píxel | área(municipio ∩ píxel) / área(municipio) | no nulo, ≥ 0, ≤ 1 |

## `clima_agera5_pixeles`

Píxeles de agera5 dentro del extent de Colombia.

| | |
|---|---|
| **Nivel** | raster |
| **Grano (una fila =)** | un píxel nativo de 0.1° |
| **Llave primaria** | `lon`, `lat` |
| **Fuente** | Copernicus CDS — sis-agrometeorological-indicators v2.0 |
| **Código que la produce** | `src/ins_dengue/sources/climate_raster.py` |
| **Ubicación en el lago** | `data/silver/clima_agera5/pixeles.parquet` |
| **Tabla en PostgreSQL** | `dengue.clima_agera5_pixeles` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `lon` 🔑 | DOUBLE (double precision) | grados | Longitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -180, ≤ 180 |
| `lat` 🔑 | DOUBLE (double precision) | grados | Latitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -90, ≤ 90 |

## `clima_agera5_semanal`

Agregado semanal de agera5 en su resolución nativa (sin remuestrear).

| | |
|---|---|
| **Nivel** | raster |
| **Grano (una fila =)** | píxel × semana epidemiológica |
| **Llave primaria** | `lon`, `lat`, `epi_year`, `epi_week` |
| **Fuente** | Copernicus CDS — sis-agrometeorological-indicators v2.0 |
| **Código que la produce** | `src/ins_dengue/sources/climate_raster.py` |
| **Ubicación en el lago** | `data/silver/clima_agera5/semanal/epi_year=<año>.parquet` |
| **Tabla en PostgreSQL** | `dengue.clima_agera5_semanal` |

> Las variables de tipo suma (lluvia, ET₀) son acumulados semanales: nunca se promedian.

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `lon` 🔑 | DOUBLE (double precision) | grados | Longitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -180, ≤ 180 |
| `lat` 🔑 | DOUBLE (double precision) | grados | Latitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -90, ≤ 90 |
| `epi_year` 🔑 | SMALLINT (smallint) |  | Año epidemiológico MMWR | calendario MMWR | no nulo, ≥ 2005, ≤ 2100 |
| `epi_week` 🔑 | TINYINT (smallint) |  | Semana epidemiológica MMWR (domingo-sábado) | calendario MMWR | no nulo, ≥ 1, ≤ 53 |
| `temp_media_c` | FLOAT (real) | °C | temp_mean_2m: media de los días de la semana | agera5.temp_mean_2m diario → media de los días | — |
| `temp_media_c_ndays` | TINYINT (smallint) | días | Días con dato de temp_media_c en la semana | conteo | no nulo, ≥ 0, ≤ 7 |
| `temp_max_c` | FLOAT (real) | °C | temp_max_2m: media de los días de la semana | agera5.temp_max_2m diario → media de los días | — |
| `temp_max_c_ndays` | TINYINT (smallint) | días | Días con dato de temp_max_c en la semana | conteo | no nulo, ≥ 0, ≤ 7 |
| `temp_min_c` | FLOAT (real) | °C | temp_min_2m: media de los días de la semana | agera5.temp_min_2m diario → media de los días | — |
| `temp_min_c_ndays` | TINYINT (smallint) | días | Días con dato de temp_min_c en la semana | conteo | no nulo, ≥ 0, ≤ 7 |
| `punto_rocio_c` | FLOAT (real) | °C | dewpoint_temp_2m: media de los días de la semana | agera5.dewpoint_temp_2m diario → media de los días | — |
| `punto_rocio_c_ndays` | TINYINT (smallint) | días | Días con dato de punto_rocio_c en la semana | conteo | no nulo, ≥ 0, ≤ 7 |
| `hr_max_pct` | FLOAT (real) | % | relative_humidity_2m_max: media de los días de la semana | agera5.relative_humidity_2m_max diario → media de los días | — |
| `hr_max_pct_ndays` | TINYINT (smallint) | días | Días con dato de hr_max_pct en la semana | conteo | no nulo, ≥ 0, ≤ 7 |
| `hr_min_pct` | FLOAT (real) | % | relative_humidity_2m_min: media de los días de la semana | agera5.relative_humidity_2m_min diario → media de los días | — |
| `hr_min_pct_ndays` | TINYINT (smallint) | días | Días con dato de hr_min_pct en la semana | conteo | no nulo, ≥ 0, ≤ 7 |
| `vpd_hpa` | FLOAT (real) | hPa | vapour_pressure_deficit_tmax: media de los días de la semana | agera5.vapour_pressure_deficit_tmax diario → media de los días | — |
| `vpd_hpa_ndays` | TINYINT (smallint) | días | Días con dato de vpd_hpa en la semana | conteo | no nulo, ≥ 0, ≤ 7 |
| `et0_mm` | FLOAT (real) | mm | reference_evapotranspiration: suma de los días de la semana | agera5.reference_evapotranspiration diario → suma de los días | — |
| `et0_mm_ndays` | TINYINT (smallint) | días | Días con dato de et0_mm en la semana | conteo | no nulo, ≥ 0, ≤ 7 |

## `clima_imerg_cruce_municipio`

Fracción del área del municipio que cae en cada píxel (EPSG:9377). Suma 1 por municipio.

| | |
|---|---|
| **Nivel** | raster |
| **Grano (una fila =)** | municipio × píxel que lo toca |
| **Llave primaria** | `cod_mpio`, `lon`, `lat` |
| **Fuente** | derivada de municipios × clima_imerg_pixeles |
| **Código que la produce** | `src/ins_dengue/sources/climate_raster.py` |
| **Ubicación en el lago** | `data/silver/clima_imerg/cruce_municipio.parquet` |
| **Tabla en PostgreSQL** | `dengue.clima_imerg_cruce_municipio` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `cod_mpio` 🔑 | VARCHAR (text) |  | Código DIVIPOLA del municipio (5 dígitos) | DIVIPOLA | no nulo, patrón `^\d{5}$` |
| `lon` 🔑 | DOUBLE (double precision) | grados | Longitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -180, ≤ 180 |
| `lat` 🔑 | DOUBLE (double precision) | grados | Latitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -90, ≤ 90 |
| `peso` | DOUBLE (double precision) | fracción | Fracción del área municipal en el píxel | área(municipio ∩ píxel) / área(municipio) | no nulo, ≥ 0, ≤ 1 |

## `clima_imerg_pixeles`

Píxeles de imerg dentro del extent de Colombia.

| | |
|---|---|
| **Nivel** | raster |
| **Grano (una fila =)** | un píxel nativo de 0.1° |
| **Llave primaria** | `lon`, `lat` |
| **Fuente** | GPM IMERG V07 (semihorario, vía Google Earth Engine NASA/GPM_L3/IMERG_V07) sumado al día local |
| **Código que la produce** | `src/ins_dengue/sources/climate_raster.py` |
| **Ubicación en el lago** | `data/silver/clima_imerg/pixeles.parquet` |
| **Tabla en PostgreSQL** | `dengue.clima_imerg_pixeles` |

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `lon` 🔑 | DOUBLE (double precision) | grados | Longitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -180, ≤ 180 |
| `lat` 🔑 | DOUBLE (double precision) | grados | Latitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -90, ≤ 90 |

## `clima_imerg_semanal`

Agregado semanal de imerg en su resolución nativa (sin remuestrear).

| | |
|---|---|
| **Nivel** | raster |
| **Grano (una fila =)** | píxel × semana epidemiológica |
| **Llave primaria** | `lon`, `lat`, `epi_year`, `epi_week` |
| **Fuente** | GPM IMERG V07 (semihorario, vía Google Earth Engine NASA/GPM_L3/IMERG_V07) sumado al día local |
| **Código que la produce** | `src/ins_dengue/sources/climate_raster.py` |
| **Ubicación en el lago** | `data/silver/clima_imerg/semanal/epi_year=<año>.parquet` |
| **Tabla en PostgreSQL** | `dengue.clima_imerg_semanal` |

> Las variables de tipo suma (lluvia, ET₀) son acumulados semanales: nunca se promedian.

| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |
|---|---|---|---|---|---|
| `lon` 🔑 | DOUBLE (double precision) | grados | Longitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -180, ≤ 180 |
| `lat` 🔑 | DOUBLE (double precision) | grados | Latitud del centro del píxel nativo (WGS84) | rejilla nativa de la fuente | no nulo, ≥ -90, ≤ 90 |
| `epi_year` 🔑 | SMALLINT (smallint) |  | Año epidemiológico MMWR | calendario MMWR | no nulo, ≥ 2005, ≤ 2100 |
| `epi_week` 🔑 | TINYINT (smallint) |  | Semana epidemiológica MMWR (domingo-sábado) | calendario MMWR | no nulo, ≥ 1, ≤ 53 |
| `precip_mm` | FLOAT (real) | mm | precipitation: suma de los días de la semana | imerg.precipitation diario → suma de los días | — |
| `precip_mm_ndays` | TINYINT (smallint) | días | Días con dato de precip_mm en la semana | conteo | no nulo, ≥ 0, ≤ 7 |
