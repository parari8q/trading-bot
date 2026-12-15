"""Dane z trwającej sesji: składanie dzisiejszej świecy, wstępne sygnały i eksport live (bez internetu)."""
import json

import numpy as np
import pandas as pd

from bot import export, live


def _intraday(day: str, tz: str, start: str, price: float, n: int = 30, drift: float = 0.002) -> pd.DataFrame:
    idx = pd.date_range(f"{day} {start}", periods=n, freq="5min", tz=tz).tz_convert("UTC")
    close = price * np.cumprod(1 + np.full(n, drift / n))
    return pd.DataFrame({"Open": close * 0.999, "High": close * 1.002, "Low": close * 0.998, "Close": close,
                         "Volume": np.full(n, 1000.0)}, index=idx)


def test_build_quote_uses_only_last_session():
    a = _intraday("2026-12-14", "Europe/Warsaw", "09:00", 100)
    b = _intraday("2026-12-15", "Europe/Warsaw", "09:00", 110, n=10)
    q = live.build_quote("X.WA", "GPW", pd.concat([a, b]))
    assert q.session_date == pd.Timestamp("2026-12-15")
    assert q.today["Open"] == b["Open"].iloc[0] and q.today["Close"] == b["Close"].iloc[-1]
    assert q.today["Volume"] == b["Volume"].sum()


def test_with_today_appends_only_new_session():
    daily = pd.DataFrame({"Open": [1.0], "High": [1.0], "Low": [1.0], "Close": [1.0], "Volume": [1.0]},
                         index=pd.DatetimeIndex(["2026-12-14"], name="Date"))
    q = live.build_quote("X.WA", "GPW", _intraday("2026-12-15", "Europe/Warsaw", "09:00", 2))
    assert len(live.with_today(daily, q)) == 2
    q_old = live.build_quote("X.WA", "GPW", _intraday("2026-12-14", "Europe/Warsaw", "09:00", 2))
    assert len(live.with_today(daily, q_old)) == 1


def test_session_open():
    assert live.session_open("GPW", pd.Timestamp("2026-12-15 10:00", tz="Europe/Warsaw").tz_convert("UTC"))
    assert not live.session_open("GPW", pd.Timestamp("2026-12-15 18:00", tz="Europe/Warsaw").tz_convert("UTC"))
    assert live.session_open("US", pd.Timestamp("2026-12-15 10:00", tz="America/New_York").tz_convert("UTC"))
    assert not live.session_open("US", pd.Timestamp("2026-12-19 10:00", tz="America/New_York").tz_convert("UTC"))


def test_export_live_with_fake_quotes(tmp_path, monkeypatch):
    md = export.load_market_data()

    def fake_fetch(symbols, period="5d", interval="5m"):
        out = {}
        for s in symbols[:12]:
            last = md.prices[s]
            day = (last.index[-1] + pd.offsets.BDay(1)).strftime("%Y-%m-%d")
            tz, start = ("Europe/Warsaw", "09:00") if md.market_of[s] == "GPW" else ("America/New_York", "09:30")
            out[s] = _intraday(day, tz, start, float(last["Close"].iloc[-1]), drift=0.03,
                               n=30 if interval == "5m" else 17)
        return out

    monkeypatch.setattr(live, "fetch_intraday", fake_fetch)
    res = export.export(tmp_path, live=True)
    assert res["live_quotes"] == 12
    lj = json.loads((tmp_path / "live.json").read_text(encoding="utf-8"))
    assert set(lj) >= {"markets", "provisional", "positions"}
    syms = json.loads((tmp_path / "symbols.json").read_text(encoding="utf-8"))
    with_live = [s for s in syms if s.get("live")]
    assert len(with_live) == 12 and all(s["live"]["new_session"] for s in with_live)
    f = json.loads((tmp_path / "symbols" / f"{with_live[0]['symbol']}.json").read_text(encoding="utf-8"))
    assert len(f["intraday"]) == 30 and len(f["intraday30"]) == 17
