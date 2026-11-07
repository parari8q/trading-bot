import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.data import MarketData  # noqa: E402


def make_series(n: int, seed: int, drift: float = 0.0004, vol: float = 0.018, start: float = 100.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2014-01-01", periods=n)
    rets = rng.normal(drift, vol, n)
    close = start * np.exp(np.cumsum(rets))
    open_ = close * np.exp(rng.normal(0, vol / 3, n))
    high = np.maximum(open_, close) * np.exp(np.abs(rng.normal(0, vol / 2, n)))
    low = np.minimum(open_, close) * np.exp(-np.abs(rng.normal(0, vol / 2, n)))
    volume = rng.lognormal(12, 0.5, n)
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": volume}, index=dates)


def make_market_data(n: int = 1500, n_gpw: int = 8, n_us: int = 6) -> MarketData:
    prices, market_of = {}, {}
    for i in range(n_gpw):
        prices[f"G{i}.WA"] = make_series(n, seed=i, drift=0.0003 + 0.0001 * (i % 3))
        market_of[f"G{i}.WA"] = "GPW"
    for i in range(n_us):
        prices[f"U{i}"] = make_series(n, seed=100 + i, drift=0.0004)
        market_of[f"U{i}"] = "US"
    index = {"GPW": make_series(n, seed=999, vol=0.01), "US": make_series(n, seed=998, vol=0.01)}
    fx = make_series(n, seed=555, drift=0.0, vol=0.004, start=4.0)["Close"]
    return MarketData(prices, market_of, index, fx)


@pytest.fixture(scope="session")
def md():
    return make_market_data()


@pytest.fixture(scope="session")
def risk():
    from bot.data import load_config
    return load_config("risk.yaml")


@pytest.fixture(scope="session")
def costs():
    from bot.data import load_config
    return load_config("costs.yaml")
