import json
from datetime import date

import pytest

from bot import earnings as E

T = date(2026, 12, 23)


@pytest.fixture(autouse=True)
def plik(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "FILE", tmp_path / "earnings.json")


def test_upcoming():
    assert E.upcoming([date(2027, 1, 28)], T) == ["2027-01-28"]
    assert E.upcoming([date(2027, 2, 1), date(2027, 1, 28)], T) == ["2027-01-28", "2027-02-01"]   # przedział
    assert E.upcoming([T], T) == ["2026-12-23"]                                                    # dzisiaj też
    assert E.upcoming([date(2026, 10, 28)], T) == []                                               # stary raport
    assert E.upcoming([date(2026, 10, 28), date(2027, 1, 28)], T) == ["2027-01-28"]
    assert E.upcoming(None, T) == [] and E.upcoming([], T) == []


def test_due():
    assert E.due(None, T)
    assert not E.due({"dates": [], "checked": "2026-12-23"}, T)
    assert E.due({"dates": ["2026-12-30"], "checked": "2026-12-22"}, T)          # blisko: codziennie
    assert not E.due({"dates": ["2027-01-28"], "checked": "2026-12-22"}, T)
    assert E.due({"dates": ["2027-01-28"], "checked": "2026-12-20"}, T)


def test_update_keeps_old_date_on_error_and_export_filters():
    E.FILE.write_text(json.dumps({"symbols": {
        "ERR": {"dates": ["2026-12-29"], "checked": "2026-12-20"},
        "OLD": {"dates": ["2026-12-01"], "checked": "2026-12-23"},
        "DAWNO": {"dates": ["2027-01-10"], "checked": "2026-11-01"}}}))

    def fetch(s, today):
        if s == "ERR":
            raise RuntimeError
        return ["2027-01-28"] if s == "AAPL" else []

    r = E.update(["AAPL", "ERR", "BRK-B"], fetch, T)
    assert (r["ok"], r["failed"]) == (2, 1)
    assert E.export(T) == {"AAPL": ["2027-01-28"], "ERR": ["2026-12-29"]}


def test_update_stops_when_yahoo_refuses():
    asked = []

    def fetch(s, today):
        asked.append(s)
        raise RuntimeError

    r = E.update([f"S{i}" for i in range(200)], fetch, T)
    assert r["ok"] == 0 and len(asked) == E.BATCH and not E.FILE.exists()
