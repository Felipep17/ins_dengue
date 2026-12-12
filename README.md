# ins_dengue — data storage y tablas para pronosticar dengue en Colombia

Pipeline reproducible que descarga, limpia, valida y organiza **todos los datos para pronosticar casos de dengue por
municipio y semana epidemiológica en Colombia** (convocatoria 2026 del EpiModelling Hub del INS), y deja listas las
tablas analíticas (ABT) para pronosticar a 1, 2, 3 y 4 semanas.

| Qué | Fuente | Resultado |
|---|---|---|
| Casos de dengue, dengue grave y mortalidad 2007-2025 | SIVIGILA (INS), microdatos públicos | casos individuales limpios + conteos municipio × semana (0 si no hubo) |
| Población municipal 2005-2042 | DANE, proyecciones CNPV 2018 | anual y semanal, con bandera de municipio existente |
| Polígonos municipales | DANE, MGN | geometría, área, punto representativo |
| Pobreza estructural | DANE, CNPV 2018 (NBI) | NBI total y por componentes |
| El Niño / La Niña | NOAA CPC y PSL | Niño 3.4, Niño 1+2, ONI, MEI v2 alineados sin fuga de información |
| Lluvia | NASA IMERG V07 (0.1°, vía Google Earth Engine) | acumulado diario en hora local → semanal por píxel y por municipio |
| Temperatura, humedad, VPD, ET₀ | Copernicus AgERA5 v2.0 (0.1°, diario) | semanal por píxel y por municipio |

Todo queda en Parquet (`data/`) y opcionalmente en **PostgreSQL/PostGIS** (Docker), visible en DBeaver.

## Arquitectura

```
descargas (data/raw, con manifiesto sha256)
   └─► silver: una tabla por fuente, en su resolución nativa, validada contra su contrato  (data/silver)
          └─► ABT: abt_base + abt_h1..abt_h4 (data/gold/abt)  ──► modelos de pronóstico
          └─► PostgreSQL/PostGIS (esquema dengue)            ──► DBeaver, SQL
```

* **Data storage sin joins**: una tabla por fuente con sus llaves (`cod_mpio`, `epi_year`+`epi_week`, `lon`+`lat`).
* **ABT**: une todo a municipio × semana. `abt_base` (78 columnas) alinea todo a la semana *t*; `abt_h{h}` (238
  columnas) pone el objetivo en la semana *T* y los predictores en *T − h* y sus 3 semanas previas (pronóstico directo).
* **Contratos de datos** en `src/ins_dengue/schema.py` y `src/ins_dengue/abt/features.py`: de ahí salen la validación,
  los diccionarios, los comentarios de PostgreSQL y los diagramas.

![Modelo final](docs/figuras/modelo_abt.png)

## Instalación

Requisitos: [uv](https://docs.astral.sh/uv/) (gestiona Python 3.12 solo), git, y opcionalmente Docker Desktop
(para PostgreSQL) y Graphviz (para regenerar diagramas).

**Windows (PowerShell):**

```powershell
winget install --id=astral-sh.uv -e
winget install --id=Git.Git -e
winget install --id=Graphviz.Graphviz -e        # opcional
git clone https://github.com/<organizacion-o-usuario>/ins_dengue.git
cd ins_dengue
uv sync --extra clima
Copy-Item .env.example .env                       # y completa las credenciales de clima
uv run pytest                                     # pruebas con datos sintéticos (no necesita internet)
```

**Mac / Linux:**

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
git clone https://github.com/<organizacion-o-usuario>/ins_dengue.git && cd ins_dengue
uv sync --extra clima && cp .env.example .env && uv run pytest
```

### Credenciales de clima (solo en `.env`, nunca en el repo)

* **AgERA5**: cuenta en https://cds.climate.copernicus.eu → acepta la licencia del dataset
  *Agrometeorological indicators* → copia tu API key en `CDSAPI_KEY`.
* **IMERG** (por defecto vía Google Earth Engine): `uv run earthengine authenticate` una vez y, si hace falta,
  `GEE_PROJECT=<proyecto de Google Cloud con Earth Engine>`. Alternativa sin Google: `backend: earthdata` en
  `config/pipeline.yaml` y cuenta de https://urs.earthdata.nasa.gov (`EARTHDATA_USERNAME`, `EARTHDATA_PASSWORD`, autorizar
  *NASA GESDISC DATA ARCHIVE*).

## Uso

```bash
uv run ins-dengue download            # SIVIGILA, DANE (población, MGN, NBI), ENSO → data/raw (idempotente)
uv run ins-dengue build               # silver validado: casos, casos semanales, población, MGN, NBI, ENSO
uv run ins-dengue download-climate    # IMERG + AgERA5 diarios 2007 → hoy, recortados a Colombia (horas)
uv run ins-dengue climate             # clima nativo: píxeles, semanal por año, cruce municipio↔píxel
uv run ins-dengue validate            # todo el lago contra sus contratos
uv run ins-dengue abt                 # abt_base + abt_h1..h4 en data/gold/abt (≈ 2 min)
uv run python scripts/series_temporales.py   # series nacional/departamental + figura
uv run ins-dengue run --con-clima     # todo lo anterior de corrido
```

PostgreSQL/PostGIS (DBeaver: `localhost:5434`, base `dengue`, usuario `dengue`, clave la de `.env`):

```bash
docker compose up -d db
uv run ins-dengue load-db             # agrega --con-abt para cargar también el ABT (esquema abt)
```

Cargar el ABT para modelar (lee solo los años y columnas pedidos):

```python
from ins_dengue.abt.io import load_abt
df = load_abt(1, years=range(2015, 2026), columns=["cod_mpio", "id_tiempo", "casos_total", "precip_acum_4s_o0"])
```

## Documentación

| Documento | Contenido |
|---|---|
| [`docs/DOCUMENTACION.md`](docs/DOCUMENTACION.md) | Fuentes y disponibilidad, reglas de limpieza, decisiones del ABT, literatura con DOI |
| [`docs/DICCIONARIO_DATOS.md`](docs/DICCIONARIO_DATOS.md) | Cada tabla y columna del data storage: tipo, unidad, origen, reglas (generado) |
| [`docs/DICCIONARIO_ABT.md`](docs/DICCIONARIO_ABT.md) | Cada variable del ABT y su rol en las tablas por horizonte (generado) |
| [`docs/MEJORAS.md`](docs/MEJORAS.md) | Mejoras hechas y pendientes, priorizadas |
| `docs/figuras/` | Modelo relacional, modelo final con el ABT, series temporales, estado del data storage |
| [`handoff/HANDOFF.md`](handoff/HANDOFF.md) | Estado y próximos pasos para quien retome el proyecto |

Regenerar diccionarios y diagramas: `uv run ins-dengue docs && uv run ins-dengue erd`.

## Estructura

```
config/pipeline.yaml        fuentes, URL, años, variables de clima (sin credenciales)
src/ins_dengue/
  sources/                  un módulo por fuente (sivigila, dane_population, mgn, cnpv, enso, climate_*)
  domain/                   semana epidemiológica MMWR y códigos DIVIPOLA
  transform/                casos individuales → conteos semanales
  quality/                  contratos y chequeos
  storage/                  carga a PostgreSQL/PostGIS
  abt/                      registro de variables, clima municipal, imputación, Bayes empírico, construcción y carga
  schema.py                 contratos del data storage
  pipeline.py, cli.py       orquestación y comandos
tests/                      pruebas unitarias y de punta a punta con datos sintéticos (+ marcadores data y postgres)
scripts/                    series temporales y figuras
```

## Calidad

```bash
uv run ruff check src tests scripts && uv run ruff format --check src tests scripts
uv run ins-dengue docs --check   # diccionarios al día
uv run pytest                    # unitarias + punta a punta sintética
uv run pytest -m data            # sobre el lago real
uv run pytest -m postgres        # integración con PostGIS
```

La CI de GitHub (`.github/workflows/ci.yml`) corre lint, diccionarios, pruebas e integración con PostGIS.

## Equipo

Andrés Sebastián Palomino, Diego Fernando Agudelo, danipipe777.
