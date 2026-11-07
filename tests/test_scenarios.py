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
