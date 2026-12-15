"""Zadania z wykresów: układy wykrywane bez zaglądania w przyszłość, zadania kompletne."""
import numpy as np
import pandas as pd

from bot import puzzles as P


def _df(n=900, seed=1):
    rng = np.random.default_rng(seed)
    close = 50 * np.exp(np.cumsum(rng.normal(0.0004, 0.02, n)))
    open_ = close * (1 + rng.normal(0, 0.01, n))
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.02, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.02, n))
    vol = rng.lognormal(12, 0.6, n)
    idx = pd.bdate_range("2018-01-01", periods=n)
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": vol}, index=idx)


def test_detect_no_lookahead():
    df = _df()
    full = P.detect(df)
    for t in (300, 450, 600, 800):
        cut = P.detect(df.iloc[: t + 1])
        for k in P.SETUPS:
            assert bool(full[k].fillna(False).iloc[t]) == bool(cut[k].fillna(False).iloc[t]), (k, t)


def test_build_puzzles_complete():
    prices = {f"S{i}": _df(seed=i) for i in range(12)}
    puzzles, stats = P.build(prices, {}, {})
    assert puzzles, "brak zadań"
    for p in puzzles:
        assert len(p["bars"]) == len(p["dates"]) == P.BEFORE + P.AFTER
        assert p["decision"] == P.BEFORE - 1
        assert p["answer"] == ("long" if p["ret_pct"] > 0 else "short")
        assert p["dates"][p["decision"]] == p["date"]
        assert p["facts"]
    assert set(stats["setups"]) == set(P.SETUPS)
    assert 0 < stats["base_up_pct"] < 100
