"""Descargas idempotentes y atómicas con manifiesto de procedencia (url, bytes, sha256, fecha)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import time
import zipfile
from pathlib import Path

import httpx

log = logging.getLogger(__name__)
UA = "ins-dengue/0.2 (+investigacion en salud publica; pipeline abierto)"


def sha256(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def is_valid_file(path: Path, suffix: str | None = None) -> bool:
    """Comprobación barata de que el archivo no es una página de error ni está truncado."""
    if not path.is_file() or path.stat().st_size == 0:
        return False
    suffix = (suffix or path.suffix).lower()
    head = path.read_bytes()[:512].lstrip().lower()
    if head.startswith((b"<!doctype html", b"<html")) and suffix not in {".html", ".htm"}:
        return False
    if suffix in {".xlsx", ".zip"}:
        return zipfile.is_zipfile(path)
    return True


class Manifest:
    def __init__(self, path: Path):
        self.path = path
        self.entries: dict[str, dict] = json.loads(path.read_text("utf-8")) if path.is_file() else {}

    def record(self, key: str, url: str, file: Path) -> None:
        self.entries[key] = {
            "url": url,
            "file": file.name,
            "bytes": file.stat().st_size,
            "sha256": sha256(file),
            "downloaded_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.entries, indent=2, ensure_ascii=False), "utf-8")
        os.replace(tmp, self.path)


def download(
    url: str, dest: Path, *, force: bool = False, retries: int | None = None, timeout: float | None = None
) -> Path:
    """Descarga ``url`` a ``dest`` de forma atómica (``.part`` → rename). No vuelve a bajar si ya es válido."""
    if dest.is_file() and not force and is_valid_file(dest):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    retries = retries if retries is not None else int(os.environ.get("HTTP_RETRIES", 4))
    timeout = timeout if timeout is not None else float(os.environ.get("HTTP_TIMEOUT", 120))
    part = dest.with_name(dest.name + ".part")
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            # identity: algunos servidores (NOAA) mandan gzip con content-length del comprimido
            headers = {"User-Agent": UA, "Accept-Encoding": "identity"}
            with httpx.stream("GET", url, headers=headers, timeout=timeout, follow_redirects=True) as r:
                r.raise_for_status()
                expected = r.headers.get("content-length")
                encoded = r.headers.get("content-encoding") not in (None, "identity")
                with part.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
            if expected and not encoded and part.stat().st_size != int(expected):
                raise OSError(f"descarga truncada: {part.stat().st_size} de {expected} bytes")
            if not is_valid_file(part, dest.suffix):
                raise OSError(f"{url} no devolvió un {dest.suffix} válido (¿página de error?)")
            os.replace(part, dest)
            log.info("descargado %s (%.1f MB)", dest.name, dest.stat().st_size / 1e6)
            return dest
        except (httpx.HTTPError, OSError) as e:
            last = e
            log.warning("intento %d/%d falló para %s: %s", attempt, retries, url, e)
            time.sleep(min(2**attempt, 30))
    part.unlink(missing_ok=True)
    raise RuntimeError(f"no se pudo descargar {url}: {last}")
