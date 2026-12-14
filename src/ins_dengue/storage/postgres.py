"""Lago (Parquet) → PostgreSQL/PostGIS, esquema ``dengue``: COPY por lotes, tipos del contrato y comentarios.

La conexión sale de ``POSTGRES_*`` en ``.env`` (por defecto la base de ``docker compose up -d db``).
"""

from __future__ import annotations

import io
import logging
import os
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

from ins_dengue.schema import Table

log = logging.getLogger(__name__)
SCHEMA = "dengue"


def dsn() -> str:
    e = os.environ.get
    return (
        f"host={e('POSTGRES_HOST', 'localhost')} port={e('POSTGRES_PORT', '5434')} dbname={e('POSTGRES_DB', 'dengue')} "
        f"user={e('POSTGRES_USER', 'dengue')} password={e('POSTGRES_PASSWORD', 'dengue')}"
    )


def ddl(t: Table, schema: str = SCHEMA) -> str:
    cols = [f'"{c.name}" {c.pg_type}{"" if c.nullable else " NOT NULL"}' for c in t.columns]
    pk = f", PRIMARY KEY ({', '.join(t.primary_key)})" if t.primary_key else ""
    return (
        f'DROP TABLE IF EXISTS {schema}."{t.name}" CASCADE; CREATE TABLE {schema}."{t.name}" ({", ".join(cols)}{pk});'
    )


def comments(t: Table, schema: str = SCHEMA) -> list[tuple[str, tuple]]:
    out = [(f'COMMENT ON TABLE {schema}."{t.name}" IS %s', (f"{t.description} Fuente: {t.source}",))]
    for c in t.columns:
        out.append(
            (
                f'COMMENT ON COLUMN {schema}."{t.name}"."{c.name}" IS %s',
                (f"{c.description} [{c.unit}] — origen: {c.origin}".replace(" []", ""),),
            )
        )
    return out


def load_table(conn, t: Table, source: Path, batch_rows: int = 200_000, schema: str = SCHEMA) -> int:
    """Carga un Parquet (o carpeta de Parquet) con COPY en lotes; la geometría va como WKB → PostGIS."""
    from psycopg import sql as psql

    with conn.cursor() as cur:
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        cur.execute(ddl(t, schema))
        for q, args in comments(t, schema):
            # COMMENT ON no admite parámetros del servidor ($1): el texto va como literal escapado por psycopg.
            cur.execute(psql.SQL(q.replace("%s", "{}")).format(*(psql.Literal(a) for a in args)))
    con = duckdb.connect()
    con.execute("INSTALL spatial; LOAD spatial;") if any(c.dtype == "GEOMETRY" for c in t.columns) else None
    src = str(source).replace("\\", "/")
    rel = f"read_parquet('{src}{'/**/*.parquet' if source.is_dir() else ''}', hive_partitioning=false, union_by_name=true)"
    sel = []
    for c in t.columns:
        if c.dtype == "GEOMETRY":
            sel.append(f'\'SRID=4326;\' || ST_AsText(ST_GeomFromWKB("{c.name}")) AS "{c.name}"')
        else:
            sel.append(f'"{c.name}"')
    total = con.execute(f"SELECT count(*) FROM {rel}").fetchall()[0][0]
    n = 0
    cols = ", ".join(f'"{c.name}"' for c in t.columns)
    while n < total:
        chunk = con.execute(f"SELECT {', '.join(sel)} FROM {rel} LIMIT {batch_rows} OFFSET {n}").df()
        buf = io.StringIO()
        chunk.to_csv(buf, index=False, header=False, na_rep="\\N")
        buf.seek(0)
        with (
            conn.cursor() as cur,
            cur.copy(f"COPY {schema}.\"{t.name}\" ({cols}) FROM STDIN WITH (FORMAT csv, NULL '\\N')") as cp,
        ):
            cp.write(buf.read())
        n += len(chunk)
    conn.commit()
    log.info("%s: %d filas", t.name, n)
    return n


def load_dictionary(conn, tables: dict[str, Table], schema: str = SCHEMA) -> None:
    with conn.cursor() as cur:
        cur.execute(
            f"DROP TABLE IF EXISTS {schema}._diccionario; CREATE TABLE {schema}._diccionario "
            "(tabla text, columna text, tipo text, unidad text, descripcion text, origen text, reglas text)"
        )
        for t in tables.values():
            for c in t.columns:
                cur.execute(
                    f"INSERT INTO {schema}._diccionario VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (t.name, c.name, c.pg_type, c.unit, c.description, c.origin, c.rule()),
                )
    conn.commit()


def parquet_rows(path: Path) -> int:
    files = [path] if path.is_file() else sorted(path.rglob("*.parquet"))
    return sum(pq.ParquetFile(f).metadata.num_rows for f in files)
