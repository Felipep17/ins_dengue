"""Validación de una tabla contra su contrato en una sola pasada de DuckDB (sin cargarla en memoria)."""

from __future__ import annotations

import duckdb

from ins_dengue.schema import Table

NUMERIC = {"SMALLINT", "TINYINT", "INTEGER", "BIGINT", "FLOAT", "DOUBLE"}


class ContractError(ValueError):
    pass


def parquet(path) -> str:
    p = str(path).replace("\\", "/")
    if not p.endswith(".parquet"):
        p = p.rstrip("/") + "/**/*.parquet"
    return f"read_parquet('{p}', hive_partitioning=false, union_by_name=true)"


def violations(con: duckdb.DuckDBPyConnection, relation: str, table: Table) -> list[str]:
    cols = {r[0]: r[1] for r in con.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()}
    errs = [f"{table.name}: falta la columna {c}" for c in table.names if c not in cols]
    checks: list[tuple[str, str]] = []
    for c in table.columns:
        if c.name not in cols or c.dtype == "GEOMETRY":
            continue
        q = f'"{c.name}"'
        if not c.nullable:
            checks.append((f"{c.name}: nulos", f"count(*) FILTER (WHERE {q} IS NULL)"))
        if c.dtype in NUMERIC:
            if c.min is not None:
                checks.append((f"{c.name}: < {c.min:g}", f"count(*) FILTER (WHERE {q} < {c.min})"))
            if c.max is not None:
                checks.append((f"{c.name}: > {c.max:g}", f"count(*) FILTER (WHERE {q} > {c.max})"))
        if c.domain:
            vals = ", ".join(f"'{v}'" if isinstance(v, str) else str(v) for v in c.domain)
            checks.append(
                (f"{c.name}: fuera del dominio", f"count(*) FILTER (WHERE {q} IS NOT NULL AND {q} NOT IN ({vals}))")
            )
        if c.pattern and "VARCHAR" in cols[c.name].upper():
            checks.append(
                (
                    f"{c.name}: no cumple {c.pattern}",
                    f"count(*) FILTER (WHERE {q} IS NOT NULL AND NOT regexp_full_match({q}, '{c.pattern}'))",
                )
            )
    pk = [k for k in table.primary_key if k in cols]
    if pk and len(pk) == len(table.primary_key):
        key = ", ".join(f'"{k}"' for k in pk)
        checks.append(("llave primaria duplicada", f"count(*) - count(DISTINCT ({key}))"))
    if checks:
        res = con.execute("SELECT " + ", ".join(expr for _, expr in checks) + f" FROM {relation}").fetchall()[0]
        errs += [f"{table.name}.{label}: {n} filas" for (label, _), n in zip(checks, res, strict=True) if n]
    return errs


def validate(con: duckdb.DuckDBPyConnection, relation: str, table: Table) -> None:
    errs = violations(con, relation, table)
    if errs:
        raise ContractError("contrato incumplido:\n  " + "\n  ".join(errs))
