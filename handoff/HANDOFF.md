# Handoff — ins_dengue

_Actualizado: 2026-12-11. Reconstrucción del proyecto en el equipo Windows (carpeta `INS Hub`)._

## Estado

| Pieza | Estado |
|---|---|
| Código: descargas, silver con contratos, clima nativo, ENSO sin fuga, ABT (base + 4 horizontes), PostGIS, diccionarios, diagramas | ✅ escrito y probado con datos sintéticos (42 pruebas) |
| Datos reales en este equipo | ⏳ por descargar: `uv run ins-dengue download` y `build`; clima con credenciales (`download-climate`, horas) |
| PostgreSQL | ⏳ `docker compose up -d db && uv run ins-dengue load-db` |
| Repositorio GitHub privado | ver README; colaboradores: dagudelo30, danipipe777 |

Cifras de la corrida anterior (Mac, 2026-12-05), para contrastar al volver a correr: 1 757 820 casos; `casos_semanales`
1 122 municipios × 992 semanas; ABT 1 111 851 filas en `abt_base` (1 173 municipio-semanas inexistentes excluidas, 20
casos); AgERA5 7 271/7 271 días, IMERG 7 273/7 277; 2025: 121 550 casos (−61 % frente a 2024), pico 2024-S21 con 9 399.

## Pendiente (en orden)

1. Primera corrida real en Windows: `uv sync --extra clima`, `.env`, `download`, `build`, `validate`. Si un portal cambió
   una URL o un encabezado, actualizar `config/pipeline.yaml` o los alias del lector y agregar una prueba.
2. Clima: `download-climate` (deja el PC encendido), luego `climate` y `abt`.
3. `uv run pytest -m data` y comparar con las cifras de arriba.
4. Ver `docs/MEJORAS.md` (prioridad 1: ponderar el clima municipal por población).

## Decisiones vigentes

* Una tabla por fuente y resolución nativa; los joins solo en el ABT.
* Casos por residencia y semana de notificación; también se guardan síntomas y ocurrencia.
* Lluvia IMERG (CHIRPS retirado por fallas operativas); clima AgERA5.
* ENSO alineado por fecha de publicación; `enso_fase_oficial` solo descriptiva.
* ABT de pronóstico directo h = 1..4 con predictores en el origen y 3 semanas previas; EB global; sin CAR/BYM.
