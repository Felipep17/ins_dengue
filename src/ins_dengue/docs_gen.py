"""Genera ``docs/DICCIONARIO_DATOS.md`` desde los contratos (``schema.py``). Determinista: sin fechas
ni conteos, para que ``ins-dengue docs --check`` detecte un diccionario desactualizado."""

from __future__ import annotations

from ins_dengue.schema import Table

HEADER = """# Diccionario de datos — data storage de dengue

> **Generado automáticamente** desde `src/ins_dengue/schema.py` con `uv run ins-dengue docs`.
> No lo edites a mano: cambia el contrato y regenera. `uv run pytest` falla si quedó desactualizado.

Convenciones:

* **Llaves**: `cod_mpio` (DIVIPOLA, texto de 5 dígitos), `epi_year` + `epi_week` (semana MMWR, domingo-sábado),
  `lon` + `lat` (centro del píxel nativo, WGS84). Ninguna tabla está unida a otra: los joins viven en el ABT.
* **Tipos** lógicos de Parquet/DuckDB; entre paréntesis, el tipo en PostgreSQL.
* **Reglas**: lo que valida el contrato antes de publicar la tabla (un incumplimiento detiene el pipeline).
* **Niveles**: `caso` (registro individual), `municipal`, `nacional` (igual para todo el país) y `raster` (píxel).
"""


def _table_md(t: Table) -> str:
    pk = ", ".join(f"`{c}`" for c in t.primary_key) or "— (sin llave natural)"
    lines = [
        f"## `{t.name}`",
        "",
        t.description,
        "",
        f"| | |\n|---|---|\n| **Nivel** | {t.level} |\n| **Grano (una fila =)** | {t.grain} |\n"
        f"| **Llave primaria** | {pk} |\n| **Fuente** | {t.source} |"
        + (f"\n| **Actualización** | {t.refresh} |" if t.refresh else "")
        + "".join(f"\n| **Descarga** | {u} |" for u in t.urls)
        + (f"\n| **Archivos crudos** | `{t.raw_files}` |" if t.raw_files else "")
        + (f"\n| **Código que la produce** | `{t.module}` |" if t.module else "")
        + (f"\n| **Ubicación en el lago** | `{t.lake_path}` |" if t.lake_path else "")
        + f"\n| **Tabla en PostgreSQL** | `dengue.{t.name}` |",
        "",
    ]
    lines += [f"> {n}" for n in t.notes] + ([""] if t.notes else [])
    lines += [
        "| Columna | Tipo | Unidad | Descripción | Origen (de dónde sale) | Reglas |",
        "|---|---|---|---|---|---|",
    ]
    for c in t.columns:
        key = " 🔑" if c.name in t.primary_key else ""
        lines.append(
            f"| `{c.name}`{key} | {c.dtype} ({c.pg_type}) | {c.unit} | {c.description} | {c.origin} | {c.rule()} |"
        )
    return "\n".join(lines) + "\n"


def render(tables: dict[str, Table]) -> str:
    order = {"caso": 0, "municipal": 1, "nacional": 2, "raster": 3}
    ts = sorted(tables.values(), key=lambda t: (order[t.level], t.name))
    index = ["## Índice", "", "| Tabla | Nivel | Grano | Llave |", "|---|---|---|---|"]
    index += [f"| [`{t.name}`](#{t.name}) | {t.level} | {t.grain} | {', '.join(t.primary_key) or '—'} |" for t in ts]
    return HEADER + "\n" + "\n".join(index) + "\n\n" + "\n".join(_table_md(t) for t in ts)
