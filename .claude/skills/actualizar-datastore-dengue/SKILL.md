---
name: actualizar-datastore-dengue
description: Actualiza el data storage de dengue (descargas, silver, clima, ABT, PostgreSQL) de punta a punta. Úsala cuando pidan refrescar datos o correr el pipeline.
---

# Actualizar el data storage

1. `uv sync --extra clima` y revisa que `.env` tenga `CDSAPI_KEY` y `EARTHDATA_*` (no imprimas sus valores).
2. `uv run ins-dengue download` (idempotente; ENSO se refresca siempre).
3. `uv run ins-dengue build` → si un contrato falla, lee el mensaje: es un cambio de formato de la fuente.
4. `uv run ins-dengue download-climate` (largo; del año más viejo al más reciente) y `uv run ins-dengue climate`.
5. `uv run ins-dengue validate` y `uv run pytest -m data`.
6. `uv run ins-dengue abt` y `uv run python scripts/series_temporales.py`.
7. Opcional: `docker compose up -d db && uv run ins-dengue load-db --con-abt`.
8. Actualiza las cifras de `handoff/HANDOFF.md`.
