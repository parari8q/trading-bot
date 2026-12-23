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
        r = p["rule"]
        bars = p["bars"][p["decision"] + 1: p["decision"] + 1 + p["hit_day"]]
        # rozstrzygnięcie: w dniu trafienia dotknięta jest tylko linia odpowiedzi, wcześniej żadna
        for b in bars[:-1]:
            assert b[1] < r["up"] and b[2] > r["down"]
        last = bars[-1]
        if p["answer"] == "long":
            assert last[1] >= r["up"] and last[2] > r["down"]
        else:
            assert last[2] <= r["down"] and last[1] < r["up"]
        assert 0 <= p["against_share"] < 1
        assert p["dates"][p["decision"]] == p["date"]
        assert p["facts"]
    assert set(stats["setups"]) == set(P.SETUPS)
    assert 0 < stats["base_up_pct"] < 100


def test_first_touch_rules():
    idx = pd.bdate_range("2020-01-01", periods=6)
    df = pd.DataFrame({"Open": 100.0, "Close": 100.0,
                       "High": [100, 101, 99.5, 103, 100, 100], "Low": [100, 98.5, 99, 99, 96, 100]}, index=idx)
    atr = pd.Series(1.0, index=idx)
    res, day = P.first_touch(df, atr, mult=2, horizon=4)
    # dzień 0: short chwilę działa (98,5), ale pierwsza dotknięta jest górna linia 102 w 3. sesji
    assert res[0] == 1 and day[0] == 3
    both = df.copy(); both.loc[idx[1], ["High", "Low"]] = [103, 97]
    r2, _ = P.first_touch(both, atr, mult=2, horizon=4)
    assert r2[0] == 2  # obie linie w jednej świecy – nierozstrzygnięte
