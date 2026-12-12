# Documentación — data storage y ABT de dengue (Colombia, municipio × semana epidemiológica)

> Insumo para la convocatoria 2026 del EpiModelling Hub del INS (modelamiento predictivo del dengue).
>
> * Cada tabla y cada variable, con su origen exacto: [`DICCIONARIO_DATOS.md`](DICCIONARIO_DATOS.md) (data storage)
>   y [`DICCIONARIO_ABT.md`](DICCIONARIO_ABT.md) (tablas para modelar). Ambos se generan desde el código.
> * Modelos entidad-relación: `figuras/modelo_relacional.png` (data storage) y `figuras/modelo_abt.png` (final).
> * Mejoras hechas y pendientes: [`MEJORAS.md`](MEJORAS.md).

## 1. Arquitectura

```
data/raw     (bronze)  archivos tal como los publica cada fuente + _manifest.json (url, bytes, sha256, fecha)
data/silver  (silver)  una tabla Parquet por fuente, en su resolución nativa, validada contra su contrato
data/gold    (gold)    ABT: abt_base + abt_h1..abt_h4 (Parquet por año) y series del tablero
PostgreSQL/PostGIS     esquema `dengue` (silver) y opcionalmente `abt`, con comentarios por columna y `dengue._diccionario`
```

Principios:

* **Una tabla por fuente y resolución nativa** en el data storage, sin joins. Los joins viven solo en el ABT.
* **Contratos de datos** (`src/ins_dengue/schema.py`): tipo, unidad, reglas y origen de cada columna. Una tabla que
  incumple su contrato no se publica.
* **Reproducible e idempotente**: lo ya descargado y válido no se vuelve a bajar; escrituras atómicas; manifiesto de
  corrida (`data/reports/corrida.json`) con el commit y los sha256 de las entradas.
* **Lazy / por lotes**: DuckDB sobre Parquet con límite de memoria; el clima se procesa año por año.

| Nivel | Llave | Tablas |
|---|---|---|
| Caso | — | `casos_dengue` |
| Municipal | `cod_mpio` (+ semana) | `municipios`, `casos_semanales`, `poblacion_municipal_anual`, `poblacion_municipal_semanal`, `nbi_municipal` |
| Nacional / tiempo | `epi_year`, `epi_week` | `calendario_epi`, `enso_semanal` |
| Ráster nativo | `lon`, `lat` (+ semana) | `clima_<fuente>_pixeles`, `clima_<fuente>_semanal`, `clima_<fuente>_cruce_municipio` |

## 2. Fuentes, disponibilidad y por qué

| Fuente | Qué aporta | Cobertura | Acceso | Por qué |
|---|---|---|---|---|
| **SIVIGILA (INS)**, eventos 210, 220, 580 | Casos individuales de dengue, dengue grave y mortalidad | 2007-2025 (año cerrado) | Público, Portal SIVIGILA → Microdatos (Excel por año y evento) | Es la fuente oficial del objetivo de la convocatoria |
| **DANE — proyecciones municipales por área** | Denominador (población total, cabecera, rural) | 2005-2042 | Público | Base CNPV 2018; permite tasas y offset |
| **DANE — MGN** (nivel municipio) | Polígonos municipales | vigente | Público (geoportal) | Llave espacial y cruce con el clima |
| **DANE — CNPV 2018 NBI** | Pobreza estructural, servicios | 2018 | Público | Determinante social asociado a criaderos |
| **NOAA CPC / PSL** | Niño 1+2, Niño 3.4 semanales (OISST), ONI, MEI v2 | 1982/1950-hoy, semanal/mensual | Público | ENSO modula la lluvia y la temperatura en Colombia y precede epidemias |
| **IMERG V07** (NASA, vía Google Earth Engine `NASA/GPM_L3/IMERG_V07`) | Lluvia semihoraria 0.1°, sumada al día local de Colombia (UTC−5) | 2000-hoy (≈ 3.5 meses de rezago) | Credenciales de Earth Engine (`earthengine authenticate`) y un proyecto de Google Cloud; alternativa: cuenta NASA Earthdata (`backend: earthdata`) | Lluvia satelital calibrada con pluviómetros; mejor que CHIRPS en operación |
| **AgERA5 v2.0** (Copernicus) | Temperatura media/máx/mín, punto de rocío, HR máx/mín, VPD, ET₀ diarios 0.1° | 1979-hoy (≈ 1 semana de rezago) | Gratis con cuenta CDS | ERA5 corregido a 0.1° para agro/epidemiología; todas las variables térmicas e hídricas que usa la literatura |

Alternativa evaluada: MSWEP v2.8 (GloH2O), que combina satélite, reanálisis y estaciones, pero se entrega por Google Drive previa solicitud; se puede agregar como segunda fuente de lluvia.

Excluidas a propósito: CHIRPS (fallas operativas del servidor CHC), fuentes que no cubren 2007-hoy en todos los
municipios (GOES, SMAP, VIIRS, Sentinel-2) y las redundantes (ERA5-Land, MODIS LST).

**Las URL oficiales cambian.** Están en `config/pipeline.yaml`; si una descarga da 404 se actualiza allí. El portal
SIVIGILA pide registrar el uso de los microdatos (nombre, entidad, propósito): conviene llenarlo una vez.

## 3. Reglas de limpieza

**SIVIGILA** (`sources/sivigila.py`, `TRANSFORM_VERSION = 3`):

* Encabezados normalizados y con alias (cambian entre años). Se lee todo como texto, sin inferir tipos.
* Se excluyen ajustes 6 (descartado) y D (error de digitación).
* Residencia en el exterior (departamento `01` + país) → municipio nulo. Códigos de municipio se normalizan a 5 dígitos.
* Edad convertida a años con `UNI_MED` (1 años, 2 meses, 3 días, 4 horas, 5 minutos); > 110 años → nulo.
* `SEXO = I` → nulo. `AREA` fuera de 1-3 → nulo (en 2008 todo viene como 1: poco confiable ese año).
* Semana de inicio de síntomas calculada con la regla MMWR desde `INI_SIN`.

Diferencias observadas entre años en los Excel: `COD_PAIS_R` vacío en 2007-2019; `AREA = 1` en todo el dengue de 2008;
`AJUSTE` solo 0 en 2008-2010; `SEXO = I` en ~400 registros; `UNI_MED = 0` en ~60; `INI_SIN` vacío en la mortalidad de 2007.

**Casos semanales** (`transform/cases.py`): rejilla completa municipio × semana, 0 donde no hubo casos. Por defecto
residencia y semana de notificación (configurable). Los casos cuyo municipio no está en el MGN quedan en
`data/reports/casos_municipio_fuera_mgn.csv`.

**Población** (`sources/dane_population.py`): `existe = False` (y población nula, no 0) en los años en que el DANE
no publica población para un municipio (creados o suprimidos). Semanal: interpolación lineal entre 30 de junio.

**ENSO** (`sources/enso.py`): cada semana lleva el último valor **ya publicado** al cierre de la semana (SST semanal
+5 días; ONI y MEI hacia el día 10 del mes siguiente). `enso_estado` es tiempo real; `enso_fase_oficial` usa la regla
de 5 trimestres (información futura) y es solo descriptiva.

**Clima** (`sources/climate_download.py`, `sources/climate_raster.py`):

* Descarga diaria recortada al extent de Colombia, del año más viejo al más reciente, un NetCDF por fuente y año.
* Sin remuestreo: IMERG y AgERA5 están en rejillas 0.1° desfasadas 0.05° (no comparten píxel); cada una se agrega por separado.
* Semanal: **lluvia y ET₀ se suman** (mm/semana); temperatura, humedad y VPD se promedian; `<var>_ndays` = días con dato.
* Cruce municipio↔píxel por fracción de área en EPSG:9377 (suma 1 por municipio).
* AgERA5 no tiene celdas terrestres para San Andrés y Providencia; algunas semanas-píxel de La Guajira traen Tmín > Tmáx
  (artefacto del producto): se reporta, no se corrige.

## 4. Calidad

* Contratos bloqueantes en cada tabla (nulos, rangos, dominios, patrón DIVIPOLA, unicidad de la llave).
* `uv run ins-dengue validate` revisa todo el lago; `uv run pytest -m data` corre chequeos sobre los datos reales.
* Pruebas unitarias con datos sintéticos, incluido un flujo completo clima diario → ABT (`tests/test_e2e_sintetico.py`).

## 5. ABT: las tablas para modelar

`uv run ins-dengue abt` construye y valida:

| Tabla | Grano | Columnas |
|---|---|---|
| `abt_base` | municipio × semana *t*, todo alineado a *t* | 78 |
| `abt_h1` … `abt_h4` | municipio × semana objetivo *T*; predictores en *T − h* … *T − h − 3* | 238 |

![Modelo final](figuras/modelo_abt.png)

**Pronóstico directo** (Ben Taieb et al. 2012): con lo observado hasta la semana actual *O* se pronostica *O + 1*, …,
*O + 4*, una tabla (y un modelo) por horizonte. Cada predictor dinámico entra 4 veces (`_o0` = *O*, `_o1` … `_o3`).
Eso cubre el retardo biológico del dengue (ciclo del mosquito ≈ 1-2 semanas, incubación extrínseca 8-12 días e
intrínseca 4-7 días; Chan & Johansson 2012) más la notificación; las ventanas de 8 y 12 semanas cubren rezagos de
1-3 meses de lluvia y temperatura (Lowe et al. 2021; Gasparrini et al. 2010).

Decisiones:

1. **Escala municipal**: clima del píxel al municipio con la fracción de área, media ponderada renormalizada sobre los
   píxeles con dato. Lluvia y ET₀ siguen siendo acumulados semanales (semanas con 4-6 días se reescalan ×7/n; < 4 → nulo).
2. **Objetivo**: casos por residencia y semana de notificación; 0 si no hubo; tasa cruda y **tasa EB** (Bayes empírico
   global de Marshall 1991, por semana) por 100 000 hab.; `log_pob` como offset.
3. **Imputación de clima**: spline monótona PCHIP (Fritsch & Carlson 1980) en huecos ≤ 8 semanas; si no hay serie, el
   municipio más cercano. Cada variable lleva `<var>_imp` (0/1/2).
4. **Feature engineering de clima**: aptitud térmica de Brière (Mordecai et al. 2017), grados-día sobre 17.8 °C, presión
   de vapor (Magnus), rango térmico, balance hídrico P − ET₀, idoneidad temperatura × humedad, lluvia extrema (> P90) y
   rachas secas (< P20) frente a la climatología del municipio, anomalías estandarizadas y ventanas móviles. ENSO: Niño
   3.4, Niño 1+2, ONI, MEI v2, media de 12 semanas y estado en tiempo real.
5. **Exclusiones**: semanas en que el municipio aún no existía.
6. **Espacial**: cada fila lleva `cod_mpio` (une con `municipios`), `lon`, `lat`, `area_km2`. Las estructuras de
   vecindad se arman al modelar.
7. **Climatología de referencia** fija 2007-2019: si el periodo de prueba empieza antes de 2020, recalcúlela solo con
   años de entrenamiento.

Lectura óptima (solo años y columnas pedidos):

```python
from ins_dengue.abt.io import load_abt
df = load_abt(2, years=range(2015, 2026), columns=["cod_mpio", "id_tiempo", "casos_total", "precip_acum_4s_o0"])
```

### Series temporales y tablero

`uv run python scripts/series_temporales.py` agrega `abt_base` a Colombia y a cada departamento (casos sumados; clima
ponderado por población, lluvia acumulada) → `data/gold/tablero/*.csv` y `figuras/series_temporales.png`.

![Series temporales](figuras/series_temporales.png)

## 6. Literatura que justifica las variables

1. Bhatt S et al. (2013). The global distribution and burden of dengue. *Nature*. https://doi.org/10.1038/nature12060
2. Mordecai EA et al. (2017). Detecting the impact of temperature on transmission of Zika, dengue, and chikungunya using mechanistic models. *PLoS NTD*. https://doi.org/10.1371/journal.pntd.0005568
3. Liu-Helmersson J et al. (2014). Vectorial capacity of *Aedes aegypti*: effects of temperature and implications for global dengue epidemic potential. *PLoS ONE*. https://doi.org/10.1371/journal.pone.0089783
4. Chan M, Johansson MA (2012). The incubation periods of dengue viruses. *PLoS ONE*. https://doi.org/10.1371/journal.pone.0050972
5. Lowe R et al. (2021). Combined effects of hydrometeorological hazards and urbanisation on dengue risk in Brazil. *Lancet Planetary Health*. https://doi.org/10.1016/S2542-5196(20)30292-8
6. Gasparrini A, Armstrong B, Kenward MG (2010). Distributed lag non-linear models. *Statistics in Medicine*. https://doi.org/10.1002/sim.3940
7. Johansson MA et al. (2019). An open challenge to advance probabilistic forecasting for dengue epidemics. *PNAS*. https://doi.org/10.1073/pnas.1909865116
8. Ben Taieb S et al. (2012). A review and comparison of strategies for multi-step ahead time series forecasting. *Expert Systems with Applications*. https://doi.org/10.1016/j.eswa.2012.01.039
9. Marshall RJ (1991). Mapping disease and mortality rates using empirical Bayes estimators. *Applied Statistics*. https://doi.org/10.2307/2347593
10. Fritsch FN, Carlson RE (1980). Monotone piecewise cubic interpolation. *SIAM J. Numer. Anal.* https://doi.org/10.1137/0717021
11. Poveda G et al. (2001). Coupling between annual and ENSO timescales in the malaria–climate association in Colombia. *Environ. Health Perspect.* https://doi.org/10.1289/ehp.01109489
12. Huffman GJ et al. (2020). Integrated Multi-satellite Retrievals for the Global Precipitation Measurement (GPM) Mission (IMERG). En *Satellite Precipitation Measurement*. https://doi.org/10.1007/978-3-030-24568-9_19
13. Boogaard H et al. Agrometeorological indicators from 1979 to present derived from reanalysis (AgERA5). Copernicus CDS. https://doi.org/10.24381/cds.6c68c9bb
14. Hersbach H et al. (2020). The ERA5 global reanalysis. *QJRMS*. https://doi.org/10.1002/qj.3803
15. Huang B et al. (2017). Extended Reconstructed Sea Surface Temperature, version 5 (ERSSTv5). *Journal of Climate*. https://doi.org/10.1175/JCLI-D-16-0836.1
16. Huang B et al. (2021). Improvements of the Daily Optimum Interpolation Sea Surface Temperature (DOISST) version 2.1. *Journal of Climate*. https://doi.org/10.1175/JCLI-D-20-0166.1
17. Zhang T et al. (2019). Towards probabilistic multivariate ENSO monitoring. *Geophysical Research Letters*. https://doi.org/10.1029/2019GL083946

DOI 1-12 y 14-17 verificados contra Crossref el 2026-12-11; el 13 es un DOI DataCite del Copernicus CDS.
