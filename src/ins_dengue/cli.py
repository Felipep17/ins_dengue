"""Línea de comandos: ``uv run ins-dengue --help``."""

from __future__ import annotations

from typing import Annotated

import typer

from ins_dengue import pipeline
from ins_dengue.config import PROJECT_ROOT, load_settings, setup_logging

app = typer.Typer(
    add_completion=False, no_args_is_help=True, help="Data storage y ABT de dengue (INS EpiModelling Hub)"
)
Config = Annotated[str | None, typer.Option("--config", help="Ruta a pipeline.yaml")]


@app.callback()
def _main(verbose: bool = typer.Option(False, "-v", help="Log en DEBUG")) -> None:
    setup_logging("DEBUG" if verbose else None)


@app.command()
def download(
    config: Config = None,
    only: Annotated[list[str] | None, typer.Option("--solo", help="enso, mgn, dane, cnpv, sivigila")] = None,
    force: bool = typer.Option(False, help="Volver a bajar aunque exista"),
) -> None:
    """Descarga SIVIGILA, DANE (población, MGN, NBI) y ENSO a data/raw, con manifiesto (sha256)."""
    s = load_settings(config)
    pipeline.download_all(s, only, force)
    pipeline.save_timings(s)


@app.command("download-climate")
def download_climate(
    config: Config = None, only: Annotated[list[str] | None, typer.Option("--solo", help="imerg, agera5")] = None
) -> None:
    """Descarga IMERG y AgERA5 diarios (2007 → hoy) recortados a Colombia. Requiere credenciales en .env."""
    s = load_settings(config)
    pipeline.download_climate(s, only)
    pipeline.save_timings(s)


@app.command()
def build(config: Config = None) -> None:
    """Construye y valida las tablas silver (casos, población, MGN, NBI, ENSO)."""
    s = load_settings(config)
    pipeline.build(s)
    pipeline.save_timings(s)


@app.command()
def climate(config: Config = None) -> None:
    """Clima nativo por fuente: píxeles, semanal (por año) y cruce municipio↔píxel."""
    s = load_settings(config)
    typer.echo(pipeline.climate(s))
    pipeline.save_timings(s)


@app.command()
def validate(config: Config = None) -> None:
    """Valida todo el lago contra los contratos."""
    errs = pipeline.validate(load_settings(config))
    if errs:
        typer.secho("✖ " + "\n✖ ".join(errs), fg="red")
        raise typer.Exit(1)
    typer.secho("✔ todas las tablas cumplen su contrato", fg="green")


@app.command()
def abt(
    config: Config = None,
    horizons: Annotated[list[int] | None, typer.Option("--horizonte", help="1..4 (por defecto todos)")] = None,
) -> None:
    """Construye el ABT: base alineada + una tabla por horizonte (data/gold/abt/), validadas."""
    s = load_settings(config)
    pipeline.build_abt(s, tuple(horizons) if horizons else (1, 2, 3, 4))
    pipeline.save_timings(s)


@app.command("load-db")
def load_db(
    config: Config = None, abt_too: bool = typer.Option(False, "--con-abt", help="También el ABT (esquema abt)")
) -> None:
    """Carga el lago a PostgreSQL/PostGIS (esquema dengue) con comentarios y diccionario."""
    s = load_settings(config)
    typer.echo(pipeline.load_db(s, abt_too))
    pipeline.save_timings(s)


@app.command()
def run(
    config: Config = None, with_climate: bool = typer.Option(False, "--con-clima", help="Incluye descargar clima")
) -> None:
    """Todo: descargar → build → (clima) → validar → ABT."""
    s = load_settings(config)
    pipeline.download_all(s)
    pipeline.build(s)
    if with_climate:
        pipeline.download_climate(s)
    pipeline.climate(s)
    errs = pipeline.validate(s)
    if errs:
        typer.secho("✖ " + "\n✖ ".join(errs), fg="red")
        raise typer.Exit(1)
    pipeline.build_abt(s)
    pipeline.save_timings(s)


@app.command()
def docs(
    config: Config = None, check: bool = typer.Option(False, help="Falla si un diccionario está desactualizado")
) -> None:
    """Genera docs/DICCIONARIO_DATOS.md (data storage) y docs/DICCIONARIO_ABT.md (ABT) desde los contratos."""
    from ins_dengue.abt.docs import render as render_abt
    from ins_dengue.docs_gen import render
    from ins_dengue.schema import all_tables

    s = load_settings(config)
    targets = {
        PROJECT_ROOT / "docs" / "DICCIONARIO_DATOS.md": render(all_tables(s.climate_sources)),
        PROJECT_ROOT / "docs" / "DICCIONARIO_ABT.md": render_abt(),
    }
    if check:
        stale = [p.name for p, text in targets.items() if not p.is_file() or p.read_text(encoding="utf-8") != text]
        if stale:
            typer.secho(f"✗ desactualizado: {', '.join(stale)} — corre `ins-dengue docs`", fg="red")
            raise typer.Exit(1)
        typer.echo("✔ diccionarios al día")
        return
    for target, text in targets.items():
        target.write_text(text, encoding="utf-8", newline="\n")
        typer.echo(f"escrito {target}")


@app.command()
def erd(config: Config = None) -> None:
    """Dibuja el modelo relacional del data storage y el modelo final con el ABT (docs/figuras/)."""
    from ins_dengue.erd import render, render_abt
    from ins_dengue.schema import all_tables

    figs = PROJECT_ROOT / "docs" / "figuras"
    for p in [*render(all_tables(load_settings(config).climate_sources), figs), *render_abt(figs)]:
        typer.echo(f"escrito {p}")


@app.command()
def status(config: Config = None) -> None:
    """Qué tablas hay en el lago y cuántas filas tienen."""
    typer.echo(pipeline.status(load_settings(config)).to_string(index=False))


if __name__ == "__main__":
    app()
