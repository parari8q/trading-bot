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
