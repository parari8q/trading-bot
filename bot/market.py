"""Mapa rynku i skaner spółek (plik market.json dla aplikacji) – tylko podgląd, bez wpływu na strategie i portfele.

Wszystko liczone z notowań dziennych (plus bieżąca cena z sesji, gdy ją mamy). Branże: config/sectors.yaml,
C/Z, dywidenda i wartość firmy: state/fundamentals.json (bot/fundamentals.py).
"""
from __future__ import annotations

import pandas as pd

from . import indicators as ind
from .data import load_config

YEAR = 252
STALE_DAYS = 7          # spółka bez notowań od tygodnia (zawieszona, wycofana) nie trafia na mapę


def sectors() -> dict[str, str]:
    return {s: name for name, syms in (load_config("sectors.yaml") or {}).items() for s in syms}


def metrics(df: pd.DataFrame, live_price: float | None = None) -> dict | None:
    """Zmiany i wskaźniki spółki. `live_price` = bieżąca cena z sesji, której nie ma jeszcze w notowaniach dziennych."""
    df = df[df["Close"] > 0]
    if len(df) < 2:
        return None
    c = df["Close"]
    if live_price:
        c = pd.concat([c, pd.Series([float(live_price)], index=[c.index[-1] + pd.Timedelta(days=1)])])
    p = float(c.iloc[-1])

    def ch(n):
        return round((p / float(c.iloc[-1 - n]) - 1) * 100, 2) if len(c) > n else None

    out = {"p": round(p, 4), "d1": ch(1), "w1": ch(5), "m1": ch(21)}
    if len(c) >= 200:
        ema = float(c.ewm(span=200, adjust=False).mean().iloc[-1])
        out["ema"] = round((p / ema - 1) * 100, 1)
    if len(df) >= YEAR:
        hi = max(float(df["High"].iloc[-YEAR:].max()), p)
        lo = min(float(df["Low"].iloc[-YEAR:].min()), p)
        out["hi"], out["lo"] = round((p / hi - 1) * 100, 1), round((p / lo - 1) * 100, 1)
    if len(c) > 30:
        out["rsi"] = round(float(ind.rsi(c, 14).iloc[-1]), 0)
    vol = df["Volume"].fillna(0)
    if len(vol) > 21:
        avg = float(vol.iloc[-21:-1].mean())            # ostatnia zamknięta sesja wobec 20 poprzednich
        if avg > 0:
            out["vol"] = round(float(vol.iloc[-1]) / avg, 1)
        out["to"] = round(float((df["Close"] * vol).iloc[-20:].mean()))
    return out


def rows(items: list[dict], fund: dict[str, dict] | None = None) -> list[dict]:
    """items: {symbol, ticker, name, market, ndx, sp, df, live_price} → wiersze market.json."""
    sec, fund = sectors(), fund or {}
    last = {}
    for it in items:
        d = it["df"].index[-1]
        last[it["market"]] = max(last.get(it["market"], d), d)
    out = []
    for it in items:
        if (last[it["market"]] - it["df"].index[-1]).days > STALE_DAYS:
            continue
        m = metrics(it["df"], it.get("live_price"))
        if not m:
            continue
        r = {"s": it["symbol"], "t": it["ticker"], "n": it["name"], "m": it["market"],
             "sec": sec.get(it["symbol"], "Inne"), **m}
        if it.get("ndx"):
            r["ndx"] = 1
        if it.get("sp"):
            r["sp"] = 1
        f = fund.get(it["symbol"])
        if f and f.get("px"):
            k = m["p"] / f["px"]                       # C/Z i wartość firmy przeliczone na dzisiejszy kurs
            if 0.2 < k < 5:                            # większy skok = split albo błąd danych – nie zgadujemy
                if f.get("pe"):
                    r["pe"] = round(f["pe"] * k, 1)
                elif f.get("loss"):
                    r["loss"] = 1
                if f.get("div") is not None:
                    r["dy"] = round(f["div"] / m["p"] * 100, 1)
                if f.get("cap"):
                    r["cap"] = round(f["cap"] * k)
        out.append(r)
    return out
