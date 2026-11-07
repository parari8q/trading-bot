import numpy as np
import pandas as pd

from bot.data import MarketData
from bot.engine import Simulator
from bot.strategies import STRATEGIES


def test_runs_and_respects_max_positions(md, risk, costs):
    for name, s in STRATEGIES.items():
        res = Simulator(md, s, s.params({"markets": ["GPW", "US"]}), risk, costs).run("2015-06-01")
        assert len(res.equity) > 100
        assert len(res.positions) <= risk["max_positions"]
        # Nigdy więcej niż max_positions otwartych jednocześnie
        t = res.trades
        if len(t):
            events = []
            for _, r in t.iterrows():
                events.append((r.entry_date, 1))
                events.append((r.exit_date, -1))
            events.sort(key=lambda x: (x[0], x[1]))
            open_n = 0
            for _, e in events:
                open_n += e
                assert open_n <= risk["max_positions"]


def test_loss_per_trade_close_to_risk_limit(md, risk, costs):
    """Strata na stopie bez luki nie powinna przekraczać ~2% kapitału (plus koszty)."""
    s = STRATEGIES["A_reversal"]
    res = Simulator(md, s, s.params(), risk, costs).run("2015-06-01")
    stops = res.trades[res.trades.reason == "stop"]
    if len(stops):
        # R bliskie -1 (luki cenowe mogą dać trochę więcej)
        assert stops.r_multiple.median() > -1.3


def _one_stock_md(df, index_df):
    return MarketData({"X.WA": df}, {"X.WA": "GPW"}, {"GPW": index_df}, pd.Series(4.0, index=df.index))


def test_gap_below_stop_fills_at_open(risk, costs):
    # Spółka w trendzie, potem silny spadek względem indeksu -> sygnał A, następnie luka w dół.
    n = 400
    dates = pd.bdate_range("2020-01-01", periods=n)
    close = np.linspace(50, 100, n)
    close[-6:-3] = [92, 88, 85]          # spadek -> sygnał odbicia
    close[-3:] = [86, 60, 61]            # wejście, potem luka w dół
    df = pd.DataFrame({"Open": close, "High": close * 1.005, "Low": close * 0.995, "Close": close,
                       "Volume": 1e6}, index=dates)
    df.iloc[-2, df.columns.get_loc("Open")] = 60.0
    df.iloc[-2, df.columns.get_loc("Low")] = 59.5
    idx = pd.DataFrame({"Open": 100.0, "High": 100.0, "Low": 100.0, "Close": np.linspace(100, 110, n), "Volume": 0.0}, index=dates)
    md = _one_stock_md(df, idx)
    s = STRATEGIES["A_reversal"]
    res = Simulator(md, s, s.params({"z_entry": 1.0}), risk, costs).run(dates[200])
    stopped = res.trades[res.trades.reason == "stop"]
    assert len(stopped) == 1
    # Realizacja po otwarciu (60), nie po wyższej cenie stopu
    assert abs(stopped.iloc[0].exit_price - 60.0) < 1e-6


def test_us_trades_pay_fx_fee(md, risk, costs):
    s = STRATEGIES["B_breakout"]
    no_fee = dict(costs, fx_fee_pct=0.0)
    a = Simulator(md, s, s.params({"markets": ["US"]}), risk, costs).run("2015-06-01")
    b = Simulator(md, s, s.params({"markets": ["US"]}), risk, no_fee).run("2015-06-01")
    if len(a.trades):
        assert a.equity.iloc[-1] < b.equity.iloc[-1]


def test_gpw_whole_shares_only(md, risk, costs):
    s = STRATEGIES["A_reversal"]
    res = Simulator(md, s, s.params(), risk, costs).run("2015-06-01")
    gpw = res.trades[res.trades.market == "GPW"]
    assert len(gpw) > 0
    assert (gpw.shares == gpw.shares.round()).all()
