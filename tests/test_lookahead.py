"""Test na „patrzenie w przyszłość” (wzorowany na lookahead-analysis z freqtrade).

Sygnał z dnia D musi być identyczny niezależnie od tego, czy znamy dane po dniu D.
Jeśli strategia przypadkiem używa przyszłych notowań (np. źle przesunięta średnia),
wynik na danych uciętych w dniu D różni się od wyniku na pełnych danych.
"""
import numpy as np
import pandas as pd
import pytest

from bot.data import MarketData
from bot.engine import Simulator
from bot.strategies import STRATEGIES

COLS = ["entry", "exit", "score", "atr"]


def _cut(md, end):
    return MarketData({k: v[v.index <= end] for k, v in md.prices.items()}, md.market_of,
                      {k: v[v.index <= end] for k, v in md.index.items()}, md.usdpln,
                      None if md.vix is None else md.vix[md.vix.index <= end], md.segment_of)


@pytest.mark.parametrize("name", list(STRATEGIES))
def test_strategy_signals_do_not_use_future_data(md, name):
    s = STRATEGIES[name]
    p = s.params({"markets": ["GPW", "US"]})
    dates = md.prices["G0.WA"].index
    for cut in (dates[400], dates[700], dates[1100]):
        for sym in list(md.prices)[:6]:
            m = md.market_of[sym]
            full = s.prepare(md.prices[sym], md.index[m], p)
            part = s.prepare(md.prices[sym][md.prices[sym].index <= cut], md.index[m][md.index[m].index <= cut], p)
            a, b = full.loc[cut, COLS], part.loc[cut, COLS]
            for c in COLS:
                x, y = a[c], b[c]
                if isinstance(x, (float, np.floating)) and (np.isnan(x) and np.isnan(y)):
                    continue
                assert x == pytest.approx(y, rel=1e-9, abs=1e-12), f"{name} {sym} {cut.date()} {c}: {x} vs {y}"


@pytest.mark.parametrize("name", list(STRATEGIES))
def test_simulation_up_to_cut_matches_full_run(md, risk, costs, name):
    """Transakcje zamknięte przed dniem D są takie same w symulacji ucinanej i pełnej."""
    s = STRATEGIES[name]
    p = s.params({"markets": ["GPW", "US"]})
    cut = md.prices["G0.WA"].index[1000]
    full = Simulator(md, s, p, risk, costs).run(start="2016-01-04")
    part = Simulator(_cut(md, cut), s, p, risk, costs).run(start="2016-01-04")
    f = full.trades[full.trades.exit_date <= cut].reset_index(drop=True)
    g = part.trades[part.trades.exit_date <= cut].reset_index(drop=True)
    pd.testing.assert_frame_equal(f, g)
