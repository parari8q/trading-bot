"""„Prawie sygnały” – spółki najbliższe spełnienia warunków – z prawdopodobieństwami z historii.

Dla każdej sytuacji liczymy na podstawie 12 lat danych:
1. szansę, że sygnał pojawi się w ciągu 5 sesji (podobne sytuacje: ta sama strategia,
   ten sam rynek, podobna odległość od sygnału),
2. jak kończyły się transakcje po takich sygnałach przy naszych zasadach (limit, stop,
   wyjście, koszty) – w tym samym rynku i podobnym stanie VIX.

Każda prognoza jest zapisywana w state/forecasts.csv i później rozliczana (kalibracja),
żeby było widać, ile te procenty są warte. To informacja, nie sygnał – nie trafia do portfeli.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from . import indicators as ind
from .data import ROOT, MarketData, display_name
from .strategies import STRATEGIES, _market_ok, in_universe, vix_ok

FORECASTS = ROOT / "state" / "forecasts.csv"
HORIZON = 5          # sesji na pojawienie się sygnału
MIN_SAMPLES = 30


def _features(md: MarketData, strategy: str, p: dict) -> dict[str, pd.DataFrame]:
    """Cechy potrzebne do odległości od sygnału, dla każdej spółki."""
    s = STRATEGIES[strategy]
    out = {}
    for sym, df in md.prices.items():
        m = md.market_of[sym]
        if not in_universe(md, sym, p) or m not in md.index:
            continue
        f = s.prepare(df, md.index[m], p)
        frozen = ind.pinned(df)
        f["entry"] = f["entry"] & vix_ok(md.vix, f.index, p) & ~frozen
        c = df["Close"]
        if strategy == "A_reversal":
            n = int(p["lookback"])
            vol = c.pct_change().rolling(60, min_periods=30).std()
            trend = c > ind.sma(c, int(p["trend_len"]))
            ok = trend & (f["z"] > -float(p["z_entry"]))
            if p.get("market_filter"):
                ok &= _market_ok(md.index[m], df.index)
            ok &= vix_ok(md.vix, df.index, p)
            # dodatkowy spadek względem indeksu potrzebny do sygnału (w %)
            f["need"] = ((f["z"] + float(p["z_entry"])) * vol * np.sqrt(n)).where(ok)
            f["what"] = "spadku względem indeksu"
        else:
            n = int(p["lookback"])
            high_incl = df["High"].rolling(n, min_periods=n).max()
            ok = (c > ind.sma(c, 200)) & (ind.mad_ratio(c) >= float(p["mad_min"])) & (c <= high_incl)
            if p.get("market_filter"):
                ok &= _market_ok(md.index[m], df.index)
            ok &= vix_ok(md.vix, df.index, p)
            f["need"] = (high_incl / c - 1).where(ok)
            f["what"] = "wzrostu do rocznego szczytu"
        f["need"] = f["need"].where(~frozen)
        fut = pd.concat([f["entry"].shift(-k) for k in range(1, HORIZON + 1)], axis=1)
        f["signal_next"] = fut.any(axis=1).where(fut.notna().all(axis=1))
        f = f.join(df[["Open", "High", "Low", "Close"]])
        out[sym] = f
    return out


def _simulate_signal(f: pd.DataFrame, i: int, p: dict, costs: dict, market: str, trailing: bool) -> dict | None:
    """Wynik pojedynczej transakcji po sygnale z wiersza i (bez ograniczeń portfela)."""
    o, h, l, c = (f[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
    atr, ex = f["atr"].to_numpy(), f["exit"].to_numpy()
    j = i + 1
    if j >= len(f) or not np.isfinite(atr[i]):
        return None
    limit = c[i]
    buf = costs.get("limit_fill_buffer", 0.0)
    if costs.get("entry_order", "market") == "limit":
        if o[j] <= limit:
            base = o[j]
        elif l[j] <= limit * (1 - buf):
            base = limit
        else:
            return {"filled": False}
    else:
        base = o[j]
    stop = base - float(p["stop_atr"]) * atr[i]
    if stop <= 0:
        return None
    slip = costs["slippage_pct"][market]
    fee = costs["fx_fee_pct"] if market == "US" else 0.0
    exit_px, pending, days = None, None, 0
    for k in range(j, len(f)):
        if k > j:
            if pending:
                exit_px = o[k]
                break
            if l[k] <= stop:
                exit_px = min(o[k], stop)
                break
        elif l[k] <= stop:
            exit_px = stop
            break
        days += 1
        if trailing and np.isfinite(atr[k]):
            stop = max(stop, c[k] - float(p["trail_atr"]) * atr[k])
        if bool(ex[k]) and days >= 1:
            pending = "signal"
        elif days >= int(p["max_days"]):
            pending = "time"
    if exit_px is None:
        return None  # transakcja jeszcze trwa
    buy = base * (1 + slip) * (1 + fee)
    sell = exit_px * (1 - slip) * (1 - fee)
    pnl = sell / buy - 1
    risk_pct = (base - (base - float(p["stop_atr"]) * atr[i])) / base
    return {"filled": True, "pnl_pct": pnl, "r": pnl / risk_pct if risk_pct > 0 else 0.0}


def signal_outcomes(md: MarketData, strategy: str, p: dict, costs: dict, feats=None) -> pd.DataFrame:
    feats = feats or _features(md, strategy, p)
    trailing = STRATEGIES[strategy].stop_type == "trailing"
    rows = []
    vix = md.vix.reindex(md.vix.index.union(md.usdpln.index)).ffill() if md.vix is not None else None
    for sym, f in feats.items():
        m = md.market_of[sym]
        idx = np.flatnonzero(f["entry"].to_numpy())
        last_i = -10
        for i in idx:
            if i - last_i <= 1:  # kolejne dni tego samego sygnału liczymy raz
                last_i = i
                continue
            last_i = i
            res = _simulate_signal(f, i, p, costs, m, trailing)
            if res is None or not res.get("filled"):
                continue
            d = f.index[i]
            v = float(vix.asof(d)) if vix is not None and not vix.empty else np.nan
            rows.append({"symbol": sym, "market": m, "date": d, "vix": v, **res})
    return pd.DataFrame(rows)


@dataclass
class Scenario:
    symbol: str
    market: str
    strategy: str
    need: float
    what: str
    p_signal: float | None
    n_signal: int
    p_win: float | None
    avg_pnl: float | None
    n_win: int
    calm: bool
    asof: pd.Timestamp | None = None   # sesja, z której pochodzą dane tej spółki (data prognozy)


def near_misses(md: MarketData, reg_champions: list[dict], costs: dict, top: int = 3,
                exclude: set[str] | None = None, max_need: float = 0.05,
                max_price_gpw: float | None = None) -> list[Scenario]:
    exclude = exclude or set()
    last = md.last_date
    vix_now = float(md.vix.iloc[-1]) if md.vix is not None and len(md.vix) else None
    calm_now = vix_now is None or vix_now < 20
    cands: list[Scenario] = []
    for champ in reg_champions:
        strategy = champ["strategy"]
        p = STRATEGIES[strategy].params(champ["params"])
        feats = _features(md, strategy, p)
        hist = pd.concat([f[["need", "signal_next"]].assign(market=md.market_of[s]) for s, f in feats.items()])
        hist = hist.dropna()
        outcomes = signal_outcomes(md, strategy, p, costs, feats)
        for sym, f in feats.items():
            if sym in exclude or f.index[-1] != md.prices[sym].index[-1] or f.index[-1] < last - pd.Timedelta(days=4):
                continue
            m_last = md.market_last(md.market_of[sym])
            if m_last is not None and f.index[-1] < m_last:
                continue  # brak świeżych notowań tej spółki (np. zawieszony obrót) – „Kontrola danych” też ją pomija
            need = f["need"].iloc[-1]
            if not np.isfinite(need) or need <= 0 or need > max_need or bool(f["entry"].iloc[-1]):
                continue
            m = md.market_of[sym]
            if m == "GPW" and max_price_gpw and float(f["Close"].iloc[-1]) > max_price_gpw:
                continue  # 1 akcja droższa niż dopuszczalna pozycja – i tak nie do kupienia
            sim = hist[(hist.market == m) & (hist.need.between(need * 0.75, need * 1.25))]
            p_sig = float(sim.signal_next.mean()) if len(sim) >= MIN_SAMPLES else None
            out = outcomes[outcomes.market == m] if len(outcomes) else outcomes
            if len(out) and vix_now is not None:
                out = out[(out.vix < 20) == calm_now]
            p_win = float((out.pnl_pct > 0).mean()) if len(out) >= MIN_SAMPLES else None
            avg = float(out.pnl_pct.mean()) if len(out) >= MIN_SAMPLES else None
            cands.append(Scenario(sym, m, strategy, float(need), f["what"].iloc[-1], p_sig, len(sim),
                                  p_win, avg, len(out), calm_now, f.index[-1]))
    cands.sort(key=lambda s: (-(s.p_signal or 0), s.need))
    return cands[:top]


def format_lines(scen: list[Scenario]) -> list[str]:
    if not scen:
        return []
    names = {"A_reversal": "A – odbicie", "B_breakout": "B – wybicie"}
    out = ["🔍 Prawie sygnały (tylko informacyjnie, prawdopodobieństwa z 12 lat historii):"]
    for s in scen:
        sig = f"szansa na sygnał w {HORIZON} sesji: {s.p_signal:.0%} ({s.n_signal} podobnych)" if s.p_signal is not None \
            else "szansa na sygnał: za mało danych"
        regime = "spokojny rynek" if s.calm else "nerwowy rynek"
        win = (f"gdy sygnał był ({regime}): {s.p_win:.0%} zyskownych, śr. {s.avg_pnl:+.1%} na transakcji (n={s.n_win})"
               if s.p_win is not None else "wynik po sygnale: za mało danych")
        out.append(f"  • {display_name(s.symbol)}, strategia {names[s.strategy]}: brakuje ok. {s.need:.1%} {s.what}")
        out.append(f"     {sig}; {win}")
    return out


def log_forecasts(scen: list[Scenario], date: pd.Timestamp, path: Path = FORECASTS) -> None:
    """Zapisuje prognozy z datą sesji, z której pochodzą dane spółki (`Scenario.asof`).

    Wcześniej datą była najnowsza sesja dowolnego rynku. Gdy Yahoo nie opublikował jeszcze
    sesji GPW, a USA już tak (np. 28.11.2026), prognoza z danych GPW z 26.11 trafiała do
    pliku drugi raz z datą 27.11 i była rozliczana na przesuniętym o sesję oknie.
    """
    if not scen:
        return
    rows = pd.DataFrame([{
        "date": (s.asof if s.asof is not None else date).date(), "symbol": s.symbol, "strategy": s.strategy,
        "need": round(s.need, 5),
        "p_signal": None if s.p_signal is None else round(s.p_signal, 4),
        "p_win": None if s.p_win is None else round(s.p_win, 4),
    } for s in scen])
    if path.exists():
        old = pd.read_csv(path)
        done = set(zip(old["date"].astype(str), old["symbol"], old["strategy"]))
        rows = rows[[(str(d), sy, st) not in done for d, sy, st in zip(rows["date"], rows["symbol"], rows["strategy"])]]
        if rows.empty:
            return  # prognozy z danych tej sesji już zapisane
    path.parent.mkdir(parents=True, exist_ok=True)
    rows.to_csv(path, mode="a", header=not path.exists(), index=False)


def _drop_repeats(fc: pd.DataFrame) -> pd.DataFrame:
    """Usuwa prognozy-powtórki: ta sama spółka i strategia z identyczną odległością od sygnału
    i szansą jak w poprzednim wpisie tej spółki oznacza, że dane się nie zmieniły (rynek bez nowej
    sesji albo zamrożone notowania) – to ta sama prognoza zapisana drugi raz pod nowszą datą."""
    fc = fc.sort_values("date")
    key = ["need", "p_signal"]
    prev = fc.groupby(["symbol", "strategy"])[key].shift(1)
    rep = (fc[key] == prev).all(axis=1)
    return fc[~rep]


def calibration(md: MarketData, reg_champions: list[dict], costs: dict, path: Path = FORECASTS) -> list[str]:
    """Rozliczenie prognoz: czy sygnały pojawiały się tak często, jak zapowiadano."""
    if not path.exists():
        return []
    fc = pd.read_csv(path, parse_dates=["date"]).dropna(subset=["p_signal"])
    if fc.empty:
        return []
    fc = _drop_repeats(fc)
    params = {c["strategy"]: STRATEGIES[c["strategy"]].params(c["params"]) for c in reg_champions}
    feats = {st: _features(md, st, p) for st, p in params.items()}
    hits = []
    for _, r in fc.iterrows():
        f = feats.get(r.strategy, {}).get(r.symbol)
        if f is None or r.date not in f.index:
            continue
        i = f.index.get_loc(r.date)
        if i + HORIZON >= len(f):
            continue  # jeszcze nie minęło 5 sesji
        hits.append((r.p_signal, bool(f["entry"].iloc[i + 1:i + 1 + HORIZON].any())))
    if len(hits) < 5:
        return [f"Kalibracja prognoz: za mało rozliczonych prognoz ({len(hits)}), wnioski później."]
    h = pd.DataFrame(hits, columns=["p", "hit"])
    return [f"Kalibracja prognoz ({len(h)} rozliczonych): zapowiadana szansa na sygnał średnio {h.p.mean():.0%}, "
            f"faktycznie sygnał pojawił się w {h.hit.mean():.0%} przypadków."]
