"""Pozycje do 5 minut na US100 (prośba właściciela 29.12.2026) – test pomysłów z góry ustalonych.

Zasady ustalone PRZED testem:
- dane jak w cfd_polish.py (NAS100 1-min, sesja 9:30–16:00 NY); szukanie 2019–2022, sprawdzenie 2023–2026, dodatkowo 2016–2018;
- sygnał na zamknięciu minuty s, wejście na otwarciu minuty s+1 (natychmiast) albo s+2 (minuta spóźnienia przy ręcznym
  klikaniu), wyjście na zamknięciu 5. minuty pozycji; jedna pozycja naraz w każdej regule;
- koszt jak w etapie 4: 1 pkt na stronę przy indeksie 28 000 (2 pkt w obie strony), podwójnie w pierwszych 15 min;
- każda reguła liczona „z ruchem”; „przeciw ruchowi” to ten sam ruch ze znakiem minus i ten sam koszt, więc obie strony są
  sprawdzone. Wynik w punktach przy indeksie 28 000. t liczone po sumach dziennych.
- reguła przechodzi, gdy po koszcie jest dodatnia w obu okresach i przy obu wejściach, a p po poprawce na liczbę
  prób (Bonferroni) < 0,05.
"""
import math
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import cfd_polish as CP  # noqa: E402

N, HOLD, REF = 390, 5, CP.REF


def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def prep(days, pre):
    """Cechy znane na zamknięciu każdej minuty; skale z 14 poprzednich sesji."""
    out, a1, r5h = [], [], []
    for q, d in enumerate(days):
        o, h, l, c = d["o"], d["h"], d["l"], d["c"]
        ret1 = np.abs(c / o - 1)
        c5 = np.r_[np.full(5, np.nan), c[5:] / c[:-5] - 1]
        if q >= 14:
            d["s1"] = pd.Series(np.mean(a1[-14:], axis=0)).rolling(15, center=True, min_periods=1).mean().to_numpy()
            d["s5"] = pd.Series(np.nanmean(r5h[-14:], axis=0)).rolling(15, center=True, min_periods=1).mean().to_numpy()
            p = days[q - 1]
            d["pp"], d["ph"], d["pl"] = p, p["h"].max(), p["l"].min()
            d["warm"] = np.r_[p["c"][-200:], c]
            d["pre"] = pre.get(d["date"].date())
            d["c5r"] = c5
            out.append(d)
        a1.append(ret1); r5h.append(np.abs(c5) if q else np.abs(c5))
    return out


def sg(x):
    return np.nan_to_num(np.sign(x)).astype(int)


def ev(mask, direction):
    m = np.flatnonzero(mask)
    return [(int(i), int(direction[i])) for i in m if direction[i]]


def first(evs, n=1):
    return evs[:n]


def _cross(d, hi, lo, start):
    c = d["c"]; i = np.arange(N)
    s = np.where(c > hi, 1, np.where(c < lo, -1, 0))
    return first(ev((i >= start) & (s != 0), s))


def r_break30(d):
    c = d["c"]; H = pd.Series(d["h"]).rolling(30).max().shift(1).to_numpy(); L = pd.Series(d["l"]).rolling(30).min().shift(1).to_numpy()
    s = np.where(c > H, 1, np.where(c < L, -1, 0)); s[:30] = 0
    return ev(s != 0, s)


def r_big1(d):
    m = d["c"] / d["o"] - 1
    return ev(np.abs(m) > 3 * d["s1"], sg(m))


def r_big5(d):
    return ev(np.abs(d["c5r"]) > 2.5 * d["s5"], sg(d["c5r"]))


def r_twap(d):
    tp = (d["h"] + d["l"] + d["c"]) / 3; tw = np.cumsum(tp) / np.arange(1, N + 1)
    x = d["c"] / tw - 1; k = np.abs(x) > 3 * d["s5"]
    k = k & ~np.r_[False, k[:-1]]; k[:15] = False
    return ev(k, sg(x))


def r_ema(d):
    e = ema(d["warm"], 9) - ema(d["warm"], 21); e = e[-N:]
    s = sg(e); return ev(np.r_[False, s[1:] != s[:-1]], s)


def r_rsi2(d):
    w = np.diff(d["warm"]); u = pd.Series(np.maximum(w, 0)).ewm(alpha=.5, adjust=False).mean(); v = pd.Series(np.maximum(-w, 0)).ewm(alpha=.5, adjust=False).mean()
    r = (100 * u / (u + v).replace(0, np.nan)).to_numpy()[-N:]
    return ev((r > 97) | (r < 3), sg(r - 50))


def r_boll(d):
    s = pd.Series(d["warm"]); z = ((s - s.rolling(20).mean()) / s.rolling(20).std()).to_numpy()[-N:]
    k = np.abs(z) > 2.5; return ev(k & ~np.r_[False, k[:-1]], sg(z))


def r_three(d):
    s = sg(d["c"] - d["o"]); a = np.r_[0, 0, s[:-2]]; b = np.r_[0, s[:-1]]
    big = np.abs(d["c"] / np.r_[d["o"][0], d["o"][0], d["o"][:-2]] - 1) > 2 * d["s1"] * 3 ** .5
    return ev((a == s) & (b == s) & (s != 0) & big, s)


def r_round(d):
    c = d["c"]; f = np.floor(c / 100); p = np.r_[f[0], f[:-1]]
    return ev(f != p, sg(f - p))


def at(minute, fn):
    def g(d):
        s = fn(d); return [(minute, int(np.sign(s)))] if s and np.isfinite(s) else []
    return g


def react(minute, mult):
    def g(d):
        m = d["c"][minute] / d["o"][minute] - 1
        return [(minute, int(np.sign(m)))] if abs(m) > mult * d["s1"][minute] else []
    return g


def r_noise(d):
    s = d["sigma"]; o = d["o"][0]
    if s is None or not d["prev"]:
        return []
    up, dn = max(o, d["prev"]), min(o, d["prev"]); last = 0; out = []
    for k in range(5, 77, 6):
        x = d["c5"][k]; z = 1 if x > up * (1 + s[k]) else -1 if x < dn * (1 - s[k]) else 0
        if z and z != last:
            out.append((k * 5 + 4, z))
        last = z
    return out


def r_period(d):
    """Powtarzalność pory dnia (Heston, Korajczyk, Sadka 2010): ta sama 5-minutówka co wczoraj."""
    p = d["pp"]; out = []
    for j in range(1, 77):
        out.append((5 * j - 1, int(np.sign(p["c5"][j] - p["o5"][j]))))
    return [x for x in out if x[1]]


def orb(nb):
    return lambda d: _cross(d, d["h"][:nb].max(), d["l"][:nb].min(), nb)


RULES = {
    "wybicie szczytu/dołka z 30 min": r_break30,
    "duża świeca 1-min (>3× zwykłej)": r_big1,
    "duży ruch 5-min (>2,5× zwykłego)": r_big5,
    "daleko od średniej ceny dnia": r_twap,
    "przecięcie EMA 9/21 na 1-min": r_ema,
    "RSI(2) skrajne": r_rsi2,
    "wstęga Bollingera 2,5": r_boll,
    "3 duże świece z rzędu": r_three,
    "przejście okrągłych 100 pkt": r_round,
    "wybicie szczytu/dołka z wczoraj": lambda d: _cross(d, d["ph"], d["pl"], 0),
    "1. minuta sesji": at(0, lambda d: d["c"][0] - d["o"][0]),
    "pierwsze 5 minut": at(4, lambda d: d["c"][4] - d["o"][0]),
    "wybicie zakresu 5 min": orb(5),
    "wybicie zakresu 15 min": orb(15),
    "wybicie zakresu 30 min": orb(30),
    "luka na otwarciu (od 9:31)": at(0, lambda d: d["prev"] and d["o"][0] - d["prev"]),
    "wejście Szumu": r_noise,
    "reakcja na dane 10:00": react(30, 2),
    "reakcja 14:00 (Fed)": react(270, 2),
    "reakcja 15:50 (zlecenia na zamknięcie)": react(380, 1),
    "15:30 w stronę dnia": at(359, lambda d: d["c"][359] - (d["prev"] or np.nan)),
    "ostatnie 5 min w stronę dnia": at(383, lambda d: d["c"][383] - (d["prev"] or np.nan)),
    "ostatnie 5 min w stronę ost. 30 min": at(383, lambda d: d["c"][383] - d["o"][354]),
    "ta sama 5-minutówka co wczoraj": r_period,
}


def run(days, rule, lag, hold=HOLD):
    """Zwraca DataFrame: dzień, ruch brutto i koszt w pkt (przy 28 000)."""
    rows = []
    for d in days:
        free = -1
        for s, dr in rule(d):
            i = s + 1 + lag; x = min(i + hold - 1, N - 1)
            if s < free or i > N - 2:
                continue
            e = d["o"][i]
            cst = (2 if i < 15 else 1) + (2 if x < 15 else 1)
            rows.append((d["date"], i, dr, dr * (d["c"][x] / e - 1) * REF, cst * CP.BASE_COST))
            free = x
    return pd.DataFrame(rows, columns=["d", "i", "dr", "g", "k"])


def tstat(t, sign):
    x = (sign * t.g - t.k).groupby(t.d).sum()
    return x.mean() / x.std() * math.sqrt(len(x)) if len(x) > 5 else 0.0


def pre_830(path):
    return {}


def split(t):
    y = t.d.dt.year
    return t[y <= 2018], t[(y >= 2019) & (y <= 2022)], t[y >= 2023]


def main(path):
    days = prep(CP.load(path), {})
    print("sesji", len(days), days[0]["date"].date(), days[-1]["date"].date())
    mv = np.concatenate([d["c5r"][9::5] for d in days if d["date"].year >= 2023]) * REF
    a = np.abs(mv[np.isfinite(mv)])
    print(f"ruch w 5 min (2023–26, pkt przy 28 000): mediana {np.median(a):.1f}, średnio {a.mean():.1f}, "
          f"wymagana trafność przy koszcie 2 pkt i zysku=stracie=średni ruch: {50 + 100 * 2 / a.mean() / 2:.1f}%")
    ntest = 2 * len(RULES)
    print(f"prób: {ntest}; próg t ≈ 3,3\n")
    print(f"{'reguła':42s}{'n':>7s} {'brutto z ruchem 16-18/19-22/23-26':>36s} | strona | netto lag0 19-22/23-26/16-18 | netto lag1 19-22/23-26 | t(19-26)")
    for nm, r in RULES.items():
        T = [run(days, r, lag) for lag in (0, 1)]
        P = [split(t) for t in T]
        g = [p.g.mean() for p in P[0]]
        # stronę wybiera tylko okres szukania
        sign = 1 if P[0][1].g.mean() > 0 else -1
        net = [[(sign * p.g - p.k).mean() for p in x] for x in P]
        t8 = tstat(T[0][T[0].d.dt.year >= 2019], sign)
        print(f"{nm:42s}{len(T[0]):7d} {g[0]:+10.2f} {g[1]:+10.2f} {g[2]:+10.2f}     | {'z     ' if sign > 0 else 'przeciw'} | "
              f"{net[0][1]:+6.2f} {net[0][2]:+6.2f} {net[0][0]:+6.2f} | {net[1][1]:+6.2f} {net[1][2]:+6.2f} | {t8:+.2f}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
