# Oportunidades de mejora (revisión de ingeniería)

## Hecho

| # | Mejora | Por qué | Dónde |
|---|---|---|---|
| 1 | Contratos de datos con tipo, unidad, reglas y origen por columna | Una sola fuente de verdad para validación, diccionario, PostgreSQL y diagramas | `schema.py`, `quality/contracts.py` |
| 2 | Validación bloqueante en una pasada de DuckDB | Ninguna tabla rota llega a silver; sin cargarla en memoria | `contracts.validate` |
| 3 | Descargas idempotentes, atómicas, con manifiesto sha256 | Reproducibilidad y reanudación | `io/http.py` |
| 4 | Clima semanal particionado por año e incremental | Memoria constante con los años | `climate_raster.build_source` |
| 5 | ENSO alineado por fecha de publicación | Sin fuga de información hacia el modelo | `sources/enso.py` |
| 6 | Registro único de variables del ABT | Agregar una variable es una línea; diccionario y contratos salen solos | `abt/features.py` |
| 7 | Rezagos con ventanas `RANGE k PRECEDING` | ≈ 15 s por horizonte; rezago exacto en semanas aunque falten filas | `abt/build.py::horizon_sql` |
| 8 | Diccionarios y diagramas generados, con chequeo en CI | La documentación no se desalinea del código | `docs_gen.py`, `abt/docs.py`, `erd.py` |
| 9 | Prueba de punta a punta con datos sintéticos | Verifica clima diario → semanal → municipio → ABT sin internet | `tests/test_e2e_sintetico.py` |

## Pendiente

| Prioridad | Mejora | Por qué | Esfuerzo |
|---|---|---|---|
| 1 | **Ponderar los píxeles por población dentro del municipio** (GHSL/WorldPop) además de por área | El clima municipal promedia todo el territorio: Bogotá (Sumapaz) queda ≈ 9 °C, Medellín ≈ 16 °C y Cali ≈ 18.5 °C, unos 5 °C bajo lo urbano; subestima la aptitud térmica donde vive la gente | 1 día |
| 2 | Validar las URL y formatos de 2026 del portal SIVIGILA y del DANE en la primera corrida en este equipo | Los portales cambian rutas y encabezados | 1 h |
| 3 | Climatología solo con años de entrenamiento (`BASELINE` según el corte de validación) | Evitar fuga si la prueba cae antes de 2020 | 1 h |
| 4 | Validación cruzada temporal (rolling origin) sobre `abt_h{h}` | Evaluación sin fugas | 2 h |
| 5 | Bandera de IMERG provisional (Late vs Final) | Los últimos meses se reemplazan | 2 h |
| 6 | Snapshots inmutables del lago para entrenar | Reentrenar con exactamente los mismos datos | medio día |
| 7 | Tipado estático (mypy/pyright) en CI | Errores de interfaz antes de correr | 2-4 h |
| 8 | Ejecución programada de `download → build → climate → abt` con alerta | Mantener todo al día | 2 h |
| 9 | Covariables estáticas: altitud (Copernicus DEM), IPM 2018, cobertura de acueducto | Con contrato y linaje desde el inicio | 2-4 h c/u |
