"""Alerty cenowe: kiedy działają, co wysyłają i że kod dostępu nie wycieka do publicznych logów."""
import json
import logging

import pandas as pd
import pytest

from bot import alerts as A

T0 = pd.Timestamp("2026-12-28 09:00", tz="UTC")


def _bars(prices, start=T0):
    idx = pd.date_range(start, periods=len(prices), freq="1min")
    return pd.DataFrame({"Open": prices, "High": [p + .1 for p in prices], "Low": [p - .1 for p in prices], "Close": prices,
                         "Volume": 1.0}, index=idx)


def _doc(v=120.0, d="up", created="2026-12-28T09:01:30Z", name="PKN.WA", **kw):
    return {"name": name, "criteria": json.dumps({"v": v, "dir": d}), "createdAt": created, "archived": False, **kw}


def test_touch_counts_only_after_alert_was_set():
    a = A.parse("x", _doc())
    assert A.touched(a, _bars([121, 119, 119, 119])) is None              # 121 było przed ustawieniem
    assert A.touched(a, _bars([119, 119, 119, 119.95])) == T0 + pd.Timedelta(minutes=3)    # High 120,05
    down = A.parse("x", _doc(v=100, d="down"))
    assert A.touched(down, _bars([110, 110, 105, 99])) == T0 + pd.Timedelta(minutes=3)


@pytest.mark.parametrize("bad", [
    _doc(archived=True), _doc(lastReviewAt="2026-12-28T10:00:00Z"), _doc(v=-1), _doc(v=float("nan")), _doc(d="x"),
    _doc(name="NIE.MA"), _doc(created="wczoraj"), {"name": "PKN.WA"}, {**_doc(), "criteria": "{"}, {**_doc(), "criteria": "5"}])
def test_finished_or_broken_alerts_are_ignored(bad):
    assert A.parse("x", bad) is None


def test_instrument_is_the_one_from_the_chart():
    assert A.instrument("AAPL")["yahoo"] == "AAPL"
    assert A.instrument("NDX") | {} == {"symbol": "NDX", "yahoo": "^NDX", "market": "US", "name": "Nasdaq 100", "unit": "pkt"}
    assert A.instrument("SAP.DE")["unit"] == "€"
    w = A.instrument("WIG20")                                             # wykres pokazuje ETF w złotych
    assert w["yahoo"] == "ETFBW20TR.WA" and w["unit"] == "zł"


def test_check_sends_once_and_retries_mark(monkeypatch):
    db = {"a1": _doc()}
    msgs, fail = [], {"n": 1}
    monkeypatch.setattr(A, "load", lambda s: [x for x in (A.parse(i, d) for i, d in db.items()) if x])

    def mark(space, aid, t, p):
        if fail["n"]:
            fail["n"] -= 1
            raise A.StoreError("HTTP 503")
        db[aid]["lastReviewAt"] = str(t)
    monkeypatch.setattr(A, "mark", mark)
    monkeypatch.setattr(A, "fetch", lambda syms, period: {"PKN.WA": _bars([119, 119, 121])})
    monkeypatch.setattr(A.telegram, "send", lambda m: msgs.append(m) or True)
    seen, sent = set(), {}
    with pytest.raises(A.StoreError):
        A.check("s", seen, sent)
    assert A.check("s", seen, sent) == 0 and A.check("s", seen, sent) == 0
    assert len(msgs) == 1 and "120,00 zł" in msgs[0] and "#/chart/PKN.WA" in msgs[0]


def test_unsent_message_is_tried_again(monkeypatch):
    monkeypatch.setattr(A, "load", lambda s: [A.parse("a1", _doc())])
    monkeypatch.setattr(A, "fetch", lambda syms, period: {"PKN.WA": _bars([119, 119, 121])})
    monkeypatch.setattr(A.telegram, "send", lambda m: False)
    marked = []
    monkeypatch.setattr(A, "mark", lambda *a: marked.append(a))
    assert A.check("s", set(), {}) == 0 and not marked


def test_code_is_secret_and_never_logged(monkeypatch, caplog):
    import requests
    monkeypatch.setenv("TELEGRAM_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    code = A.space_id()
    assert len(code) == 40 and "123" not in (code[:3],) and code == A.space_id()

    def boom(method, url, **kw):
        raise requests.ConnectionError(f"nie można połączyć z {url}")
    monkeypatch.setattr(requests, "request", boom)
    monkeypatch.setattr(A, "market_active", lambda now: False)
    with caplog.at_level(logging.DEBUG):
        A.run()
    assert "Baza alertów" in caplog.text and code not in caplog.text


def test_market_hours():
    f = lambda s: A.market_active(pd.Timestamp(s, tz="UTC"))  # noqa: E731
    assert f("2026-12-28 08:01") and f("2026-12-28 20:59") and not f("2026-12-28 07:30") and not f("2026-12-27 12:00")
