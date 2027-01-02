import pandas as pd

from bot import data
from conftest import make_series


def test_short_cached_history_triggers_full_refetch(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "PRICES_DIR", tmp_path)
    inst = data.Instrument("INDEX_GPW", "GPW", ["BAD", "GOOD"], "wig20", "index")
    one_row = make_series(1, 1)
    data.save_cached(inst.key, one_row)
    full = make_series(600, 2)
    calls = []

    def fake_yahoo(sym, start):
        calls.append((sym, start))
        return one_row if sym == "BAD" else full

    monkeypatch.setattr(data, "fetch_yahoo", fake_yahoo)
    monkeypatch.setattr(data, "fetch_stooq", lambda s: None)
    out = data.update_instrument(inst)
    assert len(out) == 600
    assert all(start is None for _, start in calls)  # pełne pobranie, nie dociąganie
    assert len(data.read_cached(inst.key)) == 600


def test_holiday_flat_bars_removed():
    df = make_series(10, 3)
    d = df.index[4]
    df.loc[d, ["Open", "High", "Low", "Close"]] = 50.0
    df.loc[d, "Volume"] = 0.0
    out = data._normalize(df)
    assert d not in out.index and len(out) == 9


def test_incremental_update_sticks_to_same_source(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "PRICES_DIR", tmp_path)
    inst = data.Instrument("INDEX_GPW", "GPW", ["IDX", "ETF"], None, "index")
    etf = make_series(600, 5, start=100.0)
    idx_short = make_series(1, 6, start=4000.0)  # inny poziom cen, krótka historia

    def fake_yahoo(sym, start):
        if sym == "IDX":
            return idx_short
        return etf if start is None else etf[etf.index >= start]

    monkeypatch.setattr(data, "fetch_yahoo", fake_yahoo)
    monkeypatch.setattr(data, "fetch_stooq", lambda s: None)
    first = data.update_instrument(inst)          # pełne pobranie -> ETF (najdłuższa historia)
    assert len(first) == 600 and data._sources()["INDEX_GPW"] == "yahoo:ETF"
    data.save_cached(inst.key, etf.iloc[:-5])     # symulujemy brak 5 ostatnich dni
    again = data.update_instrument(inst)          # dociąganie – nadal z ETF, nie z IDX
    assert len(again) == 600 and abs(again["Close"].iloc[-1] - etf["Close"].iloc[-1]) < 1e-9


def test_unfinished_session_is_dropped():
    df = make_series(3, 7)
    df.index = pd.to_datetime(["2026-11-06", "2026-11-09", "2026-11-10"])
    during = data.drop_unfinished(df, "GPW", pd.Timestamp("2026-11-10 13:30", tz="UTC"))  # 14:30 w Warszawie
    after = data.drop_unfinished(df, "GPW", pd.Timestamp("2026-11-10 17:00", tz="UTC"))   # 18:00 w Warszawie
    assert list(during.index.day) == [6, 9] and len(after) == 3
    us_morning = data.drop_unfinished(df, "US", pd.Timestamp("2026-11-10 13:30", tz="UTC"))
    assert len(us_morning) == 2


def test_gpw_calendar():
    assert data.next_gpw_session(pd.Timestamp("2026-11-10")) == pd.Timestamp("2026-11-12")  # 11.11 święto
    assert data.next_gpw_session(pd.Timestamp("2026-11-06")) == pd.Timestamp("2026-11-09")  # weekend
    assert data.next_gpw_session(pd.Timestamp("2026-12-23")) == pd.Timestamp("2026-12-28")  # Wigilia + święta


def test_frozen_price_detected():
    from bot.indicators import pinned

    df = make_series(400, 8)
    last = df.index[-40:]
    df.loc[last, "Close"] = 32.0
    df.loc[last, "Open"] = 31.98
    df.loc[last, "High"] = 32.02
    df.loc[last, "Low"] = 31.97
    p = pinned(df)
    assert bool(p.iloc[-1]) and not p.iloc[:300].any()


def test_frozen_price_survives_single_spike():
    """Żabka 03.12.2026: jedna sesja z ruchem ~2% w trakcie wezwania nie zdejmuje filtra."""
    from bot.indicators import pinned

    df = make_series(400, 8)
    last = df.index[-40:]
    df.loc[last, "Close"] = 32.0
    df.loc[last, "Open"] = 31.98
    df.loc[last, "High"] = 32.02
    df.loc[last, "Low"] = 31.97
    assert bool(pinned(df).iloc[-1])
    # ostatnia sesja z większym ruchem: średni zakres z 20 sesji wraca do ~40% typowego
    # (stary filtr bez histerezy już by go zdjął, próg zdjęcia to 50%)
    usual = ((df["High"] - df["Low"]) / df["Close"]).iloc[:-40].tail(250).median()
    d = df.index[-1]
    spike = 0.4 * usual * 20 - 19 * (0.05 / 32.0)
    df.loc[d, ["Open", "Low", "Close"]] = [32.0, 32.0, 32.0]
    df.loc[d, "High"] = 32.0 * (1 + spike)
    assert not bool(pinned(df, release=0.3).iloc[-1])  # tak działał filtr przed 05.12.2026
    assert bool(pinned(df).iloc[-1])
    # po powrocie normalnej zmienności filtr schodzi
    df2 = pd.concat([df, make_series(60, 9).set_index(pd.bdate_range(d + pd.Timedelta(days=1), periods=60))])
    assert not bool(pinned(df2).iloc[-1])


def test_gappy_history_detected():
    """PZU 10–12.2026: Yahoo zwracał tylko pojedyncze sesje – sygnały z takich danych są fikcją."""
    from bot.indicators import gappy

    df = make_series(300, 8)
    sessions = df.index
    holes = df.drop(df.index[-30:-1:3])  # brakuje co trzeciej z ostatnich 30 sesji
    g = gappy(holes, sessions)
    assert bool(g.iloc[-1]) and not g.iloc[:250].any()
    assert not gappy(df, sessions).any()
    # pojedyncze braki (≤2 w 20 sesjach) nie blokują
    two = df.drop(df.index[[-5, -12]])
    assert not gappy(two, sessions).any()
    # bez patrzenia w przyszłość: wynik do dnia D nie zależy od danych po D
    cut = holes.index[-10]
    assert gappy(holes[holes.index <= cut], sessions[sessions <= cut]).equals(g[g.index <= cut])


def test_gappy_stock_listed_in_health():
    from bot.data import MarketData, health

    idx = make_series(300, 1)
    full = make_series(300, 2)
    holes = make_series(300, 3)
    holes = holes.drop(holes.index[-30:-1:3])
    md = MarketData({"AAA.WA": full, "PZU.WA": holes}, {"AAA.WA": "GPW", "PZU.WA": "GPW"},
                    {"GPW": idx}, pd.Series(4.0, index=idx.index))
    assert any("niepełne notowania" in i and "PZU" in i for i in health(md))


def test_incomplete_newest_day_is_held_back(monkeypatch):
    raw = {}
    for i, inst in enumerate(data.instruments()):
        df = make_series(400, i + 1)
        df.index = pd.bdate_range(end="2026-11-11", periods=400)
        if inst.kind == "stock" and inst.market == "US" and i % 4 != 0:
            df = df.iloc[:-1]  # większość spółek z USA nie ma jeszcze 11.11
        raw[inst.key] = df
    md = data.load_market_data(raw)
    us = [k for k, m in md.market_of.items() if m == "US"]
    assert all(md.prices[k].index[-1] == pd.Timestamp("2026-11-10") for k in us)
    gpw = [k for k, m in md.market_of.items() if m == "GPW"]
    assert all(md.prices[k].index[-1] == pd.Timestamp("2026-11-11") for k in gpw)


def test_wrong_saved_source_triggers_full_refetch(tmp_path, monkeypatch):
    """13.11.2026: dla 445 spółek z S&P 500 zapisano źródło „yahoo:<pierwsza litera>” (np. ABBV -> A)."""
    monkeypatch.setattr(data, "PRICES_DIR", tmp_path)
    inst = data.Instrument("ABBV", "US", "ABBV", "abbv.us", "stock")
    assert inst.yahoo == ["ABBV"]  # tekst zamiast listy nie jest iterowany po literach
    agilent, abbvie = make_series(600, 11, start=170.0), make_series(600, 12, start=290.0)
    data.save_cached("ABBV", agilent)
    data._set_source("ABBV", "yahoo:A")
    calls = []

    def fake_yahoo(sym, start):
        calls.append((sym, start))
        return {"A": agilent, "ABBV": abbvie}[sym]

    monkeypatch.setattr(data, "fetch_yahoo", fake_yahoo)
    monkeypatch.setattr(data, "fetch_stooq", lambda s: None)
    out = data._update_instrument(inst)
    assert calls == [("ABBV", None)]
    assert abs(out["Close"].iloc[-1] - abbvie["Close"].iloc[-1]) < 1e-9
    assert data._sources()["ABBV"] == "yahoo:ABBV"


def test_duplicated_series_detected():
    a = make_series(100, 1)
    b = make_series(100, 2)
    groups = data.duplicated_series({"ABBV": a, "A": a.copy(), "ABT": b})
    assert groups == [["A", "ABBV"]]


def test_last_completed_session():
    f = data.last_completed_session
    # sobota 14.11.2026, 01:40 UTC: ostatnia zakończona sesja na obu rynkach to piątek 13.11
    assert f("GPW", pd.Timestamp("2026-11-14 01:40", tz="UTC")) == pd.Timestamp("2026-11-13")
    assert f("US", pd.Timestamp("2026-11-14 01:40", tz="UTC")) == pd.Timestamp("2026-11-13")
    # czwartek 12.11 rano: GPW – wtorek 10.11 (11.11 święto), USA – środa 11.11
    assert f("GPW", pd.Timestamp("2026-11-12 06:00", tz="UTC")) == pd.Timestamp("2026-11-10")
    assert f("US", pd.Timestamp("2026-11-12 06:00", tz="UTC")) == pd.Timestamp("2026-11-11")
    # Święto Dziękczynienia 26.11.2026 i Wielki Piątek 03.04.2026 – bez sesji w USA
    assert f("US", pd.Timestamp("2026-11-27 12:00", tz="UTC")) == pd.Timestamp("2026-11-25")
    assert f("US", pd.Timestamp("2026-04-04 12:00", tz="UTC")) == pd.Timestamp("2026-04-02")


def test_lagging_market_flagged():
    raw = {}
    for i, inst in enumerate(data.instruments()):
        df = make_series(400, i + 1)
        df.index = pd.bdate_range(end="2026-11-13", periods=400)
        if inst.market == "GPW":
            df = df.iloc[:-1]  # Yahoo nie opublikował jeszcze GPW z 13.11
        raw[inst.key] = df
    md = data.load_market_data(raw, now=pd.Timestamp("2026-11-14 01:40", tz="UTC"))
    assert md.lagging == {"GPW": pd.Timestamp("2026-11-12")}
    assert md.paper_end(["GPW", "US"]) == pd.Timestamp("2026-11-12")
    assert md.paper_end(["US"]) is None
    assert any("GPW: brak notowań" in i for i in data.health(md))


def _hourly_from_daily(daily: pd.DataFrame, bars: int = 9) -> pd.DataFrame:
    """Świece 1h (9:00–17:00) spójne z podanymi dziennymi: O pierwsza, C ostatnia, H/L w środku."""
    rows = []
    for d, r in daily.iterrows():
        for i in range(bars):
            t = d + pd.Timedelta(hours=9 + i)
            o = r["Open"] if i == 0 else r["Close"]
            c = r["Close"]
            rows.append({"Datetime": t, "Open": o, "High": r["High"] if i == 1 else max(o, c),
                         "Low": r["Low"] if i == 2 else min(o, c), "Close": c, "Volume": r["Volume"] * 0.8 / bars})
    return pd.DataFrame(rows).set_index("Datetime")


def test_missing_sessions_filled_from_hourly(monkeypatch):
    """19.12.2026: Yahoo dla PZU – dzienne świece od 14.10 sztuczne (usuwane), świece 1h prawdziwe."""
    full = make_series(300, 21, start=70.0)
    full.index = pd.bdate_range(end="2026-12-18", periods=300)
    full = full[[data.is_session(d, "GPW") for d in full.index]]
    gaps = [full.index[-30], full.index[-20], *full.index[-5:]]
    have = full.drop(gaps)
    hourly = _hourly_from_daily(full.iloc[-40:])
    calls = []
    monkeypatch.setattr(data, "fetch_yahoo_hourly", lambda s, start: calls.append((s, start)) or hourly)
    now = pd.Timestamp("2026-12-19 10:00", tz="UTC")
    out, filled = data.fill_gaps_from_hourly(have, "PZU.WA", "GPW", now=now)
    assert filled == gaps and calls and calls[0][0] == "PZU.WA"
    for d in gaps:
        for c in ["Open", "High", "Low", "Close"]:
            assert abs(out.loc[d, c] / full.loc[d, c] - 1) < 1e-9
        assert abs(out.loc[d, "Volume"] / full.loc[d, "Volume"] - 1) < 1e-6  # obrót przeskalowany (brak aukcji w 1h)
    assert len(out) == len(full)


def test_hourly_fill_skips_unfinished_day_and_mismatch(monkeypatch):
    full = make_series(300, 22, start=50.0)
    full.index = pd.bdate_range(end="2026-12-18", periods=300)
    full = full[[data.is_session(d, "GPW") for d in full.index]]
    have = full.drop(full.index[-3])
    # w trakcie sesji 18.12 (dzień niezakończony) – 18.12 nie jest brany, choć jest w świecach 1h
    hourly = _hourly_from_daily(full.iloc[-20:])
    monkeypatch.setattr(data, "fetch_yahoo_hourly", lambda s, start: hourly)
    out, filled = data.fill_gaps_from_hourly(have.iloc[:-1], "X.WA", "GPW", now=pd.Timestamp("2026-12-18 12:00", tz="UTC"))
    assert filled == [full.index[-3]] and full.index[-1] not in out.index
    # świece 1h innego instrumentu (inny poziom cen) – nic nie uzupełniamy
    other = _hourly_from_daily(full.iloc[-20:] * 1.5)
    monkeypatch.setattr(data, "fetch_yahoo_hourly", lambda s, start: other)
    out, filled = data.fill_gaps_from_hourly(have, "X.WA", "GPW", now=pd.Timestamp("2026-12-19 10:00", tz="UTC"))
    assert filled == [] and len(out) == len(have)


def test_hourly_fill_ignores_long_suspended_stock(monkeypatch):
    df = make_series(300, 23)
    df.index = pd.bdate_range(end="2026-10-01", periods=300)
    monkeypatch.setattr(data, "fetch_yahoo_hourly", lambda s, start: (_ for _ in ()).throw(AssertionError("bez pobierania")))
    out, filled = data.fill_gaps_from_hourly(df, "AES", "US", now=pd.Timestamp("2026-12-19 10:00", tz="UTC"))
    assert filled == [] and out is df


def test_hourly_fill_scaled_by_dividend_adjustment(monkeypatch):
    """Dzienne ceny Yahoo są korygowane o dywidendy (Murapol −7,6%), godzinowe nie – luka przed dywidendą skalowana."""
    raw = make_series(300, 24, start=30.0)
    raw.index = pd.bdate_range(end="2026-12-18", periods=300)
    raw = raw[[data.is_session(d, "GPW") for d in raw.index]]
    ex = raw.index[-10]
    adj = raw.copy()
    adj.loc[adj.index < ex, ["Open", "High", "Low", "Close"]] *= 0.924
    gap = raw.index[-20]
    monkeypatch.setattr(data, "fetch_yahoo_hourly", lambda s, start: _hourly_from_daily(raw.iloc[-40:]))
    out, filled = data.fill_gaps_from_hourly(adj.drop(gap), "MUR.WA", "GPW", now=pd.Timestamp("2026-12-19 10:00", tz="UTC"))
    assert filled == [gap]
    assert abs(out.loc[gap, "Close"] / adj.loc[gap, "Close"] - 1) < 1e-9


def test_next_session_skips_us_holidays():
    # raport z 31.12.2026 podawał „USA 01.01”, choć 1 stycznia NYSE jest zamknięta
    from bot.report import _nth_session, next_session
    assert next_session(pd.Timestamp("2026-12-31"), "US") == pd.Timestamp("2027-01-04")
    assert next_session(pd.Timestamp("2027-01-15"), "US") == pd.Timestamp("2027-01-19")   # Dzień MLK
    assert next_session(pd.Timestamp("2026-12-30"), "US") == pd.Timestamp("2026-12-31")
    assert next_session(pd.Timestamp("2026-12-30"), "GPW") == pd.Timestamp("2027-01-04")
    assert _nth_session(pd.Timestamp("2027-01-14"), 3, "US") == pd.Timestamp("2027-01-19")
