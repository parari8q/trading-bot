"""Mapa rynku, skaner i dane finansowe: liczby zgadzają się z notowaniami, błędne dane nie przechodzą."""
from datetime import date

import numpy as np
import pandas as pd

from bot import fundamentals as F
from bot import market as M


def _df(n=300, start=100.0, step=0.1):
    c = start + step * np.arange(n)
    return pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c, "Volume": 1000.0},
                        index=pd.bdate_range("2025-01-01", periods=n))


def test_metrics_from_closed_sessions():
    df = _df()
    c = df["Close"]
    m = M.metrics(df)
    assert m["p"] == round(c.iloc[-1], 4)
    assert m["d1"] == round((c.iloc[-1] / c.iloc[-2] - 1) * 100, 2)
    assert m["m1"] == round((c.iloc[-1] / c.iloc[-22] - 1) * 100, 2)
    assert m["ema"] > 0 and m["hi"] == round((c.iloc[-1] / (c.iloc[-1] + 1) - 1) * 100, 1) and m["vol"] == 1.0


def test_live_price_counts_from_last_close_and_can_set_new_high():
    df = _df()
    m = M.metrics(df, live_price=200.0)
    assert m["p"] == 200 and m["hi"] == 0
    assert m["d1"] == round((200 / df["Close"].iloc[-1] - 1) * 100, 2)
    assert m["w1"] == round((200 / df["Close"].iloc[-5] - 1) * 100, 2)


def test_short_history_leaves_out_year_values():
    m = M.metrics(_df(15))
    assert "ema" not in m and "hi" not in m and m["m1"] is None


def test_rows_scale_fundamentals_and_skip_stale():
    df = _df()
    it = lambda s, d: {"symbol": s, "ticker": s, "name": s, "market": "US", "df": d}  # noqa: E731
    p = df["Close"].iloc[-1]
    fund = {"AAPL": {"px": p / 2, "pe": 10, "div": 1.0, "cap": 1e9}, "MSFT": {"px": p / 10, "pe": 10, "cap": 1e9}}
    out = {r["s"]: r for r in M.rows([it("AAPL", df), it("MSFT", df), it("NVDA", df.iloc[:-20])], fund)}
    assert set(out) == {"AAPL", "MSFT"}                                   # NVDA bez notowań od tygodni
    assert out["AAPL"]["pe"] == 20 and out["AAPL"]["cap"] == 2e9 and out["AAPL"]["sec"] == "Technologia"
    assert "pe" not in out["MSFT"]                                        # kurs 10× inny = split, nie zgadujemy


def test_every_chart_stock_has_a_sector():
    from bot.earnings import symbols
    sec = M.sectors()
    assert [s for s in symbols() if s not in sec] == []


def test_fundamentals_parse():
    assert F.parse({"currentPrice": 100, "trailingPE": 12.345, "dividendRate": 3, "marketCap": 5e9}) == \
        {"px": 100, "pe": 12.35, "div": 3, "cap": 5000000000}
    x = F.parse({"currentPrice": 10, "trailingPE": "Infinity", "trailingEps": -1.0, "dividendRate": 9})
    assert x == {"px": 10, "loss": 1}                                     # 90% dywidendy = błąd danych
    assert F.parse({"trailingPE": 5}) is None


def test_fundamentals_update_keeps_old_when_yahoo_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "FILE", tmp_path / "f.json")
    F.update(["A", "B"], fetch=lambda s: {"px": 1.0}, today=date(2026, 12, 1))

    def boom(s):
        raise RuntimeError
    assert F.update(["A", "B"], fetch=boom, today=date(2026, 12, 5))["todo"] == 0
    assert F.update(["A", "B"], fetch=boom, today=date(2026, 12, 9))["ok"] == 0
    assert set(F.fresh(date(2026, 12, 9))) == {"A", "B"} and F.fresh(date(2027, 3, 1)) == {}
