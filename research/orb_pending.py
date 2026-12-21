"""Wybicie z zakresu otwarcia jako zlecenia oczekujące (buy stop nad szczytem, sell stop pod dołkiem),
SL po drugiej stronie zakresu, TP 2R, zlecenia ważne do `valid` min po otwarciu, zamknięcie na koniec sesji.
Porównanie z wersją bota (wejście po zamknięciu świecy poza zakresem). Wynik w R po kosztach XTB.
Uruchom: python research/orb_pending.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot import cfd as C  # noqa: E402
from cfd_ideas import sessions  # noqa: E402


def sim(df, mk, bar_min, rng_min, valid, tr=2.0):
    days, sess = sessions(df, mk.tz, mk.open, mk.close, bar_min)
    cpt = mk.spread / 2 + mk.slip
    pend, bot = [], []
    for d, day in days:
        o = day["Open"].to_numpy(); h = day["High"].to_numpy(); lo = day["Low"].to_numpy(); c = day["Close"].to_numpy()
        offs = day["off"].to_numpy(); n = len(day)
        k = int(np.sum(offs < rng_min))
        if k < 1 or k >= n:
            continue
        hi, low = h[:k].max(), lo[:k].min()
        sd = max(hi - low, 0.0005 * hi)
        lim = max(j for j in range(n) if offs[j] < valid)

        def walk(dd, i, entry, first_bar_checked):
            stop, tgt = entry - dd * sd, entry + dd * sd * tr
            for j in range(i, n):
                if j == i and not first_bar_checked:
                    # w świecy wejścia nie wiemy, co było pierwsze – zakładamy gorzej: stop, jeśli też dotknięty
                    pass
                if (dd > 0 and lo[j] <= stop) or (dd < 0 and h[j] >= stop):
                    return (-sd - 2 * cpt) / sd
                if (dd > 0 and h[j] >= tgt) or (dd < 0 and lo[j] <= tgt):
                    return (tr * sd - 2 * cpt) / sd
            return (dd * (c[-1] - entry) - 2 * cpt) / sd

        # zlecenia oczekujące: obie strony, każda niezależnie (bez OCO w XTB)
        day_r = 0.0
        for dd, lvl in ((1, hi), (-1, low)):
            for j in range(k, lim + 1):
                if (dd > 0 and h[j] > lvl) or (dd < 0 and lo[j] < lvl):
                    entry = max(lvl, o[j]) if dd > 0 else min(lvl, o[j])     # luka przez poziom – wejście po otwarciu świecy
                    day_r += walk(dd, j, entry, False)
                    break
        pend.append(day_r)
        # wersja bota: zamknięcie świecy poza zakresem, wejście na otwarciu następnej
        br = 0.0
        for j in range(k, lim + 1):
            if c[j] > hi or c[j] < low:
                dd = 1 if c[j] > hi else -1
                if j + 1 < n:
                    br = walk(dd, j + 1, o[j + 1], True)
                break
        bot.append(br)
    return np.array(pend), np.array(bot)


def st(r):
    nz = r[r != 0]
    t = r.mean() / (r.std(ddof=1) / np.sqrt(len(r))) if len(r) > 2 and r.std() else 0
    return f"dni {len(r):4d} z zagraniem {len(nz):4d} · średnio {r.mean():+.3f} R/dzień · razem {r.sum():+6.1f} R · t={t:+.2f}"


root = Path(__file__).resolve().parent
for mid, f in (("US100", "NDX_1h.csv"), ("US30", "DJI_1h.csv"), ("W20", "WIG20_WA_1h.csv")):
    mk = C.MARKETS[mid]
    with C.use(mid):
        d5 = C.load_archive()
    p, b = sim(d5, mk, 5, 30, 150)
    print(f"{mk.name} 5 min, zakres 30 min | oczekujące: {st(p)}\n{'':>27}| bot:         {st(b)}")
    h1 = pd.read_csv(root / f, index_col=0, skiprows=[1, 2]); h1.index = pd.to_datetime(h1.index, utc=True)
    h1 = h1[["Open", "High", "Low", "Close"]].dropna()
    p, b = sim(h1, mk, 60, 60, 180)
    print(f"{mk.name} 1h, zakres 60 min   | oczekujące: {st(p)}\n{'':>27}| bot:         {st(b)}")
