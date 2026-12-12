"""Manifiesto de corrida: qué entradas (sha256) produjeron qué tablas, con qué versión del código."""

from __future__ import annotations

import datetime as dt
import json
import platform
import subprocess
from pathlib import Path

from ins_dengue import __version__
from ins_dengue.config import PROJECT_ROOT


def git_commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def write_run(reports: Path, manifest: Path, tables: dict[str, int], timings: dict[str, float]) -> Path:
    reports.mkdir(parents=True, exist_ok=True)
    out = reports / "corrida.json"
    data = {
        "fecha": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "version": __version__,
        "commit": git_commit(),
        "python": platform.python_version(),
        "plataforma": platform.platform(),
        "entradas": json.loads(manifest.read_text("utf-8")) if manifest.is_file() else {},
        "tablas_filas": tables,
        "tiempos_s": timings,
    }
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
    return out
