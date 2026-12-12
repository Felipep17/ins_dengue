from ins_dengue.abt.docs import render as render_abt
from ins_dengue.config import load_settings
from ins_dengue.docs_gen import render
from ins_dengue.erd import abt_dot, to_dot
from ins_dengue.schema import all_tables


def test_diccionario_al_dia(project_root):
    text = render(all_tables(load_settings().climate_sources))
    assert (project_root / "docs" / "DICCIONARIO_DATOS.md").read_text(encoding="utf-8") == text, (
        "corre `ins-dengue docs`"
    )


def test_dot_generation():
    assert to_dot(all_tables(load_settings().climate_sources)).startswith("digraph")
    assert "abt_h4" in abt_dot()
    assert "abt_h1" in render_abt()
