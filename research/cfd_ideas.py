"""Badanie 4 pomysłów na strategie CFD (20.12.2026) – skrypt jednorazowy, nie część bota.

Wszystko w % wartości pozycji (1× nominał), po kosztach XTB (połowa spreadu + poślizg na wejściu i wyjściu,
w pierwszych 15 min podwójnie). Dzięki temu strategie z różnym stopem są porównywalne.

Uruchom: python research/cfd_ideas.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot import cfd as C  # noqa: E402

NOISE_DAYS = 14


def third_friday(d: pd.Timestamp) -> bool:
    return d.weekday() == 4 and 15 <= d.day <= 21


# Posiedzenia Fed (dzień decyzji) – z kalendarzy Fed na 2024–2026.
FOMC = {"2024-01-31", "2024-03-20", "2024-05-01", "2024-06-12", "2024-07-31", "2024-09-18", "2024-11-07", "2024-12-18",
        "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10",
        "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09"}


def sessions(df: pd.DataFrame, tz: str, open_hm, close_hm, bar_min: int):
    """Lista (data, dzień) pełnych sesji; indeks dnia: minuty od otwarcia."""
    loc = df.tz_convert(tz)
    o = open_hm[0] * 60 + open_hm[1]
    sess = (close_hm[0] * 60 + close_hm[1]) - o
    mins = loc.index.hour * 60 + loc.index.minute - o
    loc = loc[(mins >= 0) & (mins < sess)].copy()
    loc["off"] = (loc.index.hour * 60 + loc.index.minute - o)
    out = []
    for d, day in loc.groupby(loc.index.date):
        if day["off"].iloc[-1] >= sess - bar_min and len(day) >= 0.85 * sess / bar_min:
            out.append((pd.Timestamp(d), day))
    return out, sess


def run(df, mk, bar_min, check_every):
    days, sess = sessions(df, mk.tz, mk.open, mk.close, bar_min)
    cost_pts = mk.spread / 2 + mk.slip

    def cost(off):
        return cost_pts * (C.OPEN_COST_MULT if off < C.OPEN_COST_MIN else 1)

    res = {k: [] for k in ("noise", "noise_vol", "vwap", "fade", "noise_filt")}
    prev_close, prev_days, rets = None, [], []
    for d, day in days:
        o = day["Open"].to_numpy(); h = day["High"].to_numpy(); lo = day["Low"].to_numpy(); c = day["Close"].to_numpy()
        offs = day["off"].to_numpy()
        n = len(day)
        vwap = ((day["High"] + day["Low"] + day["Close"]) / 3).expanding().mean().to_numpy()
        if prev_close is not None and len(prev_days) >= NOISE_DAYS:
            acc = {}
            for pd_ in prev_days[-NOISE_DAYS:]:
                for k, cl in zip(pd_["off"].to_numpy(), pd_["Close"].to_numpy()):
                    acc.setdefault(k, []).append(abs(cl / pd_["Open"].iloc[0] - 1))
            sig = {k: float(np.mean(v)) for k, v in acc.items() if len(v) >= NOISE_DAYS // 2}
            up, dn = max(o[0], prev_close), min(o[0], prev_close)
            vol = float(np.std(rets[-NOISE_DAYS:])) if len(rets) >= NOISE_DAYS else None
            med_vol = float(np.median([np.std(rets[i - NOISE_DAYS:i]) for i in range(NOISE_DAYS, len(rets) + 1)])) if len(rets) >= NOISE_DAYS else None

            # 1) wyjście z szumu (jak w bocie), wynik dnia w % nominału
            pnl, pos, entry, e_off = 0.0, 0, 0.0, 0
            for j in range(n):
                k = offs[j]
                if k < check_every - bar_min or (k + bar_min) % check_every or j + 1 >= n or k not in sig:
                    continue
                upper, lower = up * (1 + sig[k]), dn * (1 - sig[k])
                if pos:
                    line = max(upper, vwap[j]) if pos > 0 else min(lower, vwap[j])
                    if (pos > 0 and c[j] < line) or (pos < 0 and c[j] > line):
                        pnl += (pos * (o[j + 1] - entry) - cost(e_off) - cost(offs[j + 1])) / entry; pos = 0
                if not pos and (c[j] > upper or c[j] < lower):
                    pos = 1 if c[j] > upper else -1; entry = o[j + 1]; e_off = offs[j + 1]
            if pos:
                pnl += (pos * (c[-1] - entry) - cost(e_off) - cost(offs[-1])) / entry
            res["noise"].append((d, pnl))
            # 2) to samo, mniejsza pozycja w nerwowe dni (zmienność 14 dni ponad medianę → pozycja × mediana/zmienność)
            w = min(1.0, med_vol / vol) if vol and med_vol else 1.0
            res["noise_vol"].append((d, pnl * w))
            # 4) filtr dnia: bez posiedzeń Fed i trzecich piątków (wygasanie opcji)
            skip = f"{d:%Y-%m-%d}" in FOMC or third_friday(d)
            res["noise_filt"].append((d, 0.0 if skip else pnl))

            # 3) powrót po skrajnym ruchu w pierwszej godzinie, tylko w spokojne dni
            i60 = next((j for j in range(n) if offs[j] == 60 - bar_min), None)
            fp = 0.0
            if i60 is not None and i60 + 1 < n and (60 - bar_min) in sig and vol and med_vol and vol <= med_vol:
                mv = c[i60] / o[0] - 1
                if abs(mv) > 2 * sig[60 - bar_min]:
                    dd = -1 if mv > 0 else 1
                    ent = o[i60 + 1]; stop = ent - dd * abs(mv) * o[0] * 0.5
                    ex, ex_off = c[-1], offs[-1]
                    lim = next((j for j in range(n) if offs[j] >= 180 - bar_min), n - 1)
                    for j in range(i60 + 1, lim + 1):
                        if (dd > 0 and lo[j] <= stop) or (dd < 0 and h[j] >= stop):
                            ex, ex_off = stop, offs[j]; break
                        if (dd > 0 and h[j] >= vwap[j]) or (dd < 0 and lo[j] <= vwap[j]):
                            ex, ex_off = vwap[j], offs[j]; break
                        ex, ex_off = c[j], offs[j]
                    fp = (dd * (ex - ent) - cost(offs[i60 + 1]) - cost(ex_off)) / ent
                    res["fade"].append((d, fp))

        # 5) trend z VWAP: po stronie średniej ceny dnia, zmiana przy przecięciu (decyzja na zamknięciu świecy)
        vp, pos, entry, e_off = 0.0, 0, 0.0, 0
        for j in range(n - 1):
            want = 1 if c[j] > vwap[j] else -1
            if offs[j] < 30 - bar_min:          # pierwsze 30 min bez pozycji (VWAP jeszcze niestabilny)
                continue
            if want != pos:
                if pos:
                    vp += (pos * (o[j + 1] - entry) - cost(e_off) - cost(offs[j + 1])) / entry
                pos, entry, e_off = want, o[j + 1], offs[j + 1]
        if pos:
            vp += (pos * (c[-1] - entry) - cost(e_off) - cost(offs[-1])) / entry
        res["vwap"].append((d, vp))

        rets.append(c[-1] / prev_close - 1 if prev_close else 0.0)
        prev_close = float(c[-1]); prev_days.append(day)
    return res


def stats(xs):
    if not xs:
        return "brak zagrań"
    r = np.array([x[1] for x in xs]) * 1e4      # punkty bazowe
    nz = r[r != 0]
    eq = np.cumsum(r); dd = float((np.maximum.accumulate(eq) - eq).max())
    t = r.mean() / (r.std(ddof=1) / np.sqrt(len(r))) if len(r) > 2 and r.std() else 0
    return (f"dni {len(r):4d} · z pozycją {len(nz):4d} · średnio {r.mean():+6.1f} bp/dzień · razem {r.sum():+7.0f} bp"
            f" · Sharpe {r.mean() / r.std() * np.sqrt(252) if r.std() else 0:+5.2f} · t={t:+5.2f} · max spadek {dd:5.0f} bp")


def main():
    root = Path(__file__).resolve().parent
    for mid in ("US100", "US30", "W20"):
        mk = C.MARKETS[mid]
        with C.use(mid):
            d5 = C.load_archive()
        print(f"\n=== {mk.name} – świece 5 min ({d5.index[0]:%d.%m}–{d5.index[-1]:%d.%m.%Y}), decyzje co 30 min ===")
        for k, v in run(d5, mk, 5, 30).items():
            print(f"  {k:10s} {stats(v)}")
        f = root / {"US100": "NDX_1h.csv", "US30": "DJI_1h.csv", "W20": "WIG20_WA_1h.csv"}[mid]
        if f.exists():
            h1 = pd.read_csv(f, index_col=0, skiprows=[1, 2])
            h1.index = pd.to_datetime(h1.index, utc=True)
            h1 = h1[["Open", "High", "Low", "Close"]].dropna()
            if len(h1) > 500:
                print(f"--- {mk.name} – świece 1h ({h1.index[0]:%d.%m.%Y}–{h1.index[-1]:%d.%m.%Y}), decyzje co godzinę ---")
                for k, v in run(h1, mk, 60, 60).items():
                    print(f"  {k:10s} {stats(v)}")


if __name__ == "__main__":
    main()
