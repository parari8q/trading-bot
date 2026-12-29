"""Druga runda (po obejrzeniu pierwszej, więc wymaga jeszcze ostrzejszego progu): nerwowe dni, zlecenia z limitem, model.

1) każda z 24 reguł tylko w nerwowe dni (typowy ruch 5-min z 14 sesji > 1,3× mediany z poprzednich 250 sesji);
2) wejście Szumu sprawdzane co 5 min zamiast co 30 min; 3) zlecenie z limitem przeciw ruchowi: 2 / 3 zwykłe ruchy 5-min
   od ceny sprzed 5 min, wypełnione dopiero, gdy cena przejdzie 0,5 pkt dalej;
4) model (HistGradientBoosting) uczony co rok tylko na przeszłości, gra, gdy przewidywany ruch 5-min > koszt (×1, ×1,5, ×2).
"""
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

import scalp5 as S
import cfd_polish as CP

REF = S.REF


def sm(t, sign=None):
    y = t.d.dt.year; a, b, z = t[(y >= 2019) & (y <= 2022)], t[y >= 2023], t[y <= 2018]
    if sign is None:
        sign = 1 if a.g.mean() > 0 else -1
    f = lambda q: (sign * q.g - q.k).mean() if len(q) else float("nan")
    return sign, len(t), f(a), f(b), f(z), S.tstat(t[y >= 2019], sign)


def noise5(d):
    s = d["sigma"]; o = d["o"][0]
    if s is None or not d["prev"]:
        return []
    up, dn = max(o, d["prev"]), min(o, d["prev"]); last = 0; out = []
    for k in range(5, 77):
        x = d["c5"][k]; z = 1 if x > up * (1 + s[k]) else -1 if x < dn * (1 - s[k]) else 0
        if z and z != last:
            out.append((k * 5 + 4, z)); last = z
    return out


def limit_fade(days, mult):
    rows = []
    for d in days:
        free = -1; o, h, l, c = d["o"], d["h"], d["l"], d["c"]
        for m in range(20, 385):
            if m <= free:
                continue
            ref = c[m - 5]; b = mult * d["s5"][m - 1] * ref; pad = .5 * ref / REF
            dr = 1 if l[m] <= ref - b - pad and o[m] > ref - b else -1 if h[m] >= ref + b + pad and o[m] < ref + b else 0
            if not dr:
                continue
            e = ref - dr * b; x = m + 4                   # limit: bez poślizgu na wejściu
            rows.append((d["date"], m, dr, dr * (c[x] / e - 1) * REF, 1.5)); free = x
    return pd.DataFrame(rows, columns=["d", "i", "dr", "g", "k"])


def feats(days):
    X, y, D, I = [], [], [], []
    for d in days:
        o, h, l, c = d["o"], d["h"], d["l"], d["c"]; tw = np.cumsum((h + l + c) / 3) / np.arange(1, 391)
        for s in range(14, 384, 5):
            v = d["s5"][s]; w = d["warm"][: 200 + s + 1] if len(d["warm"]) >= 590 else d["warm"]
            r = lambda n: (w[-1] / w[-1 - n] - 1) / v
            hi, lo = h[: s + 1].max(), l[: s + 1].min()
            X.append([s, d["date"].dayofweek, v * 1e4, r(1), r(2), r(5), r(10), r(15), r(30), r(60), r(120),
                      (c[s] / tw[s] - 1) / v, (c[s] / o[0] - 1) / v, ((o[0] / d["prev"] - 1) / v) if d["prev"] else 0,
                      (c[s] - lo) / (hi - lo + 1e-9), (c[s] / d["ph"] - 1) / v, (c[s] / d["pl"] - 1) / v,
                      (h[s - 4: s + 1].max() - l[s - 4: s + 1].min()) / c[s] / v, d["pp"]["c5"][(s + 1) // 5] / d["pp"]["o5"][(s + 1) // 5] - 1])
            y.append([(c[s + 5] / o[s + 1] - 1) * REF, (c[min(s + 6, 389)] / o[s + 2] - 1) * REF]); D.append(d["date"]); I.append(s + 1)
    return np.array(X), np.array(y), pd.DatetimeIndex(D), np.array(I)


def model(days):
    from sklearn.ensemble import HistGradientBoostingRegressor as G
    X, y, D, I = feats(days); vol = X[:, 2]; out = np.full(len(y), np.nan)
    for yr in range(2019, 2027):
        tr, te = D < f"{yr}-01-01", D.year == yr
        m = G(max_iter=150, learning_rate=.03, max_leaf_nodes=8, min_samples_leaf=500, l2_regularization=10, random_state=0)
        m.fit(X[tr], np.clip(y[tr, 0] / vol[tr], -4, 4)); out[te] = m.predict(X[te]) * vol[te]
    k = np.where(I < 15, 4., 2.); ok = np.isfinite(out)
    print(f"model: korelacja prognozy z ruchem {np.corrcoef(out[ok], y[ok, 0])[0, 1]:+.4f}, n={ok.sum()}")
    for mu in (1, 1.5, 2):
        z = ok & (np.abs(out) > mu * k)
        for lag in (0, 1):
            t = pd.DataFrame({"d": D[z], "g": np.sign(out[z]) * y[z, lag], "k": k[z]})
            print(f"  prognoza > {mu}× koszt, spóźnienie {lag} min: n={z.sum()} netto 19-22 %+.2f  23-26 %+.2f  t=%+.2f" % (sm(t, 1)[2], sm(t, 1)[3], sm(t, 1)[5]))


def job(a):
    kind, nm = a
    if kind == "vol":
        nd = [d for d in DAYS if d["nerw"]]; r = S.RULES[nm]; T = [S.run(nd, r, q) for q in (0, 1)]
    elif kind == "n5":
        T = [S.run(DAYS, noise5, q) for q in (0, 1)]
    elif kind == "lim":
        t = limit_fade(DAYS, nm); return f"limit przeciw ruchowi {nm}×: n=%d netto 19-22 %+.2f 23-26 %+.2f 16-18 %+.2f t=%+.2f" % sm(t, 1)[1:]
    else:
        import io, contextlib
        b = io.StringIO()
        with contextlib.redirect_stdout(b): model(DAYS)
        return b.getvalue()
    a0 = sm(T[0]); a1 = sm(T[1], a0[0])
    return f"{kind:4s}{str(nm):42s} n={a0[1]:6d} {'z' if a0[0] > 0 else 'przeciw':8s} lag0 {a0[2]:+6.2f}/{a0[3]:+6.2f} (16-18 {a0[4]:+6.2f}) lag1 {a1[2]:+6.2f}/{a1[3]:+6.2f} t={a0[5]:+.2f}"


if __name__ == "__main__":
    DAYS = S.prep(CP.load(sys.argv[1]), {})
    lv = [np.nanmean(d["s5"][20:]) for d in DAYS]
    for q, d in enumerate(DAYS):
        d["nerw"] = q >= 60 and lv[q] > 1.3 * np.median(lv[max(0, q - 250):q])
    print("nerwowych dni", sum(d["nerw"] for d in DAYS), "z", len(DAYS))
    jobs = [("model", ""), ("lim", 2), ("lim", 3), ("n5", "Szum co 5 min")] + [("vol", n) for n in S.RULES]
    with Pool(4) as p:
        for x in p.imap(job, jobs):
            print(x, flush=True)
