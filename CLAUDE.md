# Guía para Claude en este repo

* Lee `handoff/HANDOFF.md` (estado y pendientes) y `docs/DOCUMENTACION.md` (fuentes y reglas) antes de cambiar algo.
* El data storage no se une: cada fuente vive en su tabla y resolución. **Los joins viven solo en el ABT** (`src/ins_dengue/abt/`).
* Llaves: `cod_mpio` (DIVIPOLA 5 dígitos, texto), `epi_year`/`epi_week` (MMWR, `domain/epiweek.py`), `lon`/`lat` (centro de píxel nativo).
* **`src/ins_dengue/schema.py` es la fuente de verdad del data storage** y **`src/ins_dengue/abt/features.py` la del ABT**:
  toda tabla, columna o variable nueva se declara ahí con tipo, unidad, reglas y **origen**. Luego `uv run ins-dengue docs`.
* Toda fuente nueva = módulo en `sources/` + contrato en `schema.py` + pruebas sintéticas en `tests/`.
* Lluvia y ET₀ son siempre **sumas** semanales; ventanas solo hacia el pasado; nada posterior al origen en `abt_h{h}`.
* Lo pesado va en DuckDB sobre Parquet o por lotes; nunca cargues todos los casos o todo el clima en pandas.
* Si cambias reglas de limpieza de SIVIGILA, sube `TRANSFORM_VERSION` en `sources/sivigila.py`.
* Credenciales solo en `.env` (gitignored). Nunca en YAML, código ni commits.
* Antes de entregar: `uv run ruff check src tests scripts && uv run ins-dengue docs --check && uv run pytest`.
* Skills del proyecto en `.claude/skills/` (copia en `handoff/skills/`).
