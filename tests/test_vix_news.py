import pandas as pd

from bot import report
from bot.data import MarketData
from bot.engine import Simulator
from bot.strategies import STRATEGIES, vix_ok


def test_vix_filter_modes():
    dates = pd.bdate_range("2024-01-01", periods=4)
    vix = pd.Series([15, 30, 20, 40], index=dates)
    assert list(vix_ok(vix, dates, {"vix_mode": "off"})) == [True] * 4
    assert list(vix_ok(vix, dates, {"vix_mode": "calm_only", "vix_level": 25})) == [True, False, True, False]
    assert list(vix_ok(vix, dates, {"vix_mode": "stress_only", "vix_level": 25})) == [False, True, False, True]
    assert list(vix_ok(None, dates, {"vix_mode": "calm_only"})) == [True] * 4


def test_vix_filter_reduces_trades(md, risk, costs):
    calm = pd.Series(10.0, index=md.usdpln.index)
    md2 = MarketData(md.prices, md.market_of, md.index, md.usdpln, calm)
    s = STRATEGIES["A_reversal"]
    base = Simulator(md2, s, s.params(), risk, costs).run("2015-06-01")
    stress = Simulator(md2, s, s.params({"vix_mode": "stress_only", "vix_level": 25}), risk, costs).run("2015-06-01")
    assert len(base.trades) > 0 and len(stress.trades) == 0


def test_daily_message_with_news(md, risk, costs):
    s = STRATEGIES["A_reversal"]
    reg = {"variants": [{"id": "A1", "strategy": "A_reversal", "params": {"markets": ["GPW", "US"]},
                         "role": "champion", "paper_start": "2015-06-01"}]}
    res = Simulator(md, s, s.params({"markets": ["GPW", "US"]}), risk, costs).run("2015-06-01")
    # Wymuś jeden sygnał, żeby sprawdzić formatowanie nagłówków
    if not res.pending_entries and res.candidates_last_day:
        res.pending_entries = res.candidates_last_day[:1]
    md2 = MarketData(md.prices, md.market_of, md.index, md.usdpln, pd.Series(22.0, index=md.usdpln.index))
    msg = report.daily_message(md2, reg, {"A1": res}, risk, news_fn=lambda sym, m, n: ["06.11 Testowy nagłówek (PAP)"])
    assert "VIX" in msg
    if res.pending_entries:
        assert "Testowy nagłówek" in msg


def test_google_news_parsing(monkeypatch):
    from datetime import datetime, timezone

    from bot import news

    now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")
    xml = f"""<rss><channel>
      <item><title>Orlen podnosi prognozy - Bankier.pl</title><pubDate>{now}</pubDate><source>Bankier.pl</source></item>
      <item><title>Stara wiadomość - PAP</title><pubDate>Mon, 01 Jan 2024 10:00:00 GMT</pubDate><source>PAP</source></item>
    </channel></rss>""".encode()

    class R:
        content = xml
        def raise_for_status(self):
            pass

    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    out = news.headlines("PKN.WA", "GPW", "Orlen")
    assert len(out) == 1 and "Orlen podnosi prognozy (Bankier.pl)" in out[0]


def test_us_trades_always_remind_about_fx(md, risk):
    from bot.engine import Position, Result, Signal
    last = md.usdpln.index[-1]
    us, gpw = "U0", "G0.WA"
    c_us = float(md.prices[us]["Close"].iloc[-1])
    c_g = float(md.prices[gpw]["Close"].iloc[-1])
    v = {"id": "B1", "strategy": "B_breakout", "params": {"markets": ["GPW", "US"]}, "role": "champion"}
    sig = [Signal(us, "US", last, c_us, c_us * 0.9, 1.0, 1.0), Signal(gpw, "GPW", last, c_g, c_g * 0.9, 1.0, 1.0)]
    pos = [Position(us, "US", 0.1, last, c_us, c_us * 0.9, c_us * 0.9, 100, 10, pending_exit="time", last_close=c_us)]
    res = Result(pd.DataFrame(), pd.Series(dtype=float), pos, sig, cash=3000.0)
    lines = report.variant_block(v, res, md, risk, with_signals=True)
    text = "\n".join(lines)
    assert text.count("PRZEWALUTOWANIE") == 2          # kupno USA + sprzedaż USA, nie GPW
    assert "eWallecie" in text and "USD" in text
    assert "0.5%" in report.fx_reminder(200, "buy", 0.005) and "1.00 zł" in report.fx_reminder(200, "buy", 0.005)
    assert report.fx_fee_pln_account() == 0.005


def test_paper_activity_lists_challenger_positions_and_closed_trades(md, risk, costs):
    s = STRATEGIES["A_reversal"]
    res = Simulator(md, s, s.params({"markets": ["GPW", "US"]}), risk, costs).run("2015-06-01")
    assert len(res.trades) > 0
    last_exit = pd.Timestamp(res.trades["exit_date"].max())
    res.last_date = last_exit
    challenger = {"id": "C9", "strategy": "A_reversal", "params": {}, "role": "challenger"}
    lines = report.paper_activity(challenger, res, md)
    assert any("zamknięta" in x and "zł" in x for x in lines)
    assert sum("teraz" in x for x in lines) == len(res.positions)
    assert not any("teraz" in x for x in report.paper_activity(challenger, res, md, positions_shown=True))
