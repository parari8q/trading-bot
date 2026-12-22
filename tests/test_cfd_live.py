"""Powiadomienia na żywo (bot/cfd_live.py) dają te same zagrania co bot, gdy sesja przychodzi świeca po świecy."""
import pandas as pd

from bot import cfd as C
from bot import cfd_live as L


def test_progressive_matches_history():
    with C.use("US100") as mk:
        df = C.load_archive()
        rows, _ = C.run_history(df)
        days = [(d, x) for d, x in C.split_days(df) if C._full_session(x)]
        checked = 0
        for k in range(len(days) - 6, len(days)):
            d, day = days[k]
            prev_days = [x for _, x in days[:k]]
            prev_close = float(days[k - 1][1]["Close"].iloc[-1])
            st, msgs = {}, []
            for n in range(1, len(day) + 1):
                msgs += L.step(mk, set(C.STRATEGIES), day.iloc[:n], prev_close, prev_days, n == len(day), st, n == 1)
            want = [r for r in rows if r["date"] == f"{d:%Y-%m-%d}"]
            orders = [m for m in msgs if m.startswith("🔔")]
            exits = [m for m in msgs if not m.startswith("🔔")]
            assert len(orders) == len(want), (d, orders, want)
            assert len(exits) == len(want)
            for r in want:
                assert any(f"{r['r']:+.2f} R" in m for m in exits), (r, exits)
            checked += len(want)
        assert checked > 0


def test_to_5m_aligned_to_open():
    o = pd.Timestamp("2026-12-18 14:30", tz="UTC")
    idx = pd.date_range(o, periods=12, freq="1min")
    df = pd.DataFrame({"Open": range(12), "High": range(1, 13), "Low": range(12), "Close": range(1, 13)}, index=idx, dtype=float)
    b = L.to_5m(df, o)
    assert list(b.index) == [o, o + pd.Timedelta("5min"), o + pd.Timedelta("10min")]
    assert b.iloc[0].tolist() == [0, 5, 0, 5]
