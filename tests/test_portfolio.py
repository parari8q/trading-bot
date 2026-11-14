import pandas as pd
import pytest

from bot import portfolio
from bot.data import MarketData
from bot.engine import Simulator
from bot.strategies import STRATEGIES


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio, "PORTFOLIO_DIR", tmp_path / "p")
    monkeypatch.setattr(portfolio, "LEDGER_DIR", tmp_path / "l")


def _cut(md, end):
    return MarketData({k: v[v.index <= end] for k, v in md.prices.items()}, md.market_of,
                      {k: v[v.index <= end] for k, v in md.index.items()}, md.usdpln, md.vix)


V1 = {"id": "T1", "strategy": "A_reversal", "params": {"markets": ["GPW", "US"]}, "role": "champion", "paper_start": "2016-01-04"}


def test_incremental_equals_full_run(md, risk, costs, dirs):
    """Przetwarzanie dzień po dniu (ze stanem) daje to samo co jedna pełna symulacja."""
    dates = md.prices["G0.WA"].index
    for end in [dates[600], dates[800], dates[1000], dates[-1]]:
        portfolio.advance(_cut(md, end), V1, risk, costs)
    s = STRATEGIES["A_reversal"]
    full = Simulator(md, s, s.params({"markets": ["GPW", "US"]}), risk, costs).run(start="2016-01-04")
    inc = portfolio.ledger("T1")
    assert len(inc) == len(full.trades) > 0
    assert abs(inc.pnl_pln.sum() - full.trades.pnl_pln.sum()) < 1e-6
    assert abs(portfolio.equity("T1").iloc[-1] - full.equity.iloc[-1]) < 0.01


def test_past_trades_are_frozen(md, risk, costs, dirs):
    """Zmiana kosztów/kodu po fakcie nie przepisuje wykonanych już transakcji."""
    dates = md.prices["G0.WA"].index
    portfolio.advance(_cut(md, dates[900]), V1, risk, costs)
    before = portfolio.ledger("T1").copy()
    portfolio.advance(md, V1, risk, dict(costs, slippage_pct={"GPW": 0.01, "US": 0.01}))
    after = portfolio.ledger("T1").iloc[: len(before)]
    pd.testing.assert_frame_equal(before.reset_index(drop=True), after.reset_index(drop=True))


def test_rerun_same_day_changes_nothing(md, risk, costs, dirs):
    portfolio.advance(md, V1, risk, costs)
    n = len(portfolio.ledger("T1"))
    portfolio.advance(md, V1, risk, costs)
    assert len(portfolio.ledger("T1")) == n


def test_lagging_market_portfolio_waits(md, risk, costs, dirs):
    """Gdy GPW nie ma jeszcze ostatniej sesji, portfel GPW+USA czeka, zamiast pominąć ją na zawsze;
    po dociągnięciu GPW wynik jest identyczny jak przy komplecie danych od razu."""
    dates = md.prices["G0.WA"].index
    portfolio.advance(_cut(md, dates[1200]), V1, risk, costs)
    d1, d2 = dates[1201], dates[1202]
    partial = _cut(md, d2)
    for k, m in partial.market_of.items():
        if m == "GPW":
            partial.prices[k] = partial.prices[k][partial.prices[k].index <= d1]  # GPW bez d2
    partial.lagging = {"GPW": d1}
    portfolio.advance(partial, V1, risk, costs)
    assert portfolio.load_state("T1")["last_date"] == str(d1.date())
    portfolio.advance(md, V1, risk, costs)
    s = STRATEGIES["A_reversal"]
    full = Simulator(md, s, s.params({"markets": ["GPW", "US"]}), risk, costs).run(start="2016-01-04")
    assert len(portfolio.ledger("T1")) == len(full.trades)
    assert abs(portfolio.equity("T1").iloc[-1] - full.equity.iloc[-1]) < 0.01


def test_us_only_portfolio_ignores_gpw_lag(md, risk, costs, dirs):
    v = dict(V1, id="T2", params={"markets": ["US"]})
    md2 = _cut(md, md.prices["U0"].index[-1])
    md2.lagging = {"GPW": md.prices["G0.WA"].index[-5]}
    res = portfolio.advance(md2, v, risk, costs)
    assert res.last_date == md.prices["U0"].index[-1]
