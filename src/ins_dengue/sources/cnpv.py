"""DANE — CNPV 2018: Necesidades Básicas Insatisfechas por municipio (hoja ``Municipios`` de CNPV-2018-NBI.xlsx).

Estructura del archivo: una fila de bloques (Total / Cabeceras / Centros Poblados y Rural Disperso), una fila de
encabezados (Código Departamento, Código Municipio, ...) y una de indicadores (Prop de Personas en NBI (%), miseria,
componentes). Se ubican por texto, no por posición.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pandas as pd

from ins_dengue.domain.divipola import normalize_mpio


def _n(s: object) -> str:
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return ""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]+", " ", s).strip()


def read_nbi(path: Path) -> pd.DataFrame:
    sheets = pd.read_excel(path, sheet_name=None, header=None, dtype=object, engine="calamine")
    for name, raw in sheets.items():
        if "MUNICIPIO" not in _n(name):
            continue
        for h in range(min(30, len(raw))):
            row = [_n(v) for v in raw.iloc[h].tolist()]
            if "CODIGO DEPARTAMENTO" in row and "CODIGO MUNICIPIO" in row:
                break
        else:
            continue
        block = pd.Series([_n(v) for v in raw.iloc[h - 1].tolist()]).replace("", pd.NA).ffill().fillna("")
        ind = [_n(v) for v in raw.iloc[h + 1].tolist()]

        def col(indicator: str, blk: str) -> int:
            for j, (b, i) in enumerate(zip(block, ind, strict=True)):
                if b.startswith(blk) and i.startswith(indicator):
                    return j
            raise KeyError(f"{path.name}: no encontré {indicator} / {blk}")

        body = raw.iloc[h + 2 :]
        num = lambda j: pd.to_numeric(body.iloc[:, j], errors="coerce").to_numpy()
        out = pd.DataFrame(
            {
                "cod_mpio": [
                    normalize_mpio(d, m)
                    for d, m in zip(
                        body.iloc[:, row.index("CODIGO DEPARTAMENTO")],
                        body.iloc[:, row.index("CODIGO MUNICIPIO")],
                        strict=True,
                    )
                ],
                "nbi_total": num(col("PROP DE PERSONAS EN NBI", "TOTAL")),
                "nbi_cabecera": num(col("PROP DE PERSONAS EN NBI", "CABECERA")),
                "nbi_rural": num(col("PROP DE PERSONAS EN NBI", "CENTROS")),
                "nbi_miseria": num(col("PROP DE PERSONAS EN MISERIA", "TOTAL")),
                "nbi_total_servicios": num(col("COMPONENTE SERVICIOS", "TOTAL")),
            }
        )
        return out.dropna(subset=["cod_mpio", "nbi_total"]).drop_duplicates("cod_mpio").reset_index(drop=True)
    raise ValueError(f"{path.name}: no encontré la hoja municipal de NBI")
