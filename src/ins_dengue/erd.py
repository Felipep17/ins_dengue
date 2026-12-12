"""Diagramas entidad-relación generados desde los contratos (Graphviz ``dot``).

    uv run ins-dengue erd  → docs/figuras/modelo_relacional.{svg,png} (data storage)
                             docs/figuras/modelo_abt.{svg,png}        (modelo final con el ABT)

No hay FK físicas: cada fuente vive en su tabla. Las relaciones son las llaves compartidas:
``cod_mpio`` (municipio), ``epi_year``+``epi_week`` (semana MMWR) y ``lon``+``lat`` (píxel nativo).
"""

from __future__ import annotations

import html
import shutil
import subprocess
from pathlib import Path

from ins_dengue.schema import Table

LEVEL_STYLE = {
    "caso": ("Caso (microdato SIVIGILA)", "#fdecea", "#c0392b"),
    "municipal": ("Municipal — llave cod_mpio", "#eaf2fb", "#2e6da4"),
    "nacional": ("Tiempo / nacional — llave epi_year + epi_week", "#eef7ee", "#3c8d40"),
    "raster": ("Ráster nativo — llave lon + lat", "#fff4e5", "#c77700"),
}
MAX_COLS = 14
FK = {"cod_mpio", "cod_mpio_residencia", "cod_mpio_ocurrencia", "epi_year", "epi_week"}


def _node(t: Table) -> str:
    _, fill, edge = LEVEL_STYLE[t.level]
    rows = [
        f'<tr><td colspan="3" bgcolor="{edge}" align="left"><font color="white"><b>{html.escape(t.name)}</b></font></td></tr>',
        f'<tr><td colspan="3" align="left"><font point-size="8" color="#555555"><i>{html.escape(t.grain)}</i></font></td></tr>',
    ]
    cols = list(t.columns)
    keys = [c for c in cols if c.name in t.primary_key or c.name in FK]
    shown = keys + [c for c in cols if c not in keys][: max(0, MAX_COLS - len(keys))]
    for c in shown:
        tag = "PK" if c.name in t.primary_key else ("FK" if c.name in FK else "")
        name = f"<b>{html.escape(c.name)}</b>" if tag == "PK" else html.escape(c.name)
        badge = f'<font point-size="8" color="{edge}"><b>{tag}</b></font>' if tag else " "
        rows.append(
            f'<tr><td align="left" port="{c.name}">{badge}</td><td align="left"><font point-size="9">{name}</font></td>'
            f'<td align="left"><font point-size="8" color="#666666">{html.escape(c.pg_type.lower())}</font></td></tr>'
        )
    if len(cols) > len(shown):
        rows.append(
            f'<tr><td colspan="3" align="left"><font point-size="8" color="#666666">… +{len(cols) - len(shown)} '
            "columnas (ver diccionario)</font></td></tr>"
        )
    return (
        f'"{t.name}" [label=<<table border="1" cellborder="0" cellspacing="0" cellpadding="3" bgcolor="{fill}" '
        f'color="{edge}">{"".join(rows)}</table>>];'
    )


def to_dot(tables: dict[str, Table]) -> str:
    rel = 'color="#555555" arrowhead=crow arrowtail=tee dir=both'
    der = 'color="#999999" style=dashed arrowhead=vee fontsize=8 fontcolor="#777777"'
    e = []
    for n, t in tables.items():
        if n != "municipios" and "cod_mpio" in t.names:
            e.append(f'"municipios":cod_mpio -> "{n}":cod_mpio [{rel}];')
        if {"epi_year", "epi_week"} <= set(t.names) and n not in {"calendario_epi", "casos_dengue"}:
            e.append(f'"calendario_epi":epi_year -> "{n}":epi_year [{rel}];')
        if n.startswith("clima_") and n.endswith(("_semanal", "_cruce_municipio")):
            src = n.split("_")[1]
            e.append(f'"clima_{src}_pixeles":lon -> "{n}":lon [{rel}];')
    if "casos_dengue" in tables:
        e += [
            f'"municipios":cod_mpio -> "casos_dengue":cod_mpio_residencia [{rel}];',
            f'"calendario_epi":epi_year -> "casos_dengue":epi_year [{rel} label="notificación" fontsize=8];',
            f'"casos_dengue" -> "casos_semanales" [{der} label="conteo"];',
        ]
    if "poblacion_municipal_anual" in tables:
        e.append(f'"poblacion_municipal_anual" -> "poblacion_municipal_semanal" [{der} label="interpolación"];')
    legend = "".join(
        f'<tr><td bgcolor="{f}" border="1" color="{b}" width="14"> </td><td align="left"><font point-size="9">'
        f"{html.escape(lab)}</font></td></tr>"
        for lab, f, b in LEVEL_STYLE.values()
    )
    return "\n".join(
        [
            "digraph modelo {",
            'graph [rankdir=LR, fontname="Helvetica", fontsize=12, nodesep=0.3, ranksep=1.0, labelloc=t, '
            'label=<<b>Data storage de dengue — modelo relacional</b><br/><font point-size="9">Generado desde '
            "src/ins_dengue/schema.py · línea continua: llave compartida (1 a muchos) · punteada: derivación</font>>];",
            'node [shape=plaintext, fontname="Helvetica"]; edge [fontname="Helvetica"];',
            *[_node(t) for t in tables.values()],
            f'"leyenda" [label=<<table border="0" cellspacing="2"><tr><td colspan="2" align="left"><b>Leyenda</b></td></tr>{legend}</table>>];',
            *e,
            "}",
        ]
    )


def _render(dot_text: str, out_dir: Path, stem: str, dpi: int = 170) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    dot_file = out_dir / f"{stem}.dot"
    dot_file.write_text(dot_text, encoding="utf-8")
    dot = shutil.which("dot")
    if dot is None:
        raise RuntimeError(
            f"Graphviz no está instalado (winget install graphviz / brew install graphviz); el .dot quedó en {dot_file}"
        )
    outs = []
    for fmt, extra in (("svg", []), ("png", [f"-Gdpi={dpi}"])):
        target = out_dir / f"{stem}.{fmt}"
        subprocess.run([dot, f"-T{fmt}", *extra, str(dot_file), "-o", str(target)], check=True)
        outs.append(target)
    return outs


def render(tables: dict[str, Table], out_dir: Path) -> list[Path]:
    return _render(to_dot(tables), out_dir, "modelo_relacional")


# ---------------------------------------------------------------------------- modelo final con el ABT
ABT_STYLE = ("#f3ecf9", "#7b3fa0")
SRC_STYLE = ("#f4f4f4", "#777777")
GROUP_LABEL = {
    "objetivo": "objetivos",
    "exposicion": "exposición",
    "clima": "clima municipal",
    "calidad": "banderas de imputación",
    "clima_derivada": "clima derivada (FE)",
    "clima_ventana": "clima ventanas (FE)",
    "clima_anomalia": "clima anomalías (FE)",
    "casos_historia": "historia de casos",
    "enso": "ENSO",
    "estacional": "estacionalidad",
    "espacial": "espacial",
    "estatica": "estáticas",
}


def _row(cells: str) -> str:
    return f"<tr>{cells}</tr>"


def _cell(text: str, size: int = 9, color: str = "#222222", bold: bool = False, span: int = 1) -> str:
    t = html.escape(text)
    t = f"<b>{t}</b>" if bold else t
    cs = f' colspan="{span}"' if span > 1 else ""
    return f'<td align="left"{cs}><font point-size="{size}" color="{color}">{t}</font></td>'


def _box(name: str, subtitle: str, rows: list[tuple[str, str, str]], style: tuple[str, str]) -> str:
    fill, edge = style
    body = [
        f'<tr><td colspan="3" bgcolor="{edge}" align="left"><font color="white"><b>{html.escape(name)}</b></font></td></tr>',
        _row(_cell(subtitle, 8, "#555555", span=3)),
    ]
    for tag, col, typ in rows:
        body.append(
            _row(
                _cell(tag or " ", 8, edge, bold=True)
                + _cell(col, 9, bold=tag == "PK")
                + _cell(typ or " ", 8, "#666666")
            )
        )
    return (
        f'"{name}" [label=<<table border="1" cellborder="0" cellspacing="0" cellpadding="3" '
        f'bgcolor="{fill}" color="{edge}">{"".join(body)}</table>>];'
    )


def abt_dot() -> str:
    """Modelo final: fuentes del data storage → abt_base → abt_h1..h4 (generado desde abt/features.py)."""
    from ins_dengue.abt.features import ORIGIN_LAGS, PREDICTORS, STATIC, TARGETS, F

    keys = [
        ("PK", "cod_mpio", "varchar(5)"),
        ("PK", "epi_year", "smallint"),
        ("PK", "epi_week", "smallint"),
        ("", "id_tiempo", "integer"),
        ("", "week_start", "date"),
        ("", "cod_dpto", "varchar(2)"),
    ]
    src = [
        ("municipios", "MGN 2024 · 1 fila por municipio", [("PK", "cod_mpio", ""), ("", "geometry", "multipolygon")]),
        ("calendario_epi", "semana MMWR", [("PK", "epi_year, epi_week", ""), ("", "week_index", "")]),
        (
            "casos_semanales",
            "SIVIGILA 210+220+580, rejilla completa (0 = sin casos)",
            [("PK", "cod_mpio, epi_year, epi_week", ""), ("", "casos_total ...", "")],
        ),
        (
            "poblacion_municipal_semanal",
            "DANE, interpolada a la semana",
            [("PK", "cod_mpio, epi_year, epi_week", ""), ("", "pob_total, existe", "")],
        ),
        (
            "enso_semanal",
            "NOAA, alineado por publicación",
            [("PK", "epi_year, epi_week", ""), ("", "nino34_ssta ...", "")],
        ),
        ("nbi_municipal", "CNPV 2018", [("PK", "cod_mpio", ""), ("", "nbi_total ...", "")]),
        (
            "clima_imerg_cruce_municipio",
            "fracción de área municipio x píxel",
            [("PK", "cod_mpio, lon, lat", ""), ("", "peso", "")],
        ),
        (
            "clima_imerg_semanal",
            "IMERG V07 0.1°",
            [("PK", "lon, lat, epi_year, epi_week", ""), ("", "precip_mm (suma)", "")],
        ),
        (
            "clima_agera5_cruce_municipio",
            "fracción de área municipio x píxel",
            [("PK", "cod_mpio, lon, lat", ""), ("", "peso", "")],
        ),
        (
            "clima_agera5_semanal",
            "AgERA5 v2 0.1°",
            [("PK", "lon, lat, epi_year, epi_week", ""), ("", "8 variables", "")],
        ),
    ]
    lines = [
        "digraph abt {",
        'graph [rankdir=LR, fontname="Helvetica", fontsize=12, nodesep=0.25, ranksep=1.1, labelloc=t, '
        'label=<<b>Modelo final: data storage -&gt; ABT (base + 4 horizontes)</b><br/><font point-size="9">'
        "Generado desde src/ins_dengue/abt/features.py · llave de todas las tablas ABT: cod_mpio + epi_year + epi_week "
        "(= cod_mpio + id_tiempo)</font>>];",
        'node [shape=plaintext, fontname="Helvetica"]; edge [fontname="Helvetica", fontsize=8];',
    ]
    for name, sub, rows in src:
        lines.append(_box(name, sub, [(t, c, ty) for t, c, ty in rows], SRC_STYLE))

    # abt_base: llaves + conteo por grupo
    groups: dict[str, list[str]] = {}
    for f in F:
        if f.group != "llave":
            groups.setdefault(f.group, []).append(f.name)
    base_rows = list(keys)
    for g, names in groups.items():
        ex = ", ".join(names[:3]) + (" ..." if len(names) > 3 else "")
        base_rows.append(("", f"{GROUP_LABEL.get(g, g)} ({len(names)})", ex))
    lines.append(
        _box("abt_base", f"municipio x semana t · {len(F)} columnas · todo alineado a t", base_rows, ABT_STYLE)
    )

    n_cols = 6 + 2 + len(TARGETS) + len(STATIC) + len(ORIGIN_LAGS) * len(PREDICTORS)
    for h in (1, 2, 3, 4):
        rows = (
            list(keys)
            + [
                ("", "horizonte", f"= {h}"),
                ("FK", "id_tiempo_origen", f"= id_tiempo - {h}"),
                ("", f"objetivos en T ({len(TARGETS)})", "casos_total, tasa_eb_global_100k ..."),
                ("", f"estáticas ({len(STATIC)})", "lon, lat, area_km2, nbi ..."),
            ]
            + [("", f"predictores _o{lag} ({len(PREDICTORS)})", f"valor en T - {h + lag}") for lag in ORIGIN_LAGS]
        )
        lines.append(_box(f"abt_h{h}", f"semana objetivo T, pronóstico a {h} sem · {n_cols} columnas", rows, ABT_STYLE))

    der = 'color="#999999" style=dashed arrowhead=vee fontcolor="#666666"'
    rel = 'color="#7b3fa0" arrowhead=vee fontcolor="#7b3fa0"'
    for name, lab in (
        ("casos_semanales", "casos (0 si falta)"),
        ("poblacion_municipal_semanal", "pob + filtro existe"),
        ("enso_semanal", "por semana"),
        ("nbi_municipal", "por municipio"),
        ("municipios", "lon, lat, área"),
        ("calendario_epi", "rejilla municipio x semana"),
    ):
        lines.append(f'"{name}" -> "abt_base" [{der} label="{lab}"];')
    for s in ("imerg", "agera5"):
        lines.append(f'"clima_{s}_semanal" -> "clima_{s}_cruce_municipio" [{der} label="lon, lat"];')
        lines.append(f'"clima_{s}_cruce_municipio" -> "abt_base" [{der} label="media ponderada por área + PCHIP"];')
    lines.append('"municipios" -> "clima_imerg_cruce_municipio" [color="#bbbbbb" style=dotted arrowhead=none];')
    lines.append('"municipios" -> "clima_agera5_cruce_municipio" [color="#bbbbbb" style=dotted arrowhead=none];')
    for h in (1, 2, 3, 4):
        lines.append(f'"abt_base" -> "abt_h{h}" [{rel} label="T: objetivos · T-{h}..T-{h + 3}: predictores"];')
    lines.append(
        '"leyenda" [label=<<table border="0" cellspacing="2">'
        '<tr><td align="left"><b>Leyenda</b></td></tr>'
        '<tr><td align="left"><font point-size="9" color="#777777">gris: tablas del data storage (silver)</font></td></tr>'
        '<tr><td align="left"><font point-size="9" color="#7b3fa0">morado: ABT (gold), Parquet por año</font></td></tr>'
        '<tr><td align="left"><font point-size="9">PK llave · FK id_tiempo_origen une con abt_base en O</font></td></tr>'
        '<tr><td align="left"><font point-size="9">abt_h unidas a abt_base 1:1 por cod_mpio + id_tiempo</font></td></tr>'
        "</table>>];"
    )
    lines.append('{ rank=same; "abt_h1"; "abt_h2"; "abt_h3"; "abt_h4"; "leyenda"; }')
    lines.append("}")
    return "\n".join(lines)


def render_abt(out_dir: Path) -> list[Path]:
    return _render(abt_dot(), out_dir, "modelo_abt")
