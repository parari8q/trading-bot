"""Zlecenia oczekujące ustawiane przed sesją: buy stop nad wczorajszym szczytem, sell stop pod wczorajszym dołkiem
(sesja kasowa), SL = ułamek wczorajszego zakresu, TP = tr × SL, zamknięcie na koniec sesji. R po kosztach XTB.
Świece 1h, 2024–2026. Uruchom: python research/prev_day_pending.py"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot import cfd as C
from cfd_ideas import sessions

root = Path(__file__).resolve().parent
for mid, f in (("US100", "NDX_1h.csv"), ("US30", "DJI_1h.csv"), ("W20", "WIG20_WA_1h.csv")):
    mk = C.MARKETS[mid]; cpt = mk.spread / 2 + mk.slip
    h1 = pd.read_csv(root / f, index_col=0, skiprows=[1, 2]); h1.index = pd.to_datetime(h1.index, utc=True)
    days, _ = sessions(h1[["Open", "High", "Low", "Close"]].dropna(), mk.tz, mk.open, mk.close, 60)
    for frac, tr in ((0.25, 1), (0.25, 2), (0.5, 1), (0.5, 2)):
        res, prev = [], None
        for d, day in days:
            o, h, lo, c = (day[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
            if prev is not None:
                ph, pl = prev; sd = frac * (ph - pl); r = 0.0
                for dd, lvl in ((1, ph), (-1, pl)):
                    for j in range(len(day)):
                        if (dd > 0 and h[j] > lvl) or (dd < 0 and lo[j] < lvl):
                            e = max(lvl, o[j]) if dd > 0 else min(lvl, o[j]); stop, tg = e - dd * sd, e + dd * sd * tr
                            out = None
                            for k in range(j, len(day)):
                                if (dd > 0 and lo[k] <= stop) or (dd < 0 and h[k] >= stop): out = -sd; break
                                if (dd > 0 and h[k] >= tg) or (dd < 0 and lo[k] <= tg): out = tr * sd; break
                            if out is None: out = dd * (c[-1] - e)
                            r += (out - 2 * cpt) / sd; break
                res.append(r)
            prev = (h.max(), lo.min())
        r = np.array(res); t = r.mean() / (r.std(ddof=1) / np.sqrt(len(r)))
        print(f"{mk.name:11s} SL {frac:.2f}×zakres TP {tr}R | dni {len(r)} z zagraniem {(r != 0).sum()} · średnio {r.mean():+.3f} R/dzień · razem {r.sum():+6.1f} R · t={t:+.2f}")
