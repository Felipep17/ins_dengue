import pandas as pd

from ins_dengue.sources import sivigila


def _xlsx(path, rows):
    pd.DataFrame(rows).to_excel(path, index=False)


def test_clean_rules(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    _xlsx(
        raw / "Datos_2019_210.xlsx",
        [
            {
                "COD_EVE": 210,
                "FEC_NOT": "2019-01-08",
                "SEMANA": 2,
                "ANO": 2019,
                "EDAD": 30,
                "UNI_MED": 1,
                "SEXO": "F",
                "AREA": 1,
                "COD_DPTO_R": 76,
                "COD_MUN_R": 1,
                "COD_DPTO_O": 76,
                "COD_MUN_O": 1,
                "INI_SIN": "2019-01-05",
                "AJUSTE": 3,
            },
            {
                "COD_EVE": 210,
                "FEC_NOT": "2019-01-08",
                "SEMANA": 2,
                "ANO": 2019,
                "EDAD": 6,
                "UNI_MED": 2,
                "SEXO": "I",
                "AREA": 3,
                "COD_DPTO_R": 1,
                "COD_MUN_R": 862,
                "COD_DPTO_O": 76,
                "COD_MUN_O": 1,
                "INI_SIN": "",
                "AJUSTE": 0,
            },
            {
                "COD_EVE": 210,
                "FEC_NOT": "2019-01-08",
                "SEMANA": 2,
                "ANO": 2019,
                "EDAD": 150,
                "UNI_MED": 1,
                "SEXO": "M",
                "AREA": 2,
                "COD_DPTO_R": 5,
                "COD_MUN_R": 5001,
                "COD_DPTO_O": 5,
                "COD_MUN_O": 1,
                "INI_SIN": "2019-01-01",
                "AJUSTE": 6,
            },
            {
                "COD_EVE": 210,
                "FEC_NOT": "2019-01-09",
                "SEMANA": 2,
                "ANO": 2019,
                "EDAD": 200,
                "UNI_MED": 1,
                "SEXO": "M",
                "AREA": 2,
                "COD_DPTO_R": 5,
                "COD_MUN_R": 5001,
                "COD_DPTO_O": 5,
                "COD_MUN_O": 1,
                "INI_SIN": "2019-01-01",
                "AJUSTE": 3,
            },
        ],
    )
    out = sivigila.build_year(raw, tmp_path / "silver", 2019, {210: "dengue"})
    df = pd.read_parquet(out)
    assert len(df) == 3  # el ajuste 6 (descartado) sale
    assert [x if pd.notna(x) else None for x in df["cod_mpio_residencia"]] == [
        "76001",
        None,
        "05001",
    ]  # exterior → nulo
    assert [x if pd.notna(x) else None for x in df["sexo"]] == ["F", None, "M"]
    assert df["edad_anios"].iloc[1] == 0.5 and pd.isna(df["edad_anios"].iloc[2])  # 6 meses; > 110 → nulo
    assert df["epi_week_sintomas"].iloc[0] == 1 and pd.isna(df["epi_week_sintomas"].iloc[1])


def test_aliases_and_missing_columns(tmp_path):
    p = tmp_path / "Datos_2008_220.xlsx"
    _xlsx(
        p,
        [
            {
                "cod_eve": 220,
                "fec_not": 39500,
                "semana": 8,
                "año": 2008,
                "edad": 20,
                "uni_med": 1,
                "cod_dpto_r": "08",
                "cod_mun_r": "001",
            }
        ],
    )
    df = sivigila.clean(sivigila.read_file(p), 220, "dengue_grave", 2008)
    assert df["cod_mpio_residencia"].iloc[0] == "08001"
    assert str(df["fec_not"].iloc[0].date()) == "2008-02-22"  # serial de Excel
    assert pd.isna(df["area"].iloc[0])


def test_fechas_dia_mes_como_las_publica_sivigila():
    s = pd.Series(["29/06/2019 12:00:00 a. m.", "5/06/2019 12:00:00 a. m.", "2019-06-05", "43621", None])
    out = sivigila._date(s)
    assert [str(d.date()) if pd.notna(d) else None for d in out] == [
        "2019-06-29",
        "2019-06-05",
        "2019-06-05",
        "2019-06-05",
        None,
    ]
