import numpy as np
import pandas as pd

from ins_dengue.domain.epiweek import calendar
from ins_dengue.sources import dane_population as dp


def _long_xlsx(path):
    title = [["Proyecciones de población municipal por área", None, None, None, None], [None] * 5]
    header = [["DP", "DPMP", "AÑO", "ÁREA GEOGRÁFICA", "Total"]]
    rows = []
    for y, base in ((2018, 1000), (2019, 1100), (2020, 1200)):
        rows += [
            ["05", "05001", y, "Total", base],
            ["05", "05001", y, "Cabecera Municipal", base * 0.8],
            ["05", "05001", y, "Centros Poblados y Rural Disperso", base * 0.2],
        ]
        rows += [
            ["27", "27493", y, "Total", 0 if y < 2020 else 500],
            ["27", "27493", y, "Cabecera Municipal", 0],
            ["27", "27493", y, "Centros Poblados y Rural Disperso", 0 if y < 2020 else 500],
        ]
    pd.DataFrame(title + header + rows).to_excel(path, index=False, header=False)


def test_read_annual_weekly(tmp_path):
    p = tmp_path / "proy.xlsx"
    _long_xlsx(p)
    a = dp.annual([dp.read_projection(p)])
    m = a[a.cod_mpio == "05001"].set_index("anio")
    assert m.loc[2019, "pob_total"] == 1100 and abs(m.loc[2019, "prop_urbana"] - 0.8) < 1e-9
    n = a[a.cod_mpio == "27493"].set_index("anio")
    assert not n.loc[2018, "existe"] and np.isnan(n.loc[2018, "pob_total"]) and n.loc[2020, "existe"]
    w = dp.weekly(a, calendar(2019, 2019))
    m = w[w.cod_mpio == "05001"]
    assert m["pob_total"].is_monotonic_increasing and 1000 < m["pob_total"].iloc[0] < 1100 < m["pob_total"].iloc[-1]
    assert not w[w.cod_mpio == "27493"]["existe"].any()
