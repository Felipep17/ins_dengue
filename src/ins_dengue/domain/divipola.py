"""Códigos DIVIPOLA: departamento (2 dígitos) + municipio (3) = cod_mpio de 5 dígitos, como texto."""

from __future__ import annotations

import re

import pandas as pd

#: Los 33 departamentos (incluye Bogotá D.C. = 11 y San Andrés = 88).
DEPARTAMENTOS = {
    "05",
    "08",
    "11",
    "13",
    "15",
    "17",
    "18",
    "19",
    "20",
    "23",
    "25",
    "27",
    "41",
    "44",
    "47",
    "50",
    "52",
    "54",
    "63",
    "66",
    "68",
    "70",
    "73",
    "76",
    "81",
    "85",
    "86",
    "88",
    "91",
    "94",
    "95",
    "97",
    "99",
}
_DIGITS = re.compile(r"\D")


def _clean(x: object, width: int) -> str | None:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return None
    s = str(x).strip()
    if s.endswith(".0"):
        s = s[:-2]
    s = _DIGITS.sub("", s)
    if not s:
        return None
    return s.zfill(width)[-width:]


def normalize_dpto(x: object) -> str | None:
    d = _clean(x, 2)
    return d if d in DEPARTAMENTOS else None


def normalize_mpio(dpto: object, mpio: object) -> str | None:
    """cod_mpio de 5 dígitos a partir de departamento y municipio (este puede venir con 3 o 5 dígitos).

    Devuelve None si el departamento no es colombiano (SIVIGILA codifica la residencia en el
    exterior como departamento ``01`` + código de país) o si el municipio no tiene 3 dígitos útiles.
    """
    d = normalize_dpto(dpto)
    if d is None:
        return None
    m = _clean(mpio, 5)
    if m is None:
        return None
    if m[:2] == d and m[2:] != "000":
        return m
    m3 = m[-3:]
    if m3 == "000":
        return None
    return d + m3


def normalize_cod_mpio(x: object) -> str | None:
    s = _clean(x, 5)
    if s is None or s[:2] not in DEPARTAMENTOS or s[2:] == "000":
        return None
    return s


def is_valid(cod: str | None) -> bool:
    return cod is not None and bool(re.fullmatch(r"\d{5}", cod)) and cod[:2] in DEPARTAMENTOS
