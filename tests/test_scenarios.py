import pandas as pd

from bot import scenarios
from bot.strategies import STRATEGIES


def test_near_misses_and_logging(md, costs, tmp_path):
    champs = [{"strategy": "A_reversal", "params": {"markets": ["GPW", "US"], "z_entry": 2.5}},
              {"strategy": "B_breakout", "params": {"markets": ["GPW", "US"]}}]
    scen = scenarios.near_misses(md, champs, costs, top=3, max_need=0.5)
    assert len(scen) <= 3
    for s in scen:
        assert s.need > 0
        assert s.p_signal is None or 0 <= s.p_signal <= 1
        assert s.p_win is None or 0 <= s.p_win <= 1
    lines = scenarios.format_lines(scen)
    if scen:
        assert "Prawie sygnały" in lines[0]
    path = tmp_path / "fc.csv"
    scenarios.log_forecasts(scen, md.last_date, path)
    scenarios.log_forecasts(scen, md.last_date, path)  # drugi raz tego samego dnia – bez duplikatów
    if scen:
        assert len(pd.read_csv(path)) == len(scen)


def test_signal_outcomes_are_consistent(md, costs):
    p = STRATEGIES["A_reversal"].params({"markets": ["GPW", "US"]})
    out = scenarios.signal_outcomes(md, "A_reversal", p, costs)
    assert len(out) > 20
    assert out.filled.all()
    # R i % wyniku mają ten sam znak
    assert ((out.r > 0) == (out.pnl_pct > 0)).all()


def test_forecast_dated_by_symbol_session(tmp_path):
    """Prognoza dostaje datę sesji z danych spółki, nie najnowszej sesji innego rynku –
    bez duplikatu, gdy GPW czeka na publikację, a USA ma już nowszą sesję."""
    path = tmp_path / "fc.csv"
    s = scenarios.Scenario("PKO.WA", "GPW", "A_reversal", 0.04, "x", 0.06, 100, 0.6, 0.01, 50, False,
                           pd.Timestamp("2026-11-26"))
    scenarios.log_forecasts([s], pd.Timestamp("2026-11-26"), path)
    scenarios.log_forecasts([s], pd.Timestamp("2026-11-27"), path)  # USA ma 27.11, GPW nadal 26.11
    fc = pd.read_csv(path)
    assert list(fc["date"]) == ["2026-11-26"]


def test_calibration_drops_repeated_forecasts():
    fc = pd.DataFrame({
        "date": pd.to_datetime(["2026-11-25", "2026-11-26", "2026-11-27", "2026-11-26"]),
        "symbol": ["OPL.WA", "OPL.WA", "OPL.WA", "PKO.WA"],
        "strategy": ["B_breakout"] * 3 + ["A_reversal"],
        "need": [0.035, 0.032, 0.032, 0.04], "p_signal": [0.11, 0.12, 0.12, 0.06]})
    out = scenarios._drop_repeats(fc)
    assert len(out) == 3
    assert pd.Timestamp("2026-11-27") not in set(out["date"])
