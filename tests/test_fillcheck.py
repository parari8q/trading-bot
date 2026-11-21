import pandas as pd

from bot import fillcheck, portfolio
from bot.data import MarketData


def _md():
    days = pd.DatetimeIndex(["2026-11-17", "2026-11-18", "2026-11-19"])
    px = pd.DataFrame({"Open": [10, 10, 10], "High": [11, 11, 11], "Low": [9, 9, 9], "Close": [10.0, 10.0, 10.0],
                       "Volume": [1, 1, 1]}, index=days)
    return MarketData({"X.WA": px}, {"X.WA": "GPW"}, {"GPW": px, "US": px}, px["Close"])


def _bars(day, lows):
    idx = pd.date_range(pd.Timestamp(day + " 08:00", tz="UTC"), periods=len(lows), freq="15min")
    return pd.DataFrame({"Low": lows}, index=idx)


def test_check_uses_prices_after_report(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio, "PORTFOLIO_DIR", tmp_path / "p")
    monkeypatch.setattr(portfolio, "LEDGER_DIR", tmp_path / "l")
    (tmp_path / "l").mkdir()
    pd.DataFrame([["X.WA", "GPW", "2026-11-19", 10.0, "2026-11-19", 9.0, 1, -1, -1, 1, "stop"]],
                 columns=["symbol", "market", "entry_date", "entry_price", "exit_date", "exit_price", "shares",
                          "pnl_pln", "r_multiple", "days", "reason"]).to_csv(tmp_path / "l" / "T1_trades.csv", index=False)
    reg = {"variants": [{"id": "T1", "strategy": "A_reversal", "params": {}, "role": "champion", "paper_start": "2026-11-01"}]}
    costs = {"limit_fill_buffer": 0.003}
    # dołek rano (9,0), po raporcie o 13:30 UTC kurs już tylko wyżej limitu 10,0
    lows = [9.0] * 20 + [10.5] * 16
    rlog = pd.DataFrame({"sent_utc": [pd.Timestamp("2026-11-19 13:30", tz="UTC")], "gpw_data": ["2026-11-18"],
                         "us_data": ["2026-11-18"]})
    lines = fillcheck.check(_md(), reg, costs, fetch=lambda s, d: _bars("2026-11-19", lows), rlog=rlog)
    assert "0 z 1" in lines[0] and "❌" in lines[1]
    # raport przed otwarciem – zawsze osiągalne
    rlog["sent_utc"] = [pd.Timestamp("2026-11-19 05:00", tz="UTC")]
    lines = fillcheck.check(_md(), reg, costs, fetch=lambda s, d: None, rlog=rlog)
    assert "1 z 1" in lines[0] and "przed otwarciem" in lines[1]
    # dołek po raporcie – osiągalne
    rlog["sent_utc"] = [pd.Timestamp("2026-11-19 09:00", tz="UTC")]
    lines = fillcheck.check(_md(), reg, costs, fetch=lambda s, d: _bars("2026-11-19", lows), rlog=rlog)
    assert "1 z 1" in lines[0]


def test_log_report_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(fillcheck, "REPORT_LOG", tmp_path / "log.csv")
    md = _md()
    fillcheck.log_report(md, pd.Timestamp("2026-11-20 13:36", tz="UTC"))
    fillcheck.log_report(md, pd.Timestamp("2026-11-21 13:36", tz="UTC"))
    rlog = fillcheck.read_log()
    assert len(rlog) == 2
    assert fillcheck.first_report(pd.Timestamp("2026-11-19"), "GPW", rlog) == pd.Timestamp("2026-11-20 13:36", tz="UTC")
    assert fillcheck.first_report(pd.Timestamp("2026-11-20"), "GPW", rlog) is None


def test_timing_note():
    md, d = _md(), pd.Timestamp("2026-11-20")
    assert fillcheck.timing_note(md, pd.Timestamp("2026-11-20 06:00", tz="UTC"), d) is None
    assert "już trwa" in fillcheck.timing_note(md, pd.Timestamp("2026-11-20 13:36", tz="UTC"), d)
    assert "zakończyła" in fillcheck.timing_note(md, pd.Timestamp("2026-11-21 02:46", tz="UTC"), d)
    assert fillcheck.timing_note(md, None, d) is None
