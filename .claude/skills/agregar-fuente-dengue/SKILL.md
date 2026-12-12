---
name: agregar-fuente-dengue
description: Agrega una fuente nueva al data storage de dengue (covariable municipal, nacional o ráster) con contrato, linaje, pruebas y documentación.
---

# Agregar una fuente

1. Justifica la fuente con literatura y verifica que cubra 2007-hoy en todos los municipios.
2. Módulo en `src/ins_dengue/sources/<fuente>.py` (lectura tolerante a encabezados, sin credenciales en código).
3. URL en `config/pipeline.yaml`; descarga en `pipeline.download_all` con `Manifest`.
4. Contrato en `schema.py` (tipo, unidad, reglas, origen) + `LINEAGE`; publícala con `_publish` en `pipeline.build`.
5. Prueba sintética en `tests/`; `uv run ins-dengue docs && uv run ins-dengue erd`; documenta en `docs/DOCUMENTACION.md` §2.
