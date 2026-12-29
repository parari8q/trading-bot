"""Eksport danych dla aplikacji (folder `app/`, strona na GitHub Pages).

Aplikacja jest statyczna: czyta wyłącznie pliki JSON przygotowane tutaj. Eksport niczego nie
zmienia w stanie bota – tylko czyta zamrożone portfele, dzienniki, raporty i notowania.

  python -m bot.cli export --out _site/data

Pliki:
  meta.json           – kiedy wygenerowano, daty danych GPW/USA, VIX, zasady ryzyka
  variants.json       – wszystkie wersje strategii z wynikami na niby, krzywą kapitału,
                        transakcjami i otwartymi pozycjami
  signals.json        – sygnały mistrzów na następną sesję (z wyjaśnieniem „dlaczego”)
  symbols.json        – lista spółek dostępnych na wykresach
  symbols/<SYM>.json  – notowania (3 lata), sygnały strategii z wyjaśnieniem, transakcje na niby
  puzzles/index.json  – zadania z wykresów (long czy short?) i statystyki układów, puzzles/<id>.json – zadanie
  analysis/index.json – skaner pojęć analizy technicznej (fill the gap, EMA 200, RSI…), analysis/<id>.json
  m1/<rynek>.json     – świece 1-min z ostatnich sesji (tylko wykres Na żywo)
  cfd.json            – laboratorium CFD na otwarcie Nasdaqa (bot/cfd.py)
  ai/*.json           – teksty Gemini: poranny skrót, komentarz do dziennika, recenzje strategii (bot/ai.py)
  earnings.json       – terminy najbliższych raportów kwartalnych spółek z USA (bot/earnings.py)
  market.json         – mapa rynku i skaner spółek (bot/market.py)
  history.json        – dziennik zmian, raporty dzienne i tygodniowe, prognozy
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pandas as pd

from . import indicators as ind
from . import variants as V
from .data import ROOT, display_name, load_config, load_market_data
from .strategies import STRATEGIES

STATE = ROOT / "state"
REPORTS = ROOT / "reports"
CHART_YEARS = 3
STRATEGY_HOW = {
    "A_reversal": [
        "Szukamy silnej spółki, czyli takiej, której kurs jest nad średnią z 200 dni (długi trend wzrostowy).",
        "Sygnał pojawia się, gdy w ostatnich 5 sesjach spadła wyraźnie mocniej niż cały rynek (WIG20). "
        "Takie przesadne spadki w zdrowych spółkach często odrabiają się w ciągu kilku dni.",
        "Sprzedaż: gdy kurs zamknie się nad średnią z 5 dni, najpóźniej po 10 sesjach.",
        "Stop loss jest szeroki (3× ATR, czyli trzykrotność typowego dziennego ruchu), bo przy odbiciach "
        "ciasny stop częściej wyrzuca z dobrej pozycji.",
    ],
    "B_breakout": [
        "Kupujemy, gdy kurs zamyka się powyżej najwyższej ceny z ostatniego roku.",
        "Warunki: obrót wyraźnie większy niż zwykle (1,5× średniej z 20 dni), a średnia z 21 dni co najmniej "
        "5% nad średnią z 200 dni, czyli silny trend.",
        "Badania pokazują, że spółki przy rocznych szczytach mają skłonność do dalszych wzrostów, bo inwestorzy "
        "boją się kupować „za drogo” i reagują z opóźnieniem.",
        "Gramy tylko, gdy cały rynek jest nad swoją średnią 200 – to chroni przed krachami.",
        "Sprzedaż: stop kroczący (3× ATR pod najwyższą ceną od zakupu, przesuwany tylko w górę) albo po 20 sesjach.",
    ],
    "C_reclaim": [
        "Spółka jest w trendzie wzrostowym (kurs nad średnią z 200 dni), ale na chwilę spadła pod średnią z 20 dni.",
        "Sygnał pojawia się, gdy kurs wraca nad średnią z 20 dni – to znak, że krótka korekta się kończy i trend wraca.",
        "Gramy tylko, gdy cały rynek jest nad swoją średnią 200.",
        "Sprzedaż: stop kroczący (3× ATR) albo po 20 sesjach.",
        "Wersja eksperymentalna: w testach wynik mocno zależał od długości średniej, dlatego jej sygnały są tylko na niby.",
    ],
}
STRATEGY_NAMES = {"A_reversal": "A – odbicie", "B_breakout": "B – wybicie",
                  "C_reclaim": "C – powrót nad średnią 20"}


def _num(x, nd: int = 4):
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, nd)


def _finite(o):
    """NaN/inf → null: przeglądarka nie wczyta JSON-a z NaN (17.12.2026 cała apka stała przez jedną średnią z pustej próbki)."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_finite(v) for v in o]
    return o


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(_finite(obj), f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path) if path.exists() else pd.DataFrame()


def _short(symbol: str) -> str:
    return symbol.replace(".WA", "")


def _name_only(symbol: str) -> str:
    """Sama nazwa spółki, np. 'Alior Bank' (bez symbolu)."""
    full = display_name(symbol)
    return re.sub(r"\s*\([^)]*\)$", "", full)


# --- wyjaśnienia sygnałów -------------------------------------------------------------------

def _fmt(x: float, nd: int = 2) -> str:
    return f"{x:,.{nd}f}".replace(",", " ").replace(".", ",")


def explain(strategy: str, p: dict, df: pd.DataFrame, index_df: pd.DataFrame, i: int, cur: str) -> str:
    """Jedno-dwa zdania po polsku: dlaczego strategia dała sygnał w dniu o indeksie `i`."""
    c = df["Close"]
    close = float(c.iloc[i])
    sma200 = ind.sma(c, 200).iloc[i]
    parts: list[str] = []
    if strategy == "A_reversal":
        n = int(p["lookback"])
        drop = (close / float(c.iloc[i - n]) - 1) * 100 if i >= n else float("nan")
        ic = index_df["Close"].reindex(df.index).ffill()
        idrop = (float(ic.iloc[i]) / float(ic.iloc[i - n]) - 1) * 100 if i >= n else float("nan")
        z = ind.relative_return_z(c, index_df["Close"], n).iloc[i]
        parts.append(f"W {n} sesji kurs zmienił się o {_fmt(drop, 1)}%, a indeks o {_fmt(idrop, 1)}% – "
                     f"spadek mocniejszy niż rynek (z = {_fmt(z, 1)}, próg −{_fmt(float(p['z_entry']), 1)}).")
        parts.append(f"Długi trend nadal w górę: kurs {_fmt(close)} {cur} nad średnią 200 ({_fmt(sma200)}).")
    elif strategy == "B_breakout":
        n = int(p["lookback"])
        prior_high = float(df["High"].rolling(n, min_periods=n).max().shift(1).iloc[i])
        vol = float(df["Volume"].iloc[i])
        vavg = float(ind.sma(df["Volume"], 20).iloc[i] or 0)
        mad = float(ind.mad_ratio(c).iloc[i])
        parts.append(f"Zamknięcie {_fmt(close)} {cur} powyżej szczytu z ostatniego roku ({_fmt(prior_high)}).")
        if vavg > 0:
            parts.append(f"Obrót {_fmt(vol / vavg, 1)}× średniej z 20 dni (wymagane {_fmt(float(p['vol_mult']), 1)}×).")
        parts.append(f"Średnia 21 / średnia 200 = {_fmt(mad, 2)} (silny trend od {_fmt(float(p['mad_min']), 2)}).")
    elif strategy == "C_reclaim":
        n = int(p["ma_len"])
        ma = ind.sma(c, n)
        parts.append(f"Kurs wrócił nad średnią {n} dni: wczoraj {_fmt(float(c.iloc[i - 1]))} pod nią, "
                     f"dziś {_fmt(close)} {cur} nad nią ({_fmt(float(ma.iloc[i]))}).")
        parts.append(f"Trend wzrostowy: kurs nad średnią 200 ({_fmt(sma200)}).")
    if p.get("market_filter"):
        parts.append("Rynek (indeks) nad swoją średnią 200 – filtr rynku przepuszcza sygnał.")
    return " ".join(parts)


# --- poszczególne pliki ------------------------------------------------------------------------

def _variants(reg: dict, md) -> list[dict]:
    summary = {}
    sp = REPORTS / "summary.json"
    if sp.exists():
        summary = json.loads(sp.read_text(encoding="utf-8")).get("variants", {})
    out = []
    for v in reg["variants"]:
        vid = v["id"]
        eq = _read_csv(STATE / "ledger" / f"{vid}_equity.csv")
        tr = _read_csv(STATE / "ledger" / f"{vid}_trades.csv")
        pf_path = STATE / "portfolios" / f"{vid}.json"
        pf = json.loads(pf_path.read_text(encoding="utf-8")) if pf_path.exists() else {}
        s = summary.get(vid, {})
        trades = []
        for r in tr.to_dict("records"):
            trades.append({
                "symbol": r["symbol"], "name": display_name(r["symbol"]), "market": r["market"],
                "entry_date": r["entry_date"], "entry_price": _num(r["entry_price"]),
                "exit_date": r["exit_date"], "exit_price": _num(r["exit_price"]),
                "shares": _num(r["shares"]), "pnl_pln": _num(r["pnl_pln"], 2),
                "r": _num(r["r_multiple"], 2), "days": int(r["days"]), "reason": r["reason"],
            })
        positions = []
        for p in pf.get("positions", []):
            last = p.get("last_close")
            positions.append({
                "symbol": p["symbol"], "name": display_name(p["symbol"]), "market": p["market"],
                "shares": _num(p["shares"]), "entry_date": p["entry_date"],
                "entry_price": _num(p["entry_price"]), "stop": _num(p["stop"]),
                "initial_stop": _num(p.get("initial_stop")), "last_close": _num(last),
                "change_pct": _num((last / p["entry_price"] - 1) * 100, 2) if last else None,
                "days_held": p.get("days_held"),
            })
        out.append({
            "id": vid, "strategy": v["strategy"], "strategy_name": STRATEGY_NAMES.get(v["strategy"], v["strategy"]),
            "role": v["role"], "experimental": bool(v.get("experimental")),
            "params": V.full_params(v), "changes": v.get("changes"), "origin": v.get("origin"),
            "note": v.get("note"), "created": v.get("created"), "paper_start": v.get("paper_start"),
            "retired": v.get("retired"),
            "equity": [[r["date"], _num(r["equity_pln"], 2)] for r in eq.to_dict("records")],
            "final_equity": _num(pf.get("equity", eq["equity_pln"].iloc[-1] if len(eq) else None), 2),
            "cash": _num(pf.get("cash"), 2),
            "stats": {k: s.get(k) for k in ("trades", "return_pct", "max_drawdown_pct", "return_after_tax_pct",
                                             "win_rate_pct", "avg_r", "profit_factor", "t_stat")} if s else {},
            "backtest": v.get("backtest"),
            "trades": trades, "positions": positions,
            "pending": pf.get("pending", []),
        })
    return out


def _signals(reg: dict, md) -> list[dict]:
    sp = REPORTS / "summary.json"
    summary = json.loads(sp.read_text(encoding="utf-8")).get("variants", {}) if sp.exists() else {}
    out = []
    for v in V.active(reg):
        for s in summary.get(v["id"], {}).get("signals_next_session", []):
            sym = s["symbol"]
            df = md.prices.get(sym)
            why = None
            market = md.market_of.get(sym, "GPW")
            if df is not None and market in md.index:
                try:
                    why = explain(v["strategy"], V.full_params(v), df, md.index[market], len(df) - 1,
                                  "zł" if market == "GPW" else "$")
                except Exception:  # noqa: BLE001
                    why = None
            close, stop = s.get("close"), s.get("stop")
            out.append({
                "variant": v["id"], "role": v["role"], "experimental": bool(v.get("experimental")),
                "strategy": v["strategy"], "strategy_name": STRATEGY_NAMES.get(v["strategy"]),
                "symbol": sym, "name": display_name(sym), "market": market,
                "limit": _num(close), "stop": _num(stop),
                "stop_pct": _num((stop / close - 1) * 100, 2) if close and stop else None,
                "score": _num(s.get("score"), 3), "why": why,
            })
    return out


def _chart_symbols(md, variants: list[dict], signals: list[dict]) -> list[str]:
    syms = {k for k, seg in md.segment_of.items() if seg in ("WIG20", "mWIG40", "US", "SP500")}
    for v in variants:
        syms |= {t["symbol"] for t in v["trades"]} | {p["symbol"] for p in v["positions"]}
    syms |= {s["symbol"] for s in signals}
    return sorted(s for s in syms if s in md.prices)


def breadth(md) -> dict:
    """Kondycja rynku: jaka część spółek jest nad średnią 50 i 200 sesji, przy rocznym szczycie lub dołku."""
    groups = {"GPW": ("WIG20", "mWIG40"), "USA": ("US", "SP500")}
    out = {}
    for name, segs in groups.items():
        a50 = a200 = hi = lo = n = 0
        for sym, seg in md.segment_of.items():
            df = md.prices.get(sym)
            if seg not in segs or df is None or len(df) < 252:
                continue
            c = df["Close"]
            last = c.iloc[-1]
            n += 1
            a50 += last > c.iloc[-50:].mean()
            a200 += last > c.iloc[-200:].mean()
            hi += last >= c.iloc[-252:].max() * 0.98
            lo += last <= c.iloc[-252:].min() * 1.02
        if n:
            out[name] = {"n": n, "above50_pct": round(float(a50) / n * 100, 1), "above200_pct": round(float(a200) / n * 100, 1),
                         "near_high_pct": round(float(hi) / n * 100, 1), "near_low_pct": round(float(lo) / n * 100, 1)}
    return out


def _active_syms(variants: list[dict], signals: list[dict]) -> set[str]:
    out = {s["symbol"] for s in signals}
    for v in variants:
        out |= {p["symbol"] for p in v["positions"]}
    return out


def _iso(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%dT%H:%M:%SZ")


def _live_info(sym: str, md, q) -> dict | None:
    """Bieżąca cena z sesji (świece 5-min) i zmiana względem ostatniego zamknięcia."""
    if q is None or q.today is None:
        return None
    daily = md.prices[sym]
    new_session = q.session_date > daily.index[-1]
    ref = float(daily["Close"].iloc[-1]) if new_session else (float(daily["Close"].iloc[-2]) if len(daily) > 1 else None)
    price = float(q.today["Close"])
    from .live import DELAY_MIN
    return {"price": _num(price), "time": _iso(q.last_time), "session": f"{q.session_date:%Y-%m-%d}",
            "new_session": bool(new_session), "delay_min": DELAY_MIN.get(q.market, 0),
            "change_pct": _num((price / ref - 1) * 100, 2) if ref else None,
            "open": _num(q.today["Open"]), "high": _num(q.today["High"]), "low": _num(q.today["Low"]),
            "volume": _num(q.today["Volume"], 0)}


def _symbol_file(sym: str, md, reg: dict, variants: list[dict], q=None) -> dict:
    df = md.prices[sym]
    market = md.market_of[sym]
    cur = "zł" if market == "GPW" else "$"
    start = df.index[-1] - pd.DateOffset(years=CHART_YEARS)
    view = df[df.index >= start]
    first_i = len(df) - len(view)
    bars = [[int(ts.timestamp() * 1000), _num(r.Open), _num(r.High), _num(r.Low), _num(r.Close), _num(r.Volume, 0)]
            for ts, r in zip(view.index, view.itertuples())]
    # Sygnały strategii (wersje mistrzów i pretendentów aktywnych, które obejmują tę spółkę).
    from .strategies import in_universe
    by_day: dict[tuple, dict] = {}
    index_df = md.index.get(market)
    for v in V.active(reg):
        p = V.full_params(v)
        if index_df is None or not in_universe(md, sym, p):
            continue
        try:
            prep = STRATEGIES[v["strategy"]].prepare(df, index_df, p)
        except Exception:  # noqa: BLE001
            continue
        entries = prep["entry"].to_numpy()
        for i in range(first_i, len(df)):
            if not entries[i]:
                continue
            k = (v["strategy"], i)
            if k in by_day:
                by_day[k]["variants"].append(v["id"])
                continue
            by_day[k] = {"t": int(df.index[i].timestamp() * 1000), "date": f"{df.index[i]:%Y-%m-%d}",
                         "variants": [v["id"]], "strategy": v["strategy"], "price": _num(df["Close"].iloc[i]),
                         "why": explain(v["strategy"], p, df, index_df, i, cur)}
    signals = sorted(by_day.values(), key=lambda s: s["t"])
    trades = []
    for v in variants:
        for t in v["trades"]:
            if t["symbol"] == sym:
                trades.append({**t, "variant": v["id"]})
        for p in v["positions"]:
            if p["symbol"] == sym:
                trades.append({**p, "variant": v["id"], "open": True})
    out = {"symbol": sym, "ticker": _short(sym), "name": _name_only(sym), "market": market,
           "segment": md.segment_of.get(sym), "currency": cur, "bars": bars,
           "signals": signals, "trades": trades}
    if q is not None:
        out["intraday"] = [[int(ts.timestamp() * 1000), _num(r.Open), _num(r.High), _num(r.Low), _num(r.Close),
                            _num(r.Volume, 0)] for ts, r in zip(q.bars.index, q.bars.itertuples())]
        out["live"] = _live_info(sym, md, q)
    return out


def _live_summary(md, reg: dict, variants: list[dict], quotes: dict, now: pd.Timestamp) -> dict:
    """Plik live.json: stan rynków, wstępne sygnały z trwającej sesji, pozycje na niby wg bieżącej ceny."""
    from . import live
    from .strategies import in_universe
    markets = {}
    for m in sorted(set(md.market_of.values())):
        qs = [q for q in quotes.values() if q.market == m]
        markets[m] = {"open": live.session_open(m, now), "delay_min": live.DELAY_MIN.get(m, 0), "symbols": len(qs),
                      "last_time": _iso(max(q.last_time for q in qs)) if qs else None}
    prov = []
    for s in live.provisional_signals(md, V.active(reg), quotes, V.full_params, in_universe):
        cur = "zł" if s["market"] == "GPW" else "$"
        try:
            why = explain(s["strategy"], s["params"], s["df"], s["index_df"], s["i"], cur)
        except Exception:  # noqa: BLE001
            why = None
        prov.append({"symbol": s["symbol"], "name": display_name(s["symbol"]), "market": s["market"],
                     "strategy": s["strategy"], "strategy_name": STRATEGY_NAMES.get(s["strategy"]),
                     "variants": s["variants"], "price": _num(s["price"]), "stop": _num(s["stop"]),
                     "time": s["time"], "why": why})
    positions = []
    for v in variants:
        if v["role"] == "retired":
            continue
        for p in v["positions"]:
            q = quotes.get(p["symbol"])
            if q is None or q.today is None:
                continue
            price = float(q.today["Close"])
            low = float(q.today["Low"])
            status = "below" if low <= p["stop"] else "near" if price <= p["stop"] * 1.02 else "ok"
            positions.append({"variant": v["id"], "symbol": p["symbol"], "name": p["name"], "market": p["market"],
                              "entry_price": p["entry_price"], "stop": p["stop"], "price": _num(price),
                              "low": _num(low), "change_pct": _num((price / p["entry_price"] - 1) * 100, 2),
                              "status": status, "time": _iso(q.last_time)})
    return {"generated_utc": _iso(now), "markets": markets, "provisional": prov, "positions": positions}


def _changelog() -> list[dict]:
    path = STATE / "changelog.md"
    if not path.exists():
        return []
    out = []
    for m in re.finditer(r"^- \*\*(\d{4}-\d{2}-\d{2})\*\* – (.*?)(?=^- \*\*\d{4}-|\Z)", path.read_text(encoding="utf-8"),
                         re.M | re.S):
        out.append({"date": m.group(1), "text": m.group(2).strip()})
    return list(reversed(out))


def _reports(kind: str) -> list[dict]:
    folder = REPORTS / kind
    if not folder.exists():
        return []
    return [{"date": p.stem, "text": p.read_text(encoding="utf-8")}
            for p in sorted(folder.glob("*.md"), reverse=True)]


def export(out_dir: Path, live: bool = False) -> dict:
    out_dir = Path(out_dir)
    md = load_market_data(now=pd.Timestamp.now(tz="UTC"))
    reg = V.load()
    variants = _variants(reg, md)
    signals = _signals(reg, md)
    risk = load_config("risk.yaml")
    vix = None
    if md.vix is not None and len(md.vix) > 6:
        vix = {"value": _num(md.vix.iloc[-1], 2), "week_change_pct": _num((md.vix.iloc[-1] / md.vix.iloc[-6] - 1) * 100, 1),
               "date": f"{md.vix.index[-1]:%Y-%m-%d}"}
    meta = {
        "generated_utc": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data": {m: f"{md.market_last(m):%Y-%m-%d}" for m in sorted(set(md.market_of.values()))},
        "lagging": {m: f"{d:%Y-%m-%d}" for m, d in md.lagging.items()},
        "vix": vix, "risk": risk,
        "strategies": {k: {"name": STRATEGY_NAMES.get(k, k), "description": s.description, "stop": s.stop_type,
                           "how": STRATEGY_HOW.get(k, [])}
                       for k, s in STRATEGIES.items()},
    }
    meta["breadth"] = breadth(md)
    meta["featured"] = load_config("featured.yaml")   # najlepiej sprawdzone strategie (na wierzch)
    syms = _chart_symbols(md, variants, signals)
    quotes = {}
    if live:
        from . import live as L
        # dane z sesji (5 i 30 min) tylko dla głównej bazy strategii i spółek z sygnałami/pozycjami;
        # reszta S&P 500 ma na wykresach notowania dzienne (pobieranie 500 spółek co 15 min trwałoby za długo)
        core = [x for x in syms if md.segment_of.get(x) != "SP500" or x in _active_syms(variants, signals)]
        raw = L.fetch_intraday(core)
        quotes = {s: L.build_quote(s, md.market_of[s], df) for s, df in raw.items() if s in md.market_of}
        raw30 = L.fetch_intraday(core, period="60d", interval="30m")
        _write(out_dir / "live.json", _live_summary(md, reg, variants, quotes, pd.Timestamp.now(tz="UTC")))
    index_list = []
    mk_items = []                                  # mapa rynku i skaner (bot/market.py)
    for sym in syms:
        f = _symbol_file(sym, md, reg, variants, quotes.get(sym))
        if live and sym in raw30:
            f["intraday30"] = [[int(ts.timestamp() * 1000), _num(r.Open), _num(r.High), _num(r.Low), _num(r.Close),
                                _num(r.Volume, 0)] for ts, r in zip(raw30[sym].index, raw30[sym].itertuples())]
        _write(out_dir / "symbols" / f"{sym}.json", f)
        lv = f.get("live")
        mk_items.append({"symbol": sym, "ticker": f["ticker"], "name": f["name"], "market": f["market"], "sp": f["market"] == "US",
                         "df": md.prices[sym], "live_price": lv["price"] if lv and lv["new_session"] else None})
        last = f["bars"][-1] if f["bars"] else None
        prev = f["bars"][-2] if len(f["bars"]) > 1 else None
        index_list.append({"symbol": sym, "ticker": f["ticker"], "name": f["name"], "market": f["market"],
                           "segment": f["segment"], "close": last[4] if last else None,
                           "change_pct": _num((last[4] / prev[4] - 1) * 100, 2) if last and prev and prev[4] else None,
                           "date": pd.Timestamp(last[0], unit="ms").strftime("%Y-%m-%d") if last else None,
                           "signals": len(f["signals"]), "live": f.get("live")})
    # same indeksy (tylko wykres, bez sygnałów strategii)
    try:
        from . import indices as IX
        idx_data = IX.load_all(fetch=live or not any(IX.read(k) is not None for k in IX.INDICES))
        if live and idx_data:
            isyms = [IX.INTRADAY[k] for k in idx_data if k in IX.INTRADAY]
            raw_i = L.fetch_intraday(isyms)
            raw_i30 = L.fetch_intraday(isyms, period="60d", interval="30m")
        else:
            raw_i, raw_i30 = {}, {}
        for iid, df in idx_data.items():
            _, _, mkt, _ = IX.INDICES[iid]
            name = IX.name_of(iid, df)
            ysym = IX.PROXY[iid][0] if "_proxy" in df.columns else IX.INTRADAY.get(iid)
            view = df[df.index >= df.index[-1] - pd.DateOffset(years=CHART_YEARS)]
            f = {"symbol": iid, "ticker": iid.removesuffix(".DE"), "name": name, "market": mkt, "segment": IX.segment(iid), "currency": {"US": "USD", "DE": "EUR"}.get(mkt) if iid in IX.SEGMENT else "zł" if "_proxy" in df.columns else "pkt",
                 "bars": [[int(ts.timestamp() * 1000), _num(r.Open), _num(r.High), _num(r.Low), _num(r.Close), _num(r.Volume, 0)]
                          for ts, r in zip(view.index, view.itertuples())], "signals": [], "trades": []}
            for key, src in (("intraday", raw_i), ("intraday30", raw_i30)):
                # śródsesyjne tylko, gdy pasują poziomem do dziennych (inaczej to inny instrument)
                if ysym in src and len(src[ysym]) and abs(float(src[ysym]["Close"].iloc[-1]) / float(view["Close"].iloc[-1]) - 1) < IX.MAX_DAY_MOVE:
                    f[key] = [[int(ts.timestamp() * 1000), _num(r.Open), _num(r.High), _num(r.Low), _num(r.Close), _num(r.Volume, 0)]
                              for ts, r in zip(src[ysym].index, src[ysym].itertuples())]
            _write(out_dir / "symbols" / f"{iid}.json", f)
            last, prev = f["bars"][-1], f["bars"][-2] if len(f["bars"]) > 1 else None
            newer = bool(f.get("intraday")) and f["intraday"][-1][0] > last[0] + 864e5
            lc = f["intraday"][-1][4] if newer else last[4]
            if iid in IX.SEGMENT:
                mk_items.append({"symbol": iid, "ticker": iid.removesuffix(".DE"), "name": name, "market": mkt, "df": df,
                                 "live_price": lc if newer else None})
            ref = last[4] if newer else (prev[4] if prev else None)
            index_list.insert(0, {"symbol": iid, "ticker": iid.removesuffix(".DE"), "name": name, "market": mkt, "segment": IX.segment(iid),
                                  "close": lc, "change_pct": _num((lc / ref - 1) * 100, 2) if ref else None,
                                  "date": pd.Timestamp(last[0], unit="ms").strftime("%Y-%m-%d"), "signals": 0, "live": None})
    except Exception as e:  # noqa: BLE001 – indeksy nie mogą zatrzymać reszty aplikacji
        import logging
        logging.getLogger(__name__).warning("indeksy: %s", e)
    _write(out_dir / "meta.json", meta)
    _write(out_dir / "variants.json", variants)
    _write(out_dir / "signals.json", signals)
    try:
        from . import indices as IX
        for r in index_list:                       # filtr „Nasdaq 100” w Wykresach obejmuje też spółki z S&P 500
            if r.get("market") == "US" and r.get("ticker") in IX.NDX_ALL:
                r["ndx"] = True
    except Exception:  # noqa: BLE001
        pass
    _write(out_dir / "symbols.json", index_list)
    try:
        from . import fundamentals, market
        for it in mk_items:
            it["ndx"] = it["market"] == "US" and it["ticker"] in IX.NDX_ALL
        _write(out_dir / "market.json", market.rows(mk_items, fundamentals.fresh()))
    except Exception as e:  # noqa: BLE001 – mapa rynku nie może zatrzymać reszty aplikacji
        import logging
        logging.getLogger(__name__).warning("mapa rynku: %s", e)
    from . import puzzles as P
    pz_index, pz = P.export_files(md.prices, {s: _name_only(s) for s in md.prices}, md.market_of)
    _write(out_dir / "puzzles" / "index.json", pz_index)
    for p in pz:
        _write(out_dir / "puzzles" / f"{p['id']}.json", p)
    from . import cfd as CFD
    try:
        cfd_out = CFD.export(fresh=None if live else CFD._clean(None), md=md)
        for m in cfd_out["markets"]:
            arch = m.pop("_sessions", None) or []
            m["archive"] = [a["date"] for a in arch]
            if arch:
                _write(out_dir / "sessions" / f"{m['id']}.json", arch)
            jr = m.pop("_journal", None)
            if jr:
                _write(out_dir / "journal" / f"{m['id']}.json", jr)
            rep = m.pop("_replay", None)
            if rep and rep["sessions"]:
                _write(out_dir / "replay" / f"{m['id']}.json", rep)
        _write(out_dir / "cfd.json", cfd_out)
        for m in cfd_out["markets"] if live else []:            # świece 1-min do wykresu Na żywo
            with CFD.use(m["id"]):
                m1 = CFD.fetch_minutes()
            if m1:
                _write(out_dir / "m1" / f"{m['id']}.json", m1)
    except Exception as e:  # noqa: BLE001 – laboratorium CFD nie może zatrzymać reszty aplikacji
        import logging
        logging.getLogger(__name__).warning("CFD: %s", e)
    from . import ai
    ai.export(out_dir)
    from . import earnings
    _write(out_dir / "earnings.json", earnings.export())
    from . import analysis as AN
    an = AN.build(md.prices, {s: _name_only(s) for s in md.prices}, md.market_of, set(syms))
    _write(out_dir / "analysis" / "index.json", an["index"])
    for k, f in an["files"].items():
        _write(out_dir / "analysis" / f"{k}.json", f)
    fc = _read_csv(STATE / "forecasts.csv")
    _write(out_dir / "history.json", {
        "changelog": _changelog(), "daily": _reports("daily"), "weekly": _reports("weekly"),
        "latest": (REPORTS / "latest.md").read_text(encoding="utf-8") if (REPORTS / "latest.md").exists() else "",
        "forecasts": fc.to_dict("records") if len(fc) else [],
    })
    return {"symbols": len(syms), "variants": len(variants), "signals": len(signals), "live_quotes": len(quotes),
            "puzzles": len(pz)}
