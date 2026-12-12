---
name: usar-abt-dengue
description: Construye, consulta o extiende el ABT de dengue (abt_base y abt_h1..h4, municipio × semana, pronóstico a 1-4 semanas). Úsala para cargar tablas para modelar, agregar una variable o revisar rezagos y fugas.
---

# ABT de dengue

`data/gold/abt/abt_base` (todo alineado a t) y `abt_h{h}` (objetivo en T, predictores en T−h … T−h−3 con sufijos
`_o0`…`_o3`). Parquet por año. Diccionario: `docs/DICCIONARIO_ABT.md`.

* Construir: `uv run ins-dengue abt` (o `--horizonte 2`).
* Cargar: `from ins_dengue.abt.io import load_abt; load_abt(1, years=..., columns=[...])`.
* Agregar variable: declárala en `abt/features.py`, calcúlala en `abt/build.py::build_base` (ventanas solo hacia el
  pasado con `_roll`; lluvia y ET₀ como sumas), luego `ins-dengue docs`, `ins-dengue erd`, `pytest tests/test_abt.py`.
* Fugas: `tests/test_abt.py::test_rezagos_exactos_y_sin_fuga` y `tests/test_data_real.py`.
