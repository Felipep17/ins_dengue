import numpy as np
import pandas as pd

from ins_dengue.domain.epiweek import calendar
from ins_dengue.sources import enso

SST = """ Weekly SST data starts week centered on 3Jan1990
                Nino1+2      Nino3        Nino34        Nino4
 Week          SST SSTA     SST SSTA     SST SSTA     SST SSTA
 03JAN2018     22.9-0.6     24.5-0.9     25.6-1.0     27.9-0.6
 10JAN2018     23.1-0.8     24.7-0.8     25.7-0.9     28.0-0.5
 17JAN2018     23.5-0.4     25.0-0.6     25.8-0.8     28.0-0.5
"""
ONI = """SEAS  YR   TOTAL   ANOM
 OND 2017   25.72  -0.97
 NDJ 2017   25.60  -1.03
 DJF 2018   25.75  -0.92
"""
MEI = """1979 2018
2017   -0.40   -0.50   -0.20    0.20    0.60    0.50    0.10   -0.30   -0.60   -0.80   -0.90   -0.95
2018   -0.70   -0.65 -999.00 -999.00 -999.00 -999.00 -999.00 -999.00 -999.00 -999.00 -999.00 -999.00
"""


def test_parsers():
    s = enso.parse_weekly_sst(SST)
    assert s["nino34_ssta"].tolist() == [-1.0, -0.9, -0.8] and s["nino12_ssta"].iloc[0] == -0.6
    o = enso.parse_oni(ONI)
    ndj = o[o["season"] == "NDJ"].iloc[0]
    assert (ndj["end_year"], ndj["end_month"]) == (2018, 1)
    assert str(ndj["disponible"].date()) == "2018-02-10"
    m = enso.parse_mei(MEI)
    assert len(m) == 14 and m["mei_v2"].iloc[-1] == -0.65


def test_no_leakage_alignment():
    cal = calendar(2018, 2018)
    w = enso.weekly(cal, enso.parse_weekly_sst(SST), enso.parse_oni(ONI), enso.parse_mei(MEI))
    w = w.merge(cal[["epi_year", "epi_week", "week_end"]], on=["epi_year", "epi_week"])
    # semana que termina el 6-ene-2018: el SST del 3-ene se publica el 8-ene → aún no visible
    assert np.isnan(w.loc[w["epi_week"] == 1, "nino34_ssta"]).all()
    assert w.loc[w["epi_week"] == 2, "nino34_ssta"].iloc[0] == -1.0
    # el ONI de NDJ (termina en enero) solo aparece desde el 10 de febrero
    feb = w[w["week_end"] >= pd.Timestamp("2018-02-10")].iloc[0]
    before = w[w["week_end"] < pd.Timestamp("2018-02-10")].iloc[-1]
    assert feb["oni"] == -1.03 and before["oni"] == -0.97
    assert set(w["enso_estado"]) <= {"nino", "nina", "neutral"}
    assert (w.loc[w["oni"] <= -0.5, "enso_estado"] == "nina").all()


def test_official_phase_needs_five_seasons():
    oni = np.array([0.6, 0.7, 0.8, 0.9, 0.6, 0.2, -0.6, -0.7, 0.0])
    ph = enso.official_phase(oni)
    assert list(ph[:5]) == ["nino"] * 5 and list(ph[6:8]) == ["neutral", "neutral"]
