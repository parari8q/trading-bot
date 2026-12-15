"""Analiza wykresu: pojęcia wykrywane bez zaglądania w przyszłość, pliki kompletne."""
import numpy as np
import pandas as pd

from bot import analysis as A


def _df(n=700, seed=3):
    rng = np.random.default_rng(seed)
    close = 40 * np.exp(np.cumsum(rng.normal(0.0003, 0.02, n)))
    open_ = close * (1 + rng.normal(0, 0.015, n))
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.02, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.02, n))
    idx = pd.bdate_range("2020-01-01", periods=n)
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close,
                         "Volume": rng.lognormal(12, 0.5, n)}, index=idx)


def test_events_no_lookahead():
    df = _df()
    full = A._events(df)
    for t in (260, 400, 555, 699):
        cut = A._events(df.iloc[: t + 1])
        for k in A.CONCEPTS:
            for j in (0, 1):
                assert bool(full[k][j].fillna(False).iloc[t]) == bool(cut[k][j].fillna(False).iloc[t]), (k, j, t)


def test_build_files():
    prices = {f"S{i}": _df(seed=i) for i in range(6)}
    r = A.build(prices, {}, {}, set(prices))
    ids = [c["id"] for c in r["index"]["concepts"]]
    assert ids == list(A.CONCEPTS)
    for k, f in r["files"].items():
        assert f["n"] > 0, k
        for it in f["examples"] + f["today_items"]:
            assert len(it["bars"]) == len(it["dates"]) and 0 <= it["at"] < len(it["bars"])
            assert it["dates"][it["at"]] == it["date"]
