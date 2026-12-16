"""Ślady instytucji: kalendarz dni przepływów."""
import pandas as pd

from bot import flows as F


def test_third_friday_and_flags():
    assert F.third_friday(2026, 12) == pd.Timestamp("2026-12-18")
    idx = pd.bdate_range("2026-11-23", "2027-01-08")
    f = F.flags(idx)
    assert f.loc["2026-12-18", "triple"] and f.loc["2026-12-18", "opex_day"]
    assert f.loc["2026-12-14":"2026-12-18", "opex_week"].all() and not f.loc["2026-12-21", "opex_week"]
    assert f.loc["2026-11-30", "tom"] and f.loc["2026-12-03", "tom"] and not f.loc["2026-12-04", "tom"]


def test_calendar_upcoming():
    c = F.calendar(pd.Timestamp("2026-12-16"))
    assert c["today"]["opex_week"] and not c["today"]["tom"]
    assert c["upcoming"][0] == {"date": "2026-12-18", "kind": "triple"}
