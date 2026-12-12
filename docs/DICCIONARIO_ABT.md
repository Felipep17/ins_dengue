# Diccionario del ABT — tablas para modelar dengue municipal semanal

> **Generado automáticamente** desde `src/ins_dengue/abt/features.py` y `src/ins_dengue/abt/schema.py`
> con `uv run ins-dengue docs`. No lo edites a mano. `ins-dengue docs --check` (y la CI) fallan si quedó
> desactualizado.

## Las 5 tablas

| Tabla | Grano (una fila =) | Qué contiene | Ubicación |
|---|---|---|---|
| `abt_base` | municipio × semana epidemiológica t (todo alineado a t) | 78 columnas. Base alineada: objetivos, exposición, clima municipal imputado, variables derivadas, ventanas (solo pasado), anomalías, historia de casos, ENSO y estacionalidad, todo en la semana t. Excluye municipio-semanas en que el municipio no existía. | `data/gold/abt/abt_base/epi_year=<año>.parquet` |
| `abt_h1` | municipio × semana objetivo T (pronóstico a 1 semana) | 238 columnas. Pronóstico directo a 1 semana(s): objetivos en T; predictores observados en el origen O = T − 1 y en las 3 semanas anteriores (sufijos _o0 … _o3). Sin información posterior a O. | `data/gold/abt/abt_h1/epi_year=<año>.parquet` |
| `abt_h2` | municipio × semana objetivo T (pronóstico a 2 semanas) | 238 columnas. Pronóstico directo a 2 semana(s): objetivos en T; predictores observados en el origen O = T − 2 y en las 3 semanas anteriores (sufijos _o0 … _o3). Sin información posterior a O. | `data/gold/abt/abt_h2/epi_year=<año>.parquet` |
| `abt_h3` | municipio × semana objetivo T (pronóstico a 3 semanas) | 238 columnas. Pronóstico directo a 3 semana(s): objetivos en T; predictores observados en el origen O = T − 3 y en las 3 semanas anteriores (sufijos _o0 … _o3). Sin información posterior a O. | `data/gold/abt/abt_h3/epi_year=<año>.parquet` |
| `abt_h4` | municipio × semana objetivo T (pronóstico a 4 semanas) | 238 columnas. Pronóstico directo a 4 semana(s): objetivos en T; predictores observados en el origen O = T − 4 y en las 3 semanas anteriores (sufijos _o0 … _o3). Sin información posterior a O. | `data/gold/abt/abt_h4/epi_year=<año>.parquet` |

* **Unidad de modelado**: municipio (`cod_mpio`) × semana epidemiológica MMWR (`epi_year`, `epi_week`,
  con índice consecutivo `id_tiempo`, 0 = 2007-W01). Las semanas sin notificación valen **0 casos**.
* **Pronóstico directo** por horizonte: con la información disponible en la semana actual *O* se
  pronostica *T = O + h* para h = 1, 2, 3, 4, una tabla por horizonte. En `abt_h{h}` el objetivo está
  en la fila *T* y cada predictor dinámico aparece 4 veces, en el origen y sus 3 semanas previas:
  sufijos `_o0`, `_o1`, `_o2`, `_o3`. Ninguna columna usa información posterior a *O*.
* **Llave** de todas: (`cod_mpio`, `epi_year`, `epi_week`) ⇔ (`cod_mpio`, `id_tiempo`). `abt_h{h}` se une
  a `abt_base` por (`cod_mpio`, `id_tiempo`) en *T* (objetivos) o por (`cod_mpio`, `id_tiempo_origen`) en *O*.
* **Espacial**: `cod_mpio` une con `municipios` (geometría MGN en el data storage) y `lon`/`lat`/`area_km2`
  van en la tabla; con eso se arma cualquier estructura de vecindad cuando se modele.
* **Exclusiones**: municipio-semanas en que el municipio aún no existía (sin población publicada).
  `abt_h{h}` además pierde las primeras h + 3 semanas de cada serie (no tienen origen completo).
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

Columna **En `abt_h{h}`**: *objetivo T* (se pone en la semana objetivo), *rezagada* (aparece como
`<var>_o0` … `<var>_o3`), *estática* (una vez, no cambia en el tiempo), *llave*, o *solo base*.

### Llaves e índices

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `cod_mpio` | VARCHAR |  | Código DIVIPOLA del municipio | municipios.cod_mpio | llave | sin nulos |
| `epi_year` | SMALLINT |  | Año epidemiológico MMWR de la fila | calendario_epi | llave | ≥ 2007, ≤ 2100, sin nulos |
| `epi_week` | TINYINT |  | Semana epidemiológica MMWR de la fila | calendario_epi | llave | ≥ 1, ≤ 53, sin nulos |
| `week_start` | DATE |  | Domingo que abre la semana | calendario_epi | llave | sin nulos |
| `id_tiempo` | INTEGER |  | Índice consecutivo de la semana (0 = 2007-W01) | calendario_epi.week_index | llave | ≥ 0, sin nulos |
| `cod_dpto` | VARCHAR |  | Código DIVIPOLA del departamento | municipios.cod_dpto | llave | sin nulos |

### Objetivos (lo que se pronostica)

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `casos_total` | INTEGER | casos | Casos de dengue + dengue grave (210 + 220) notificados en la semana; 0 si no hubo | casos_semanales.casos_total | objetivo T + rezagada | ≥ 0, sin nulos |
| `casos_dengue_grave` | INTEGER | casos | Casos de dengue grave (220) | casos_semanales.casos_dengue_grave | objetivo T | ≥ 0, sin nulos |
| `muertes_dengue` | INTEGER | muertes | Mortalidad por dengue (580) | casos_semanales.muertes_dengue | objetivo T | ≥ 0, sin nulos |
| `tasa_cruda_100k` | FLOAT | casos por 100 000 hab. | casos_total / pob_total × 10⁵ | derivada | objetivo T | ≥ 0, sin nulos |
| `tasa_eb_global_100k` | FLOAT | casos por 100 000 hab. | Tasa suavizada por Bayes empírico (Marshall) hacia la media nacional de la semana | derivada: abt/eb.py::eb_global sobre casos_total y pob_total | objetivo T + rezagada | ≥ 0, sin nulos |

### Exposición / denominador

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `pob_total` | FLOAT | personas | Población interpolada a la semana (denominador; usar log como offset) | poblacion_municipal_semanal.pob_total | rezagada | ≥ 1, sin nulos |
| `log_pob` | FLOAT | log(personas) | ln(pob_total): offset de modelos de conteo (Poisson/NB) | derivada | rezagada | sin nulos |
| `prop_urbana` | FLOAT | fracción | Población en cabecera / total | poblacion_municipal_semanal.prop_urbana | rezagada | ≥ 0, ≤ 1, sin nulos |
| `densidad_hab_km2` | FLOAT | hab./km² | pob_total / area_km2 | derivada | rezagada | ≥ 0, sin nulos |

### Clima municipal semanal (join espacial municipio × píxel)

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `precip_mm` | FLOAT | mm/semana | Lluvia ACUMULADA en la semana (lámina media municipal ponderada por área) | clima_imerg_semanal.precip_mm → media ponderada por clima_*_cruce_municipio.peso; imputada (ver precip_mm_imp) | rezagada | sin nulos |
| `temp_media_c` | FLOAT | °C | Temperatura media del aire a 2 m (media semanal) | clima_agera5_semanal.temp_media_c → media ponderada por clima_*_cruce_municipio.peso; imputada (ver temp_media_c_imp) | rezagada | sin nulos |
| `temp_max_c` | FLOAT | °C | Temperatura máxima diaria (media semanal) | clima_agera5_semanal.temp_max_c → media ponderada por clima_*_cruce_municipio.peso; imputada (ver temp_max_c_imp) | rezagada | sin nulos |
| `temp_min_c` | FLOAT | °C | Temperatura mínima diaria (media semanal) | clima_agera5_semanal.temp_min_c → media ponderada por clima_*_cruce_municipio.peso; imputada (ver temp_min_c_imp) | rezagada | sin nulos |
| `punto_rocio_c` | FLOAT | °C | Punto de rocío a 2 m (media semanal) | clima_agera5_semanal.punto_rocio_c → media ponderada por clima_*_cruce_municipio.peso; imputada (ver punto_rocio_c_imp) | rezagada | sin nulos |
| `hr_max_pct` | FLOAT | % | Humedad relativa máxima diaria (media semanal) | clima_agera5_semanal.hr_max_pct → media ponderada por clima_*_cruce_municipio.peso; imputada (ver hr_max_pct_imp) | rezagada | sin nulos |
| `hr_min_pct` | FLOAT | % | Humedad relativa mínima diaria (media semanal) | clima_agera5_semanal.hr_min_pct → media ponderada por clima_*_cruce_municipio.peso; imputada (ver hr_min_pct_imp) | rezagada | sin nulos |
| `vpd_hpa` | FLOAT | hPa | Déficit de presión de vapor a la hora de Tmáx (media semanal) | clima_agera5_semanal.vpd_hpa → media ponderada por clima_*_cruce_municipio.peso; imputada (ver vpd_hpa_imp) | rezagada | sin nulos |
| `et0_mm` | FLOAT | mm/semana | Evapotranspiración de referencia ACUMULADA en la semana | clima_agera5_semanal.et0_mm → media ponderada por clima_*_cruce_municipio.peso; imputada (ver et0_mm_imp) | rezagada | sin nulos |

### Banderas de calidad (imputación)

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `precip_mm_imp` | TINYINT |  | Imputación de precip_mm: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino | derivada: abt/impute.py | solo base | ≥ 0, ≤ 2, sin nulos |
| `temp_media_c_imp` | TINYINT |  | Imputación de temp_media_c: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino | derivada: abt/impute.py | solo base | ≥ 0, ≤ 2, sin nulos |
| `temp_max_c_imp` | TINYINT |  | Imputación de temp_max_c: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino | derivada: abt/impute.py | solo base | ≥ 0, ≤ 2, sin nulos |
| `temp_min_c_imp` | TINYINT |  | Imputación de temp_min_c: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino | derivada: abt/impute.py | solo base | ≥ 0, ≤ 2, sin nulos |
| `punto_rocio_c_imp` | TINYINT |  | Imputación de punto_rocio_c: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino | derivada: abt/impute.py | solo base | ≥ 0, ≤ 2, sin nulos |
| `hr_max_pct_imp` | TINYINT |  | Imputación de hr_max_pct: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino | derivada: abt/impute.py | solo base | ≥ 0, ≤ 2, sin nulos |
| `hr_min_pct_imp` | TINYINT |  | Imputación de hr_min_pct: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino | derivada: abt/impute.py | solo base | ≥ 0, ≤ 2, sin nulos |
| `vpd_hpa_imp` | TINYINT |  | Imputación de vpd_hpa: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino | derivada: abt/impute.py | solo base | ≥ 0, ≤ 2, sin nulos |
| `et0_mm_imp` | TINYINT |  | Imputación de et0_mm: 0 observado, 1 spline PCHIP/borde, 2 municipio vecino | derivada: abt/impute.py | solo base | ≥ 0, ≤ 2, sin nulos |

### Clima: características derivadas (feature engineering)

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `rango_termico_c` | FLOAT | °C | temp_max_c − temp_min_c (oscilación diaria media) | derivada | rezagada | sin nulos |
| `balance_hidrico_mm` | FLOAT | mm/semana | precip_mm − et0_mm (exceso > 0, déficit < 0); base de índices tipo SPEI | derivada | rezagada | sin nulos |
| `aptitud_termica` | FLOAT | 0-1 | Aptitud térmica relativa para la transmisión por Aedes aegypti: curva de Brière con mínimo 17.8 °C, máximo 34.6 °C y óptimo ≈ 29 °C (envolvente de Mordecai et al. 2017), normalizada a 1 | derivada de temp_media_c | rezagada | ≥ 0, ≤ 1, sin nulos |
| `presion_vapor_hpa` | FLOAT | hPa | Presión de vapor real (humedad absoluta) desde el punto de rocío, fórmula de Magnus: 6.112·exp(17.67·Td / (Td + 243.5)) | derivada de punto_rocio_c | rezagada | ≥ 0, sin nulos |
| `grados_dia` | FLOAT | °C·día | Grados-día de desarrollo sobre 17.8 °C en la semana: max(temp_media_c − 17.8, 0) × 7 (el calor acelera el ciclo del vector y la incubación extrínseca del virus) | derivada de temp_media_c | rezagada | ≥ 0, sin nulos |
| `idoneidad_clima` | FLOAT | 0-1 | aptitud_termica × hr_min_pct / 100: idoneidad conjunta de temperatura y humedad | derivada | rezagada | ≥ 0, ≤ 1, sin nulos |
| `lluvia_extrema` | TINYINT | 0/1 | 1 si precip_mm supera el percentil 90 del municipio para esa época (referencia 2007-2019) | derivada | rezagada | ≥ 0, ≤ 1, sin nulos |
| `semanas_secas_consec` | SMALLINT | semanas | Semanas consecutivas, hasta t, con precip_mm bajo el percentil 20 del municipio (referencia 2007-2019): sequía y almacenamiento de agua | derivada | rezagada | ≥ 0, sin nulos |

### Clima: ventanas móviles (solo pasado)

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `precip_acum_2s` | FLOAT | mm | Lluvia ACUMULADA en las 2 semanas que terminan en t (suma) | derivada | rezagada | sin nulos |
| `grados_dia_acum_4s` | FLOAT | °C·día | Grados-día acumulados en 4 semanas | derivada | rezagada | sin nulos |
| `grados_dia_acum_8s` | FLOAT | °C·día | Grados-día acumulados en 8 semanas | derivada | rezagada | sin nulos |
| `vpd_4s` | FLOAT | hPa | Media de vpd_hpa en 4 semanas | derivada | rezagada | sin nulos |
| `precip_acum_4s` | FLOAT | mm | Lluvia ACUMULADA en las 4 semanas que terminan en t (suma) | derivada | rezagada | sin nulos |
| `balance_acum_4s` | FLOAT | mm | Balance hídrico acumulado en 4 semanas (suma) | derivada | rezagada | sin nulos |
| `temp_media_4s` | FLOAT | °C | Media de temp_media_c en 4 semanas | derivada | rezagada | sin nulos |
| `hr_min_4s` | FLOAT | % | Media de hr_min_pct en 4 semanas | derivada | rezagada | sin nulos |
| `precip_acum_8s` | FLOAT | mm | Lluvia ACUMULADA en las 8 semanas que terminan en t (suma) | derivada | rezagada | sin nulos |
| `balance_acum_8s` | FLOAT | mm | Balance hídrico acumulado en 8 semanas (suma) | derivada | rezagada | sin nulos |
| `temp_media_8s` | FLOAT | °C | Media de temp_media_c en 8 semanas | derivada | rezagada | sin nulos |
| `hr_min_8s` | FLOAT | % | Media de hr_min_pct en 8 semanas | derivada | rezagada | sin nulos |
| `precip_acum_12s` | FLOAT | mm | Lluvia ACUMULADA en las 12 semanas que terminan en t (suma) | derivada | rezagada | sin nulos |
| `balance_acum_12s` | FLOAT | mm | Balance hídrico acumulado en 12 semanas (suma) | derivada | rezagada | sin nulos |
| `temp_media_12s` | FLOAT | °C | Media de temp_media_c en 12 semanas | derivada | rezagada | sin nulos |
| `hr_min_12s` | FLOAT | % | Media de hr_min_pct en 12 semanas | derivada | rezagada | sin nulos |

### Clima: anomalías frente a la climatología

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `precip_mm_anom_z` | FLOAT | desv. estándar | Anomalía estandarizada de precip_mm frente a la climatología del municipio para esa semana del año (referencia fija 2007-2019, sin datos del periodo de prueba) | derivada | rezagada | admite nulo |
| `temp_media_c_anom_z` | FLOAT | desv. estándar | Anomalía estandarizada de temp_media_c frente a la climatología del municipio para esa semana del año (referencia fija 2007-2019, sin datos del periodo de prueba) | derivada | rezagada | admite nulo |
| `hr_min_pct_anom_z` | FLOAT | desv. estándar | Anomalía estandarizada de hr_min_pct frente a la climatología del municipio para esa semana del año (referencia fija 2007-2019, sin datos del periodo de prueba) | derivada | rezagada | admite nulo |

### Historia de casos (autorregresivas)

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `log1p_casos` | FLOAT |  | ln(1 + casos_total) | derivada | rezagada | sin nulos |
| `casos_acum_4s` | FLOAT | casos | Casos en las 4 semanas que terminan en t | derivada | rezagada | sin nulos |
| `casos_acum_8s` | FLOAT | casos | Casos en las 8 semanas que terminan en t | derivada | rezagada | sin nulos |
| `casos_acum_52s` | FLOAT | casos | Casos en las 52 semanas que terminan en t (proxy de inmunidad reciente) | derivada | rezagada | sin nulos |
| `tasa_eb_global_4s` | FLOAT | casos por 100 000 hab. | Media de tasa_eb_global_100k en 4 semanas | derivada | rezagada | sin nulos |

### El Niño / La Niña (nacional, sin fuga de información)

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `nino34_ssta` | FLOAT | °C | Anomalía semanal SST Niño 3.4 | enso_semanal.nino34_ssta | rezagada | sin nulos |
| `nino12_ssta` | FLOAT | °C | Anomalía semanal SST Niño 1+2 | enso_semanal.nino12_ssta | rezagada | sin nulos |
| `oni` | FLOAT | °C | ONI publicado a la fecha | enso_semanal.oni | rezagada | sin nulos |
| `mei_v2` | FLOAT | adim. | MEI v2 publicado a la fecha | enso_semanal.mei_v2 | rezagada | sin nulos |
| `nino34_ssta_12s` | FLOAT | °C | Media de nino34_ssta en 12 semanas | derivada | rezagada | sin nulos |
| `enso_estado` | VARCHAR |  | nino / nina / neutral según el ONI publicado (tiempo real) | enso_semanal.enso_estado | rezagada | sin nulos |

### Estacionalidad

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `sen_semana` | FLOAT |  | sin(2π·epi_week/52.18) | derivada | rezagada | ≥ -1, ≤ 1, sin nulos |
| `cos_semana` | FLOAT |  | cos(2π·epi_week/52.18) | derivada | rezagada | ≥ -1, ≤ 1, sin nulos |

### Atributos espaciales (para modelos espacio-temporales)

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `lon` | FLOAT | grados | Longitud del punto representativo del municipio | municipios.lon | estática | sin nulos |
| `lat` | FLOAT | grados | Latitud del punto representativo del municipio | municipios.lat | estática | sin nulos |
| `area_km2` | FLOAT | km² | Área municipal (EPSG:9377) | municipios.area_km2 | estática | sin nulos |

### Covariables estáticas del municipio

| Variable | Tipo | Unidad | Descripción | Origen | En `abt_h{h}` | Reglas |
|---|---|---|---|---|---|---|
| `nbi_total` | FLOAT | % | Personas con NBI (CNPV 2018); nulo si el municipio no existía en 2018 | nbi_municipal.nbi_total | estática | admite nulo |
| `nbi_servicios` | FLOAT | % | Componente servicios del NBI (agua/saneamiento) | nbi_municipal.nbi_total_servicios | estática | admite nulo |

### Columnas propias de `abt_h{h}`

| Columna | Descripción |
|---|---|
| `horizonte` | h, constante en la tabla (semanas entre el origen y el objetivo) |
| `id_tiempo_origen` | id_tiempo de la semana de origen O = T − h |
| `<var>_o0` | valor de `<var>` en O = T − h |
| `<var>_o1` | valor de `<var>` en O − 1 = T − h − 1 |
| `<var>_o2` | valor de `<var>` en O − 2 = T − h − 2 |
| `<var>_o3` | valor de `<var>` en O − 3 = T − h − 3 |
