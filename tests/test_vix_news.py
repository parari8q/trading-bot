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
