"""Czy strategie CFD mogą się uczyć na historii? (prośba właściciela 28.12.2026)

    python research/cfd_learn.py <plik 1-min jak w cfd_polish.py, od 2016 r.>
    python research/cfd_learn.py <plik> --model config/cfd_orb5m.json 2027-01-04   (tylko nauka modelu ORB 5 dla bot/cfd.py)

Zasady ustalone PRZED testem (US100, świece 1-min; koszty jak w cfd_polish.py):
A. Warunki: każde zagranie 7 strategii opisane tym, co wiadomo w chwili wejścia (CECHY). Dla każdej cechy trzy równe
   grupy, granice z całego okresu 2019–2026. Zależność „trzyma się”, gdy różnica skrajnych grup (dla dnia tygodnia: najlepszy
   minus najgorszy dzień z 2019–22) ma ten sam znak w 2019–22 i 2023–26, a p z permutacji przechodzi poprawkę FDR 10%.
B. Uczenie filtra: model ocenia zagranie przed wejściem i część odrzuca. Uczy się wyłącznie na latach wcześniejszych niż
   oceniany rok (start: 2016–18, potem co rok więcej), ocena 2019–2026. Trzy modele bez strojenia:
   log   – regresja logistyczna jak w bot/meta.py (C=0,3; bierzemy lepszą połowę według progu z danych uczących),
   ridge – regresja liniowa wyniku w R, bierzemy przewidywany wynik > 0,
   drzewa – małe drzewa wzmacniane (głębokość 2, 60 drzew), bierzemy przewidywany wynik > 0.
   Sprawdzian: czy wzięte są lepsze od odrzuconych (p z permutacji w obrębie roku, poprawka Holma na 21 testów).
   Filtr ma sens tylko, gdy przechodzi ten sprawdzian I suma R po filtrze nie jest mniejsza niż bez filtra.
C. Uczenie ustawień: co rok wybieramy ustawienie najlepsze w przeszłości i gramy nim następny rok.
D. Włączanie i wyłączanie: gramy strategię tylko, gdy jej ostatnie 60 / 250 sesji jest na plusie; co miesiąc najlepsza z 7.
E. Czułość: do przetasowanych wyników dodajemy sztuczną zależność i patrzymy, jak silną model potrafi wykryć.
Dodane PO obejrzeniu wyników (tylko jako dodatkowa kontrola, nie podstawa do zmian): zależności z p<0,05 z części A sprawdzone
na 2016–18, których część A nie używała, oraz część B policzona przy 2× i 3× wyższych kosztach.
"""
from __future__ import annotations

import os
import sys
import warnings
from multiprocessing import Pool

for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):       # równoległość jest na poziomie procesów
    os.environ.setdefault(v, "1")
os.environ.setdefault("CFD_FROM", "2016-01-01")
os.environ.setdefault("CFD_START", "2016-01-01")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfd_polish as CP  # noqa: E402
import ema_momentum as EM  # noqa: E402

warnings.filterwarnings("ignore")
YEARS = range(2019, 2027)
WARM = 100                      # sesji potrzebnych do cech (trend 100 dni)
DAYS: list[dict] = []
STRATS = {
    "Szum + stop": None,
    "ORB 30 zlec.": lambda d: CP.orb_stop_entry(d, 6, CP.Mgmt(2.0)),
    "ORB 15": lambda d: CP.orb_close(d, 3, CP.Mgmt(2.0)),
    "ORB 5": lambda d: CP.orb5(d, CP.Mgmt(10)),
    "EMA 14/50": lambda d: EM.ema_strat(d, 5, "K"),
    "Luka": lambda d: CP.gap(d, CP.Mgmt(1.0)),
    "Momentum": lambda d: CP.mom(d, CP.Mgmt(None)),
}
CECHY = {
    "godzina": "godzina wejścia", "kierunek": "sprzedaż / kupno", "zmiennosc": "zmienność z 14 sesji",
    "zmiana_zm": "zmienność rośnie (5 vs 60 sesji)", "zakres": "jak duży ruch już był dziś", "ruch": "ruch od otwarcia w stronę zagrania",
    "luka": "luka na otwarciu w stronę zagrania", "luka_abs": "wielkość luki", "wczoraj": "wczorajsza zmiana w stronę zagrania",
    "trend20": "trend 20 sesji w stronę zagrania", "trend100": "trend 100 sesji w stronę zagrania", "ryzyko": "szerokość stopu",
    "forma": "wynik 10 ostatnich zagrań strategii",
}


# ---------------------------------------------------------------- zagrania
def noise_trades(d):
    """Szum + stop 1R jako lista (kierunek, minuta wejścia, cena, ryzyko, wynik R). Suma = cfd_polish.noise(hard_stop=1)."""
    sig, p = d["sigma"], d["prev"]
    if sig is None or not p:
        return []
    o5, c5 = d["o5"], d["c5"]
    up, lo = max(o5[0], p) * (1 + sig), min(o5[0], p) * (1 - sig)
    vwap = np.cumsum((d["h5"] + d["l5"] + c5) / 3) / np.arange(1, 79)
    out, pos = [], None

    def close(x, m):
        nonlocal pos
        dr, i, e, sd = pos
        out.append((dr, i, e, sd, (dr * (x - e) - CP.cost(x, m) - CP.cost(e, i)) / sd))
        pos = None

    for j in range(5, 77, 6):
        if pos is not None:
            line = max(up[j], vwap[j]) if pos[0] > 0 else min(lo[j], vwap[j])
            if pos[0] * (c5[j] - line) < 0:
                close(o5[j + 1], 5 * (j + 1))
        if pos is None and (c5[j] > up[j] or c5[j] < lo[j]):
            dr = 1 if c5[j] > up[j] else -1
            line = max(up[j], vwap[j]) if dr > 0 else min(lo[j], vwap[j])
            e = o5[j + 1]
            pos = (dr, 5 * (j + 1), e, max(abs(e - line), 0.002 * e))
        if pos is not None:
            dr, _, e, sd = pos
            a, b = 5 * (j + 1), min(5 * (j + 7), CP.SESSION - 5)
            hit = np.flatnonzero(d["l"][a:b] <= e - sd if dr > 0 else d["h"][a:b] >= e + sd)
            if len(hit):
                close(e - dr * sd, a + int(hit[0]))
    if pos is not None:
        close(d["c"][CP.SESSION - 1], CP.SESSION - 1)
    return out


_execute = CP.execute


def recorded(fn, d):
    """Zagrania strategii z cfd_polish/ema_momentum: podsłuchujemy wspólną funkcję wykonania."""
    rec = []

    def spy(d_, dr, i, entry, sd, mg, **kw):
        r = _execute(d_, dr, i, entry, sd, mg, **kw)
        if r is not None:
            rec.append((dr, i, entry, sd, r))
        return r

    CP.execute = spy
    try:
        fn(d)
    finally:
        CP.execute = _execute
    return rec


def features(k, dr, i, e, sd, days=None):
    """Tylko to, co wiadomo w chwili wejścia: poprzednie sesje i minuty przed minutą `i`."""
    days = days or DAYS
    d = days[k]
    past = days[k - WARM:k]
    cl = np.array([x["c"][-1] for x in past])
    rg = np.array([(x["h"].max() - x["l"].min()) / x["o"][0] for x in past])
    v = rg[-14:].mean()
    op, last = d["o"][0], cl[-1]
    g = op / d["prev"] - 1 if d["prev"] else 0.0
    return {"godzina": i, "kierunek": dr, "dzien": d["date"].dayofweek, "zmiennosc": v, "zmiana_zm": rg[-5:].mean() / rg[-60:].mean(),
            "zakres": (d["h"][:i].max() - d["l"][:i].min()) / op / v, "ruch": dr * (e / op - 1) / v, "luka": dr * g / v, "luka_abs": abs(g) / v,
            "wczoraj": dr * (cl[-1] / cl[-2] - 1) / v, "trend20": dr * (last / cl[-20:].mean() - 1) / v,
            "trend100": dr * (last / cl.mean() - 1) / v, "ryzyko": sd / e / v}


def day_trades(k, only=None):
    out = []
    for s, fn in STRATS.items():
        if only and s != only:
            continue
        res = []
        for mult in (1.0, 2.0, 3.0):
            CP.COST_PTS = CP.BASE_COST * mult
            res.append(noise_trades(DAYS[k]) if fn is None else recorded(fn, DAYS[k]))
        CP.COST_PTS = CP.BASE_COST
        for a, b, c in zip(*res, strict=True):          # koszt nie zmienia przebiegu zagrania, tylko wynik
            out.append({"strategia": s, "k": k, "date": DAYS[k]["date"], "R": a[4], "R2": b[4], "R3": c[4], **features(k, *a[:4])})
    return out


def check(rng):
    """Kontrole: Szum zgodny z cfd_polish co do sesji; zmiana przyszłych minut nie zmienia cech."""
    for d in DAYS:
        assert abs(sum(t[4] for t in noise_trades(d)) - (CP.noise(d, hard_stop=1.0) or 0.0)) < 1e-9, d["date"]
    n = 0
    for k in rng.choice(np.arange(WARM, len(DAYS)), 60, replace=False):
        for fn in STRATS.values():
            for dr, i, e, sd, _ in (noise_trades(DAYS[k]) if fn is None else recorded(fn, DAYS[k])):
                fake = dict(DAYS[k])
                for x in "ohlc":
                    fake[x] = DAYS[k][x].copy()
                    fake[x][i:] *= 1.5
                alt = DAYS[:k] + [fake] + DAYS[k + 1:]
                assert features(k, dr, i, e, sd, alt) == features(k, dr, i, e, sd)
                n += 1
    print(f"kontrola: Szum identyczny jak w cfd_polish w {len(DAYS)} sesjach; cechy {n} zagrań nie zależą od przyszłości")


# ---------------------------------------------------------------- A. warunki
def conditions(args):
    name, t, seed = args
    rng = np.random.default_rng(seed)
    old, t = t[t["date"].dt.year < 2019], t[t["date"].dt.year >= 2019]
    late = (t["date"].dt.year >= 2023).to_numpy()
    R = t["R"].to_numpy()
    rows = []
    for f in [*CECHY, "dzien"]:
        x = t[f].to_numpy()
        if f == "dzien":
            m = [R[(x == q) & ~late].mean() for q in range(5)]
            hi, lo = x == int(np.argmax(m)), x == int(np.argmin(m))
            oh, ol = old[f] == int(np.argmax(m)), old[f] == int(np.argmin(m))
            grp = [R[x == q].mean() for q in range(5)]
            both = lambda r: max(r[x == q].mean() for q in range(5)) - min(r[x == q].mean() for q in range(5))  # noqa: E731
        else:
            if f == "kierunek":
                q = np.where(x > 0, 2, 0)
                oh, ol = old[f] > 0, old[f] < 0
            else:
                a, b = np.quantile(x, [1 / 3, 2 / 3])
                if a == b:
                    continue
                q = np.where(x <= a, 0, np.where(x <= b, 1, 2))
                oh, ol = old[f] > b, old[f] <= a
            hi, lo = q == 2, q == 0
            if min(hi.sum(), lo.sum()) < 50:
                continue
            grp = [R[q == z].mean() for z in range(3) if (q == z).any()]
            both = lambda r: abs(r[hi].mean() - r[lo].mean())  # noqa: E731
        obs = both(R)
        p = (1 + sum(both(rng.permutation(R)) >= obs for _ in range(2000))) / 2001
        e, l_ = R[hi & ~late].mean() - R[lo & ~late].mean(), R[hi & late].mean() - R[lo & late].mean()
        rows.append(dict(strategia=name, cecha=f, grupy=grp, d1922=e, d2326=l_, p=p, zgodne=e * l_ > 0,
                         stare=old["R"][oh].mean() - old["R"][ol].mean()))
    return rows


# ---------------------------------------------------------------- B. filtr
def design(t):
    X = t[list(CECHY)].to_numpy(float)
    return np.c_[X, np.stack([(t["dzien"] == q).to_numpy(float) for q in range(4)], 1)]


def fit_score(model, X, R, Xn):
    """Zwraca (ocena nowych zagrań, które bierzemy)."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import LogisticRegression, Ridge

    mu, sd = X.mean(0), X.std(0)
    sd[sd < 1e-12] = 1.0
    Z, Zn = (X - mu) / sd, (Xn - mu) / sd
    y = np.clip(R, -1.5, 5)
    if model == "log":
        m = LogisticRegression(C=0.3, max_iter=1000).fit(Z, R > 0)
        s = m.predict_proba(Zn)[:, 1]
        return s, s >= np.median(m.predict_proba(Z)[:, 1])
    if model == "ridge":
        m = Ridge(alpha=len(Z) / 10).fit(Z, y)
    else:
        m = HistGradientBoostingRegressor(max_depth=2, max_iter=60, learning_rate=0.05, min_samples_leaf=50, early_stopping=False,
                                          random_state=0).fit(Z, y)
    s = m.predict(Zn)
    return s, s > 0


def walk(model, X, R, yr):
    score, take = np.full(len(R), np.nan), np.zeros(len(R), bool)
    for y in YEARS:
        tr, te = yr < y, yr == y
        if te.any() and tr.sum() >= 80:
            score[te], take[te] = fit_score(model, X[tr], R[tr], X[te])
    return score, take


def gap_p(R, take, yr, rng, n=2000):
    """Różnica średnich wzięte − odrzucone i p (jednostronne) z tasowania w obrębie roku."""
    if take.all() or not take.any():
        return np.nan, 1.0
    f = lambda r: r[take].mean() - r[~take].mean()  # noqa: E731
    obs, cnt, idx = f(R), 0, [np.flatnonzero(yr == y) for y in np.unique(yr)]
    for _ in range(n):
        r = R.copy()
        for ix in idx:
            r[ix] = R[rng.permutation(ix)]
        cnt += f(r) >= obs
    return obs, (1 + cnt) / (n + 1)


def learn(args):
    name, model, t, seed = args
    X, R, yr = design(t), t["R"].to_numpy(), t["date"].dt.year.to_numpy()
    s, take = walk(model, X, R, yr)
    ok = ~np.isnan(s)
    R, yr, take = R[ok], yr[ok], take[ok]
    g, p = gap_p(R, take, yr, np.random.default_rng(seed))
    better = sum(R[(yr == y) & take].mean() > R[(yr == y) & ~take].mean() for y in np.unique(yr) if 0 < take[yr == y].sum() < (yr == y).sum())
    return dict(strategia=name, model=model, n=len(R), wziete=take.mean(), R0=R.mean(), R1=R[take].mean() if take.any() else np.nan,
                odrzucone=R[~take].mean() if (~take).any() else np.nan, suma0=R.sum(), suma1=R[take].sum(), p=p, lat=better, roznica=g)


# ---------------------------------------------------------------- C. ustawienia
GRID = {("Szum", b, st, hs): (b, st, hs) for b in (0.8, 1.0, 1.2) for st in (15, 30, 60) for hs in (None, 0.75, 1.0, 1.5)}
GRID |= {("ORB", nb, tg): (nb, tg) for nb in (3, 6) for tg in (1.5, 2.0, 3.0)}


def grid_col(key):
    a = GRID[key]
    fn = (lambda d: CP.noise(d, band_mult=a[0], step=a[1], hard_stop=a[2])) if key[0] == "Szum" else (
        lambda d: CP.orb_stop_entry(d, a[0], CP.Mgmt(a[1])))
    return [fn(d) or 0.0 for d in DAYS[WARM:]]


# ---------------------------------------------------------------- E. czułość
def power(args):
    name, t, delta, seed = args
    rng = np.random.default_rng(seed)
    X, R, yr = design(t), t["R"].to_numpy().copy(), t["date"].dt.year.to_numpy()
    for y in np.unique(yr):
        ix = np.flatnonzero(yr == y)
        R[ix] = R[rng.permutation(ix)]
    x = t["trend20"].to_numpy()
    R = R + np.where(x > np.median(x), delta / 2, -delta / 2)
    s, take = walk("ridge", X, R, yr)
    ok = ~np.isnan(s)
    med = np.concatenate([s[yr == y] >= np.median(s[yr == y]) for y in YEARS])    # lepsza połowa w każdym roku
    return name, delta, gap_p(R[ok], med, yr[ok], rng, 200)[1] < 0.05


# ---------------------------------------------------------------- całość
def stat(s):
    e = s.cumsum()
    return f"suma {s.sum():+5.0f}R | 19-22 {s[s.index < '2023'].sum():+4.0f} 23-26 {s[s.index >= '2023'].sum():+4.0f} | obsunięcie {(e - e.cummax()).min():+4.0f}R"


def add_form(T):
    """forma: średnia z 10 ostatnich zagrań strategii sprzed dzisiejszej sesji"""
    T["forma"] = 0.0
    for _, g in T.groupby("strategia"):
        c = np.r_[0.0, g["R"].cumsum().to_numpy()]
        first = np.searchsorted(g["k"].to_numpy(), g["k"].to_numpy(), "left")
        a = np.maximum(first - 10, 0)
        T.loc[g.index, "forma"] = (c[first] - c[a]) / np.maximum(first - a, 1)
    return T


def save_model(path, out, start):
    """Model `ridge` dla ORB 5 na wszystkich danych (jak w teście: co rok uczony na całej przeszłości) → współczynniki dla bot/cfd.py."""
    global DAYS
    import json
    from sklearn.linear_model import Ridge

    DAYS = CP.load(path)
    T = add_form(pd.DataFrame([r for k in range(WARM, len(DAYS)) for r in day_trades(k, "ORB 5")]))
    X, names = design(T), [*CECHY, "d0", "d1", "d2", "d3"]
    mu, sd = X.mean(0), X.std(0)
    keep = sd > 1e-12                       # godzina wejścia jest w ORB 5 stała
    Z = (X[:, keep] - mu[keep]) / sd[keep]
    m = Ridge(alpha=len(Z) / 10).fit(Z, np.clip(T["R"], -1.5, 5))
    w = {n: [float(a), float(b), float(c)] for n, a, b, c in zip(np.array(names)[keep], m.coef_, mu[keep], sd[keep])}
    last = f"{T['date'].max():%Y-%m-%d}"
    json.dump({"from": start, "trained_until": last, "n_train": len(T), "b": float(m.intercept_), "w": w}, open(out, "w"), indent=1)
    print(f"model ORB 5: {len(T)} zagrań do {last}, bierze {(m.predict(Z) > 0).mean():.0%}")
    for n, v in sorted(w.items(), key=lambda q: -abs(q[1][0])):
        print(f"  {n:10s} {v[0]:+.3f}")


def main(path):
    global DAYS
    DAYS = CP.load(path)
    EM.prep(DAYS, 5)
    check(np.random.default_rng(1))
    print(f"sesji: {len(DAYS)} ({DAYS[0]['date']:%Y-%m-%d} – {DAYS[-1]['date']:%Y-%m-%d})")
    with Pool(min(4, os.cpu_count() or 1)) as pool:
        T = pd.DataFrame([r for x in pool.imap(day_trades, range(WARM, len(DAYS)), 50) for r in x])
        T = add_form(T)
        by = {s: T[T["strategia"] == s].reset_index(drop=True) for s in STRATS}
        print("\n=== Baza (na zagranie) ===")
        for s, t in by.items():
            a, b = t[t["date"] < "2019"]["R"], t[t["date"] >= "2019"]["R"]
            print(f"{s:14s} 2016-18: n={len(a):4d} {a.mean():+.3f}R | 2019-26: n={len(b):4d} {b.mean():+.3f}R")

        print("\n=== A. W jakich warunkach zarabiają i tracą (2019–2026, średnio R na zagranie: niska/średnia/wysoka wartość cechy) ===")
        C = pd.DataFrame([r for x in pool.map(conditions, [(s, t, i) for i, (s, t) in enumerate(by.items())], 1) for r in x])
        C = C.sort_values("p").reset_index(drop=True)
        ok = C["p"] <= 0.10 * (C.index + 1) / len(C)
        C["fdr"] = C.index <= (np.flatnonzero(ok).max() if ok.any() else -1)
        print(f"zależności: {len(C)}, p<0,05: {(C.p < .05).sum()} (przypadkiem ok. {len(C) * .05:.0f}), po poprawce FDR: {C.fdr.sum()}, "
              f"ten sam znak w obu okresach: {C.zgodne.sum()} z {len(C)} (przypadkiem ok. {len(C) / 2:.0f})")
        for _, r in C[(C.p < 0.10) | ((C.strategia == "Szum + stop") | (C.strategia == "ORB 30 zlec."))].iterrows():
            print(f"{r.strategia:13s} {CECHY.get(r.cecha, 'dzień tygodnia (pn–pt)'):40s} {' / '.join(f'{g:+.2f}' for g in r.grupy):36s}"
                  f" różnica 19-22 {r.d1922:+.2f}, 23-26 {r.d2326:+.2f} | p={r.p:.3f}{' | FDR' if r.fdr else ''}{'' if r.zgodne else ' | znak się odwraca'}")

        H = C[C.p < 0.05]
        print(f"\nsprawdzenie p<0,05 na 2016–18 (różnica skrajnych grup, te same granice); ten sam znak: {(H.stare * H.d2326 > 0).sum()} z {len(H)}")
        for _, r in H.iterrows():
            print(f"{r.strategia:13s} {CECHY.get(r.cecha, 'dzień tygodnia (pn–pt)'):40s} 2016-18 {r.stare:+.2f} | 19-22 {r.d1922:+.2f} | 23-26 {r.d2326:+.2f}")

        print("\n=== B. Model uczony na przeszłości, oceniany na kolejnych latach 2019–2026 ===")
        jobs = [(s, m, t, i) for i, (s, m, t) in enumerate((s, m, t) for s, t in by.items() for m in ("log", "ridge", "drzewa"))]
        L = pd.DataFrame(pool.map(learn, jobs, 1))
        dear = {m: pool.map(learn, [(s, md, t.assign(R=t[m]), i) for s, md, t, i in jobs], 1) for m in ("R2", "R3")}
        o = L["p"].sort_values()
        L["p_holm"] = pd.Series(np.maximum.accumulate(np.minimum(1, o.to_numpy() * (len(o) - np.arange(len(o))))), index=o.index)
        for n, r in L.iterrows():
            print(f"{r.strategia:13s} {r.model:7s} n={r.n:4d} bierze {r.wziete:4.0%} | wzięte {r.R1:+.3f}R odrzucone {r.odrzucone:+.3f}R | "
                  f"suma {r.suma0:+5.0f}R → {r.suma1:+5.0f}R | lepszych lat {r.lat} | p={r.p:.3f} (Holm {r.p_holm:.2f})"
                  + "".join(f" | koszty×{m[1]} {q[n]['suma0']:+.0f}R → {q[n]['suma1']:+.0f}R" for m, q in dear.items()))

        print("\n=== C. Coroczny wybór ustawień z przeszłości ===")
        idx = pd.DatetimeIndex([d["date"] for d in DAYS[WARM:]])
        G = pd.DataFrame(dict(zip(GRID, pool.map(grid_col, list(GRID), 1))), index=idx)
        G.columns = pd.Index(list(GRID), tupleize_cols=False)
        ev = idx >= "2019"
        for fam, cur, lab in (("Szum", ("Szum", 1.0, 30, 1.0), "obecne: pasmo 1, co 30 min, stop 1R"), ("ORB", ("ORB", 6, 2.0), "obecne: 30 min, cel 2R")):
            H = G[[c for c in G.columns if c[0] == fam]]
            base = H[cur][ev]
            print(f"{fam}: {lab:42s} {stat(base)}")
            print(f"{fam}: {'średnia wszystkich ustawień z siatki':42s} {stat(H[ev].mean(axis=1))}")
            for w, wl in ((99, "cała przeszłość"), (3, "ostatnie 3 lata")):
                parts, picks = [], []
                for y in YEARS:
                    past = H[(idx.year < y) & (idx.year >= y - w)]
                    b = past.mean().idxmax()
                    picks.append("/".join(str(z) for z in b[1:]))
                    parts.append(H[b][idx.year == y])
                s = pd.concat(parts)
                df = s - base
                print(f"{fam}: {'uczenie co rok, ' + wl:42s} {stat(s)} | różnica {df.sum():+.0f}R t={df.mean() / (df.std() / np.sqrt(len(df))):+.2f}")
                print(f"      wybory {' '.join(picks)}")

        print("\n=== D. Włączanie i wyłączanie według ostatnich wyników ===")
        D = T.pivot_table(index="date", columns="strategia", values="R", aggfunc="sum").reindex(idx).fillna(0.0)[list(STRATS)]
        for s in STRATS:
            line = f"{s:13s} zawsze {D[s][ev].sum():+5.0f}R"
            for w in (60, 250):
                on = (D[s].rolling(w).sum().shift(1) > 0)
                line += f" | {w} sesji na plusie: gra {on[ev].mean():4.0%}, suma {D[s][ev & on.to_numpy()].sum():+5.0f}R"
                a, b = D[s][ev & on.to_numpy()], D[s][ev & ~on.to_numpy()]
                line += f" (na sesję {a.mean():+.3f} vs wyłączona {b.mean():+.3f})"
            print(line)
        mon = D.groupby(D.index.to_period("M")).sum()
        best = mon.rolling(12).sum().shift(1).dropna().idxmax(axis=1)
        rot = pd.Series([D.at[d, best[d.to_period("M")]] for d in idx[ev]], index=idx[ev])
        print(f"co miesiąc najlepsza z 7 w ostatnich 12 mies.: {stat(rot)}")
        print(f"zawsze Szum + stop:                            {stat(D['Szum + stop'][ev])}")

        print("\n=== E. Jak silną zależność model by wykrył (sztuczna różnica między połowami zagrań, 60 losowań) ===")
        jobs = [(s, by[s], dl, i) for s in ("Szum + stop", "ORB 30 zlec.") for dl in (0.0, 0.1, 0.2, 0.3, 0.4, 0.6) for i in range(60)]
        P = pd.DataFrame(pool.map(power, jobs, 8), columns=["s", "d", "hit"]).groupby(["s", "d"])["hit"].mean().unstack()
        print(P.map(lambda v: f"{v:.0%}").to_string())


if __name__ == "__main__":
    if "--model" in sys.argv:
        save_model(sys.argv[1], *sys.argv[3:5])
    else:
        main(sys.argv[1])
