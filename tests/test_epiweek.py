import datetime as dt

import pandas as pd
import pytest

from ins_dengue.domain.epiweek import calendar, epiweek, epiweek_series, week_start, weeks_in_year


@pytest.mark.parametrize(
    ("d", "expected"),
    [
        (dt.date(2024, 1, 1), (2024, 1)),  # 2024-W01 empieza el domingo 31-dic-2023
        (dt.date(2023, 12, 31), (2024, 1)),
        (dt.date(2023, 12, 30), (2023, 52)),
        (dt.date(2021, 1, 2), (2020, 53)),  # 2020 tuvo 53 semanas
        (dt.date(2025, 12, 31), (2025, 53)),
        (dt.date(2026, 1, 4), (2026, 1)),
    ],
)
def test_epiweek(d, expected):
    assert epiweek(d) == expected


def test_years_with_53_weeks():
    assert weeks_in_year(2020) == 53 and weeks_in_year(2025) == 53 and weeks_in_year(2024) == 52


def test_week_start_is_sunday():
    for y in range(2007, 2027):
        assert week_start(y, 1).weekday() == 6


def test_vectorized_matches_scalar():
    days = pd.Series(pd.date_range("2006-12-20", "2026-01-10", freq="D"))
    v = epiweek_series(days)
    expected = [epiweek(d.date()) for d in days]
    assert list(zip(v["epi_year"], v["epi_week"], strict=True)) == expected


def test_calendar_contiguous():
    cal = calendar(2007, 2025)
    assert len(cal) == sum(weeks_in_year(y) for y in range(2007, 2026)) == 992
    assert (cal["week_start"].diff().dropna() == pd.Timedelta(days=7)).all()
    assert cal["week_index"].tolist() == list(range(len(cal)))
