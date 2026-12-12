---
name: revisar-calidad-dengue
description: Revisa y explica la calidad del data storage de dengue (contratos, reportes, anomalías por año o municipio). Úsala cuando pregunten si los datos están bien o algo no cuadra.
---

# Revisar calidad

1. `uv run ins-dengue validate` y `uv run pytest -m data -v`.
2. Lee `data/reports/` (`corrida.json`, `tiempos.json`, `casos_municipio_fuera_mgn.csv`).
3. Consultas con DuckDB sobre Parquet, sin cargar todo:
   `SELECT epi_year, cod_eve, count(*) FROM read_parquet('data/silver/casos_dengue/*/*.parquet') GROUP BY ALL ORDER BY ALL`.
4. Compara con las cifras de referencia de `handoff/HANDOFF.md`.
