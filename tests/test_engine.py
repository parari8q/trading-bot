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
    fee = dict(costs, fx_fee_pct=0.005)   # rachunek w zł
    a = Simulator(md, s, s.params({"markets": ["US"]}), risk, fee).run("2015-06-01")
    b = Simulator(md, s, s.params({"markets": ["US"]}), risk, no_fee).run("2015-06-01")
    if len(a.trades):
        assert a.equity.iloc[-1] < b.equity.iloc[-1]


def test_gpw_whole_shares_only(md, risk, costs):
    s = STRATEGIES["A_reversal"]
    res = Simulator(md, s, s.params(), risk, costs).run("2015-06-01")
    gpw = res.trades[res.trades.market == "GPW"]
    assert len(gpw) > 0
    assert (gpw.shares == gpw.shares.round()).all()


def _signal_md(next_open, next_low):
    """Spółka w trendzie, spadek mocniejszy niż indeks -> sygnał A; kontrola następnej sesji."""
    n = 400
    dates = pd.bdate_range("2020-01-01", periods=n)
    close = np.linspace(50, 100, n)
    close[-2] = 92  # jednodniowy spadek (nadal nad średnią 200) -> sygnał na zamknięciu 92
    close[-1] = 86
    df = pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": 1e6}, index=dates)
    df.iloc[-1, df.columns.get_loc("Open")] = next_open
    df.iloc[-1, df.columns.get_loc("Low")] = next_low
    df.iloc[-1, df.columns.get_loc("High")] = max(next_open, 86) * 1.01
    idx = pd.DataFrame({"Open": 100.0, "High": 100.0, "Low": 100.0, "Close": np.linspace(100, 110, n), "Volume": 0.0}, index=dates)
    return _one_stock_md(df, idx), dates


def test_limit_order_not_filled_when_price_stays_above(risk, costs):
    md, dates = _signal_md(next_open=93.0, next_low=92.5)  # nie spada do limitu 92
    s = STRATEGIES["A_reversal"]
    res = Simulator(md, s, s.params({"z_entry": 1.0}), dict(risk, start_capital_pln=5000), dict(costs, entry_order="limit")).run(dates[200])
    assert not res.positions and all(t != dates[-1] for t in res.trades.entry_date)


def test_limit_order_fills_at_open_if_lower(risk, costs):
    md, dates = _signal_md(next_open=91.0, next_low=90.5)
    s = STRATEGIES["A_reversal"]
    res = Simulator(md, s, s.params({"z_entry": 1.0}), dict(risk, start_capital_pln=5000), dict(costs, entry_order="limit")).run(dates[200])
    pos = [p for p in res.positions if p.entry_date == dates[-1]]
    assert pos and abs(pos[0].entry_price - 91.0 * (1 + costs["slippage_pct"]["GPW"])) < 1e-9


def test_mwig40_only_for_versions_that_include_it(md, risk, costs):
    from bot.data import MarketData
    seg = {k: ("mWIG40" if k in ("G6.WA", "G7.WA") else ("WIG20" if m == "GPW" else "US")) for k, m in md.market_of.items()}
    md2 = MarketData(md.prices, md.market_of, md.index, md.usdpln, md.vix, seg)
    s = STRATEGIES["B_breakout"]
    without = Simulator(md2, s, s.params(), risk, costs)
    with_ = Simulator(md2, s, s.params({"include_mwig40": True}), risk, costs)
    assert "G6.WA" not in without.features and "G6.WA" in with_.features
    assert with_._slip("G6.WA", "GPW") == costs["slippage_pct_segment"]["mWIG40"]
    assert without._slip("G0.WA", "GPW") == costs["slippage_pct"]["GPW"]


def test_sp500_segment_only_when_enabled(md, risk, costs):
    from bot.data import MarketData
    seg = {k: ("SP500" if k == "U0" else v) for k, v in md.market_of.items()}
    md2 = MarketData(md.prices, md.market_of, md.index, md.usdpln, md.vix, seg)
    s = STRATEGIES["C_reclaim"]
    off = Simulator(md2, s, s.params({"markets": ["GPW", "US"]}), risk, costs)
    on = Simulator(md2, s, s.params({"markets": ["GPW", "US"], "include_sp500": True}), risk, costs)
    assert "U0" not in off.features and "U0" in on.features
