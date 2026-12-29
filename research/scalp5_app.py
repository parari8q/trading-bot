"""Dwie reguły z rundy 1 (jedyne z 24, które po koszcie były na plusie w 2019–22 i 2023–26 przy wejściu od razu)
w postaci, jaką może grać aplikacja: decyzja na zamknięciu świecy 5-min, wejście na otwarciu następnej, wyjście na jej
zamknięciu, stop = średnia wysokość 6 ostatnich świec 5-min (ustalone przed testem; sąsiednie stopy tylko dla porównania)."""
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

import cfd_polish as CP


def szum5(d, sm):
    s, o, c5 = d["sigma"], d["o"][0], d["c5"]
    if s is None or not d["prev"]:
        return []
    up, dn, last, out = max(o, d["prev"]), min(o, d["prev"]), 0, []
    for k in range(5, 77, 6):
        z = 1 if c5[k] > up * (1 + s[k]) else -1 if c5[k] < dn * (1 - s[k]) else 0
        if z and z != last:
            out.append((k + 1, z))
        last = z
    return out


def last5(d, look=6):
    x = d["c5"][76] - d["o5"][77 - look]
    return [(77, int(np.sign(x)))] if x else []


def play(d, sigs, sm=1.0, lag=0, late=0):
    out = []
    for b, dr in sigs:
        i = 5 * b + lag; end = min(5 * b + 4 + late, 389)
        sd = (d["h5"][b - 6:b] - d["l5"][b - 6:b]).mean() * (sm or 1)
        e = d["o"][i]
        if sm:
            r = CP.execute(d, dr, i, e, sd, CP.Mgmt(None), end=end)
        else:
            r = (dr * (d["c"][end] - e) - CP.cost(e, i) - CP.cost(e, end)) / sd
        if r is not None:
            out.append((d["date"], r, r * sd / e * CP.REF))
    return out


def row(a):
    nm, f, kw, mult = a
    CP.COST_PTS = CP.BASE_COST * mult
    t = pd.DataFrame([x for d in DAYS for x in play(d, f(d), **kw)], columns=["d", "r", "p"])
    CP.COST_PTS = CP.BASE_COST
    y = t.d.dt.year; m = t[y >= 2019]; s = m.groupby("d").r.sum()
    q = lambda k: f"{k.r.mean():+.3f}R/{k.p.mean():+.2f}p"
    yr = " ".join(f"{k % 100}:{v:+.2f}" for k, v in t.groupby(y).r.mean().items())
    return f"{nm:36s} n={len(m):5d} 19-26 {q(m)} t={s.mean() / s.std() * len(s) ** .5:+.2f} traf {100 * (m.r > 0).mean():.0f}% | 19-22 {q(t[(y >= 2019) & (y <= 2022)])} | 23-26 {q(t[y >= 2023])} | 16-18 {q(t[y <= 2018])} | {yr}"


def l3(d): return last5(d, 3)
def l12(d): return last5(d, 12)
def s1(d): return szum5(d, 1)


if __name__ == "__main__":
    DAYS = [d for d in CP.load(sys.argv[1])]
    J = []
    for nm, f in (("Szum 5 min", s1), ("Ostatnie 5 min", last5)):
        J += [(nm + ", koszt×%d" % m, f, {}, m) for m in (1, 2, 3)]
        J += [(nm + ", stop×%s" % x, f, {"sm": x}, 1) for x in (.5, 1.5, 2, 0)]
        J += [(nm + ", wejście +1 min", f, {"lag": 1}, 1), (nm + ", wejście +2 min", f, {"lag": 2}, 1)]
    J += [("Szum 5 min, wyjście +1 min", s1, {"late": 1}, 1), ("Ostatnie 5, kierunek z 15 min", l3, {}, 1), ("Ostatnie 5, kierunek z 60 min", l12, {}, 1)]
    with Pool(4) as p:
        for x in p.imap(row, J):
            print(x)
