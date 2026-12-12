"""Configuración: ``config/pipeline.yaml`` + variables de entorno (``.env``, nunca versionado)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "pipeline.yaml"


def _load_dotenv(path: Path) -> None:
    """Lector mínimo de .env (KEY=VALUE); no pisa variables ya definidas en el entorno."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:  # una variable vacía no debe tapar otras fuentes (p. ej. ~/.cdsapirc para AgERA5)
            os.environ.setdefault(key.strip(), value)


@dataclass(frozen=True)
class Paths:
    data_root: Path

    @property
    def raw(self) -> Path:  # Bronze: archivos originales tal como los publica la fuente
        return self.data_root / "raw"

    @property
    def silver(self) -> Path:  # tablas limpias y validadas (Parquet)
        return self.data_root / "silver"

    @property
    def gold(self) -> Path:  # ABT y tablas para modelar
        return self.data_root / "gold"

    @property
    def reports(self) -> Path:  # reportes de calidad, tiempos, corrida
        return self.data_root / "reports"

    @property
    def manifest(self) -> Path:  # procedencia de cada descarga (url, bytes, sha256, fecha)
        return self.raw / "_manifest.json"

    def ensure(self) -> None:
        for p in (self.raw, self.silver, self.gold, self.reports):
            p.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class Settings:
    paths: Paths
    raw_config: dict[str, Any]
    climate_sources: dict[str, dict] = field(default_factory=dict)

    def section(self, name: str) -> dict[str, Any]:
        return self.raw_config.get(name, {})


class ConfigError(ValueError):
    pass


def validate_config(cfg: dict[str, Any]) -> None:
    for key in ("sivigila", "dane_population", "mgn", "enso", "climate"):
        if key not in cfg:
            raise ConfigError(f"falta la sección '{key}' en pipeline.yaml")
    y0, y1 = cfg["sivigila"].get("years", [None, None])
    if not (isinstance(y0, int) and isinstance(y1, int) and 2007 <= y0 <= y1):
        raise ConfigError("sivigila.years debe ser [inicio, fin] con inicio ≥ 2007")
    if "{year}" not in cfg["sivigila"].get("url_template", "") or "{event}" not in cfg["sivigila"]["url_template"]:
        raise ConfigError("sivigila.url_template debe contener {year} y {event}")
    if cfg["sivigila"].get("geography", "residencia") not in {"residencia", "ocurrencia"}:
        raise ConfigError("sivigila.geography debe ser residencia u ocurrencia")
    for src, scfg in cfg["climate"].get("sources", {}).items():
        for var, rule in scfg.get("variables", {}).items():
            if rule.get("agg") not in {"sum", "mean"}:
                raise ConfigError(f"climate.sources.{src}.{var}.agg debe ser sum o mean")
            if "column" not in rule:
                raise ConfigError(f"climate.sources.{src}.{var} necesita 'column'")
    bbox = cfg["climate"].get("bbox")
    if not (isinstance(bbox, list) and len(bbox) == 4 and bbox[0] < bbox[2] and bbox[1] < bbox[3]):
        raise ConfigError("climate.bbox debe ser [lon_min, lat_min, lon_max, lat_max]")


def load_settings(config_path: str | Path | None = None) -> Settings:
    _load_dotenv(PROJECT_ROOT / ".env")
    path = Path(config_path) if config_path else DEFAULT_CONFIG
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    validate_config(cfg)
    root = Path(os.environ.get("DATA_ROOT", cfg.get("data_root", "data")))
    if not root.is_absolute():
        root = PROJECT_ROOT / root
    return Settings(paths=Paths(root), raw_config=cfg, climate_sources=cfg["climate"].get("sources", {}))


def setup_logging(level: str | None = None) -> None:
    logging.basicConfig(
        level=(level or os.environ.get("LOG_LEVEL", "INFO")).upper(),
        format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
