"""Ślady instytucji: dni, w których duzi gracze muszą handlować (kalendarz + sprawdzenie na danych).

Nie kopiujemy algorytmów wykonawczych (VWAP/TWAP, HFT) – pokazujemy momenty wymuszonych przepływów:
  * przełom miesiąca (ostatni dzień + 3 pierwsze dni) – wpływy do funduszy, rebalancing
    (Ariel 1987; Lakonishok i Smidt 1988; McConnell i Xu 2008; Etula i in. 2020, RFS),
  * wygasanie opcji (trzeci piątek miesiąca) i tydzień wygasania (Stivers i Sun 2013),
  * „potrójne wygasanie” w marcu, czerwcu, wrześniu i grudniu (+ kwartalne zmiany składu indeksów).
Statystyka na dziennych notowaniach indeksów z naszych danych (S&P 500, WIG20) – bez wyboru „ładnych” okresów.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

TOM_BEFORE, TOM_AFTER = 1, 3

SOURCES = {
    "tom": "Lakonishok i Smidt (1988), Review of Financial Studies; McConnell i Xu (2008), Financial Analysts Journal – "
           "zwroty akcji skupiają się wokół przełomu miesiąca",
    "etula": "Etula, Rinne, Suominen i Vaittinen (2020), „Dash for Cash”, Review of Financial Studies – "
             "pod koniec miesiąca instytucje sprzedają, by mieć gotówkę na wypłaty, potem kupują",
    "opex": "Stivers i Sun (2013), „Returns and option activity over the option-expiration week”, "
            "Review of Asset Pricing Studies",
    "gamma": "Baltussen, Da, Lammers i Martens (2021), JFE – zabezpieczanie opcji przesuwa ceny pod koniec sesji",
}


def third_friday(year: int, month: int) -> pd.Timestamp:
    d = pd.Timestamp(year=year, month=month, day=15)
    return d + pd.Timedelta(days=(4 - d.weekday()) % 7)


def flags(index: pd.DatetimeIndex) -> pd.DataFrame:
    """Dla każdego dnia sesyjnego: przełom miesiąca, piątek wygasania, tydzień wygasania, potrójne wygasanie."""
    idx = pd.DatetimeIndex(index).normalize()
    s = pd.Series(range(len(idx)), index=idx)
    ym = idx.year * 12 + idx.month
    pos_in_month = s.groupby(ym).cumcount().to_numpy()
    from_end = s.groupby(ym).cumcount(ascending=False).to_numpy()
    tom = (pos_in_month < TOM_AFTER) | (from_end < TOM_BEFORE)
    tf = np.array([third_friday(d.year, d.month) for d in idx])
    # piątek wygasania: trzeci piątek albo ostatni dzień sesyjny przed nim (święto)
    opex_day = np.zeros(len(idx), bool)
    for key in sorted(set(zip(idx.year, idx.month))):
        f = third_friday(*key)
        cand = np.flatnonzero((idx <= f) & (idx.year == key[0]) & (idx.month == key[1]))
        if len(cand) and (f - idx[cand[-1]]).days <= 3:
            opex_day[cand[-1]] = True
    week = np.array([(tf[i] - d).days for i, d in enumerate(idx)])
    opex_week = (week >= 0) & (week <= 4)
    triple = opex_day & np.isin(idx.month, [3, 6, 9, 12])
    return pd.DataFrame({"tom": tom, "opex_day": opex_day, "opex_week": opex_week, "triple": triple}, index=index)


def _cmp(ret: pd.Series, mask: pd.Series) -> dict:
    a, b = ret[mask].dropna(), ret[~mask].dropna()
    if len(a) < 10 or len(b) < 10:
        return {"n": int(len(a))}
    t = (a.mean() - b.mean()) / math.sqrt(a.var(ddof=1) / len(a) + b.var(ddof=1) / len(b))
    return {"n": int(len(a)), "avg_pct": round(float(a.mean() * 100), 3), "other_pct": round(float(b.mean() * 100), 3),
            "up_pct": round(float((a > 0).mean() * 100), 1), "other_up_pct": round(float((b > 0).mean() * 100), 1),
            "abs_pct": round(float(a.abs().mean() * 100), 2), "other_abs_pct": round(float(b.abs().mean() * 100), 2),
            "t": round(float(t), 2)}


def stats(index_close: pd.Series) -> dict:
    ret = index_close.pct_change()
    f = flags(index_close.index)
    return {k: _cmp(ret, f[k]) for k in ("tom", "opex_day", "opex_week", "triple")} | {
        "from": f"{index_close.index[1]:%Y-%m-%d}", "to": f"{index_close.index[-1]:%Y-%m-%d}"}


def calendar(today: pd.Timestamp, days: int = 45) -> dict:
    """Dzisiejsze oznaczenia i najbliższe dni przepływów (dni robocze pon–pt, bez kalendarza świąt)."""
    today = pd.Timestamp(today).normalize().tz_localize(None)
    rng = pd.bdate_range(today - pd.Timedelta(days=40), today + pd.Timedelta(days=days))
    f = flags(rng)
    now = f.loc[today] if today in f.index else None
    upcoming = []
    for d, r in f[f.index > today].iterrows():
        if r["triple"]:
            upcoming.append({"date": f"{d:%Y-%m-%d}", "kind": "triple"})
        elif r["opex_day"]:
            upcoming.append({"date": f"{d:%Y-%m-%d}", "kind": "opex_day"})
        if r["tom"] and (not upcoming or upcoming[-1]["kind"] != "tom" or
                         (d - pd.Timestamp(upcoming[-1]["date"])).days > 7):
            upcoming.append({"date": f"{d:%Y-%m-%d}", "kind": "tom"})
    return {"today": {k: bool(now[k]) for k in now.index} if now is not None else {},
            "upcoming": upcoming[:6]}


def export(md, now: pd.Timestamp) -> dict:
    out = {"markets": {}, "calendar": calendar(now.tz_convert("America/New_York")), "sources": list(SOURCES.values())}
    for m, name in (("US", "S&P 500"), ("GPW", "WIG20")):
        idx = md.index.get(m)
        if idx is not None and len(idx) > 300:
            out["markets"][m] = {"name": name, **stats(idx["Close"])}
    return out
