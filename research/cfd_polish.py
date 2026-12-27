"""Szlifowanie strategii CFD na minutowych notowaniach CFD Nasdaq 100 (2016–2026).

Dane: NAS100 1-min bid (HistData + Dukascopy), czas Nowego Jorku – z repozytorium
github.com/Darthh/Nasdaq-QQQ-Options-Data (nasdaq100/nas100-m1). Plik scalony podaje się jako argument:
    python research/cfd_polish.py /tmp/nas1m.parquet

Reguły bazowe jak w bot/cfd.py (świece 5-min do decyzji), ale wyjścia liczone na świecach 1-min,
więc wiadomo, co było pierwsze: stop czy cel. Koszty jak w XTB (połowa spreadu 0,5 + poślizg 0,5 pkt na stronę,
w pierwszych 15 min podwójnie) przeskalowane do poziomu indeksu (punkty z 12.2026, indeks ~28 000),
bo w 2019 r. ten sam spread w punktach był względnie 4× większy.
Ocena: 2019–2022 (szukanie) i 2023–2026 (sprawdzenie). Poprawka liczy się tylko, gdy pomaga w obu okresach.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass

import numpy as np
import pandas as pd

import os
REF = float(os.environ.get("CFD_REF", 28000.0))       # poziom indeksu, do którego odnoszą się koszty i punkty (12.2026)
BASE_COST = float(os.environ.get("CFD_COST", 1.0))
COST_PTS = BASE_COST     # na stronę: 0,5 spreadu + 0,5 poślizgu (US500: 0,2 + 0,25)
PESSIMISTIC = False     # True: w minucie wejścia ze zlecenia oczekującego stop liczy się po high/low (najgorszy przypadek)
SESSION = 390


# ---------------------------------------------------------------- dane
def load(path: str) -> list[dict]:
    df = pd.read_parquet(path)
    df = df[(df.index >= os.environ.get("CFD_FROM", "2018-11-01"))]
    t = df.index
    mins = (t.hour * 60 + t.minute) - (9 * 60 + 30)
    df = df[(mins >= 0) & (mins < SESSION)].copy()
    df["m"] = mins[(mins >= 0) & (mins < SESSION)]
    days = []
    prev_close = None
    for d, g in df.groupby(df.index.date):
        if len(g) < 370 or g["m"].iloc[0] != 0:
            prev_close = None if len(g) < 370 else float(g["close"].iloc[-1])
            continue
        full = g.set_index("m").reindex(range(SESSION)).ffill().bfill()
        o, h, l, c = (full[x].to_numpy(float) for x in ("open", "high", "low", "close"))
        if g["m"].iloc[-1] < 385:
            prev_close = None
            continue
        days.append({"date": pd.Timestamp(d), "o": o, "h": h, "l": l, "c": c, "prev": prev_close})
        prev_close = float(c[-1])
    # świece 5-min i szum (średni |ruch od otwarcia| z 14 poprzednich sesji na zamknięciu każdej świecy 5-min)
    hist = []
    for dd in days:
        o5 = dd["o"][0::5]; c5 = dd["c"][4::5]
        h5 = dd["h"].reshape(-1, 5).max(1); l5 = dd["l"].reshape(-1, 5).min(1)
        dd.update(o5=o5, h5=h5, l5=l5, c5=c5)
        mv = np.abs(c5 / o5[0] - 1)
        dd["sigma"] = np.mean(hist[-14:], axis=0) if len(hist) >= 7 else None
        hist.append(mv)
    return [d for d in days if d["date"] >= pd.Timestamp(os.environ.get("CFD_START", "2019-01-01"))]


# ---------------------------------------------------------------- wykonanie zagrania na 1-min
@dataclass
class Mgmt:
    target_r: float | None          # cel w R (None = bez celu)
    be_at: float | None = None      # stop na wejście, gdy zysk dojdzie do be_at R
    trail: float | None = None      # stop kroczący: tyle R za najlepszą ceną
    trail_after: float = 0.0        # …włączany po zysku trail_after R
    time_end: int | None = None     # minuta wymuszonego wyjścia (zamknięcie tej minuty)
    part_at: float | None = None    # zamknięcie części pozycji, gdy zysk dojdzie do part_at R…
    part_frac: float = 0.5          # …takiej części
    give: float | None = None       # wyjście, gdy z najlepszego zysku oddamy taki ułamek (np. 0,5 = połowę)…
    give_after: float = 1.0         # …ale dopiero, gdy najlepszy zysk przekroczył give_after R
    hold: int | None = None         # najdłużej tyle minut od wejścia (day trading z krótszym trzymaniem)


def cost(price: float, minute: int) -> float:
    c = COST_PTS * price / REF
    return 2 * c if minute < 15 else c


def execute(d: dict, dr: int, i: int, entry: float, sd: float, mg: Mgmt, end: int = SESSION - 1,
            entry_close_only: bool = False) -> float | None:
    """Zwraca wynik w R po kosztach. i = minuta wejścia (wejście po cenie `entry` w tej minucie)."""
    if sd <= 0 or i > end:
        return None
    if mg.time_end is not None:
        end = min(end, mg.time_end)
    if mg.hold is not None:
        end = min(end, i + mg.hold)
    h, l, c = d["h"], d["l"], d["c"]
    stop = entry - dr * sd
    tgt = entry + dr * sd * mg.target_r if mg.target_r else None
    best = entry
    ex = None
    banked, left = 0.0, 1.0
    for j in range(i, end + 1):
        if j == i and entry_close_only:
            # minuta wejścia ze zlecenia oczekującego: nie wiadomo, co było przed wejściem – liczy się zamknięcie
            if dr * (c[j] - stop) <= 0 or (PESSIMISTIC and ((dr > 0 and l[j] <= stop) or (dr < 0 and h[j] >= stop))):
                ex = stop; break
            if tgt is not None and dr * (c[j] - tgt) >= 0:
                ex = tgt; break
            best = max(best, c[j]) if dr > 0 else min(best, c[j])
            continue
        if (dr > 0 and l[j] <= stop) or (dr < 0 and h[j] >= stop):
            ex = stop; break
        if tgt is not None and ((dr > 0 and h[j] >= tgt) or (dr < 0 and l[j] <= tgt)):
            ex = tgt; break
        if mg.part_at is not None and left == 1.0:
            lvl = entry + dr * mg.part_at * sd
            if (dr > 0 and h[j] >= lvl) or (dr < 0 and l[j] <= lvl):
                banked = mg.part_frac * (mg.part_at * sd - cost(lvl, j)); left = 1.0 - mg.part_frac
        if mg.give is not None:
            g0 = dr * (best - entry) / sd
            if g0 >= mg.give_after:
                floor = entry + dr * (1 - mg.give) * g0 * sd
                if (dr > 0 and l[j] <= floor) or (dr < 0 and h[j] >= floor):
                    ex = floor; break
        # aktualizacja stopu po tej minucie (działa od następnej)
        best = max(best, h[j]) if dr > 0 else min(best, l[j])
        gain = dr * (best - entry) / sd
        if mg.be_at is not None and gain >= mg.be_at:
            stop = max(stop, entry) if dr > 0 else min(stop, entry)
        if mg.trail is not None and gain >= mg.trail_after:
            ts = best - dr * mg.trail * sd
            stop = max(stop, ts) if dr > 0 else min(stop, ts)
    if ex is None:
        ex = c[end]; j = end
    move = banked + left * (dr * (ex - entry) - cost(ex, j)) - cost(entry, i)
    return move / sd


# ---------------------------------------------------------------- strategie (wejścia)
def orb_close(d, nb, mg, rng_filter=None, buf=0.0, retest=False, with_trend=False):
    """ORB z zakresu nb świec 5-min: zamknięcie świecy 5-min za zakresem (+bufor) → wejście na otwarciu następnej.
    retest: po wybiciu czekamy, aż cena wróci do granicy zakresu (zlecenie z limitem na granicy)."""
    h5, l5, c5, o5 = d["h5"], d["l5"], d["c5"], d["o5"]
    hi, lo = h5[:nb].max(), l5[:nb].min()
    r = hi - lo
    if rng_filter is not None and not rng_filter(d, r):
        return None
    for j in range(nb, 30):
        if c5[j] > hi + buf * r or c5[j] < lo - buf * r:
            dr = 1 if c5[j] > hi else -1
            if with_trend and d["prev"] and dr * (o5[0] - d["prev"]) < 0:
                return None
            if j + 1 >= 78:
                return None
            if not retest:
                e = o5[j + 1]
                return execute(d, dr, 5 * (j + 1), e, max(abs(e - (lo if dr > 0 else hi)), 0.0005 * e), mg)
            lvl = hi if dr > 0 else lo
            for m in range(5 * (j + 1), 5 * 31):
                if (dr > 0 and d["l"][m] <= lvl) or (dr < 0 and d["h"][m] >= lvl):
                    e = min(d["o"][m], lvl) if dr > 0 else max(d["o"][m], lvl)
                    return execute(d, dr, m, e, max(abs(e - (lo if dr > 0 else hi)), 0.0005 * e), mg, entry_close_only=True)
            return None
    return None


def orb_stop_entry(d, nb, mg, off_pts=0.0, off_r=0.0, sl_pts=None, tgt_pts=None, rng_filter=None, allow=None):
    """Zlecenie oczekujące za zakresem nb świec 5-min (off_pts w punktach US100 przeskalowanych, albo off_r × szerokość)."""
    hi, lo = d["h5"][:nb].max(), d["l5"][:nb].min()
    r = hi - lo
    if rng_filter is not None and not rng_filter(d, r):
        return None
    sc = d["o"][0] / REF
    off = off_pts * sc + off_r * r
    up, dn = hi + off, lo - off
    for m in range(5 * nb, 150):
        u, w = d["h"][m] >= up, d["l"][m] <= dn
        if u and w:
            return None
        if u or w:
            dr = 1 if u else -1
            if allow is not None and not allow(d, nb - 1, dr):
                return None
            e = max(d["o"][m], up) if u else min(d["o"][m], dn)
            if sl_pts is not None:
                sd = sl_pts * sc
                mg2 = Mgmt(target_r=(tgt_pts / sl_pts) if tgt_pts else mg.target_r, be_at=mg.be_at, trail=mg.trail,
                           trail_after=mg.trail_after)
            else:
                sd = max(abs(e - (lo if dr > 0 else hi)), 0.0005 * e)
                mg2 = mg
            return execute(d, dr, m, e, sd, mg2, entry_close_only=True)
    return None


def orb5(d, mg, with_trend=False):
    o5, c5, h5, l5 = d["o5"], d["c5"], d["h5"], d["l5"]
    if c5[0] == o5[0]:
        return None
    dr = 1 if c5[0] > o5[0] else -1
    if with_trend and d["prev"] and dr * (o5[0] - d["prev"]) < 0:
        return None
    e = o5[1]
    return execute(d, dr, 5, e, max(abs(e - (l5[0] if dr > 0 else h5[0])), 0.0005 * e), mg)


def gap(d, mg, min_gap=0.003, max_gap=None):
    p = d["prev"]
    if not p:
        return None
    g = d["o"][0] / p - 1
    if abs(g) < min_gap or (max_gap and abs(g) > max_gap):
        return None
    e = d["o5"][1]
    if (e - p) * g <= 0:
        return None
    dr = -1 if g > 0 else 1
    return execute(d, dr, 5, e, abs(e - p), mg, end=59)


def mom(d, mg, start=360, stop_pct=0.004):
    p = d["prev"]
    if not p:
        return None
    r1 = d["c"][29] / p - 1
    if r1 == 0:
        return None
    e = d["o"][start]
    return execute(d, 1 if r1 > 0 else -1, start, e, stop_pct * e, mg)


def noise(d, mg=None, band_mult=1.0, step=30, hard_stop=None, allow=None):
    """Wyjście z szumu. mg – dodatkowe zarządzanie (stop na zero / kroczący) liczone w R = odległość do linii."""
    sig, p = d["sigma"], d["prev"]
    if sig is None or not p:
        return None
    o5, c5, h5, l5 = d["o5"], d["c5"], d["h5"], d["l5"]
    op = o5[0]
    up_b, lo_b = max(op, p), min(op, p)
    tp = (h5 + l5 + c5) / 3
    vwap = np.cumsum(tp) / np.arange(1, 79)
    total = 0.0
    pos = None
    k_step = step // 5
    for j in range(5, 77):
        if mg is not None and mg.time_end is not None and 5 * (j + 1) >= mg.time_end:
            if pos is not None:            # wyjście o stałej godzinie
                dr, e, i0, sd = pos[:4]
                lf = pos[6] if len(pos) > 6 else 1.0
                x = d["o"][mg.time_end]
                total += (lf * (dr * (x - e) - cost(x, mg.time_end)) - cost(e, i0)) / sd
                pos = None
            break
        if (j + 1) % k_step:
            continue
        upper, lower = up_b * (1 + band_mult * sig[j]), lo_b * (1 - band_mult * sig[j])
        if pos is not None:
            dr, e, i0, sd, stop, best = pos[:6]
            line = max(upper, vwap[j]) if dr > 0 else min(lower, vwap[j])
            if (dr > 0 and c5[j] < line) or (dr < 0 and c5[j] > line):
                x = o5[j + 1]
                lf = pos[6] if len(pos) > 6 else 1.0
                total += (lf * (dr * (x - e) - cost(x, 5 * (j + 1))) - cost(e, i0)) / sd
                pos = None
        if pos is None and (c5[j] > upper or c5[j] < lower) and (allow is None or allow(d, j, 1 if c5[j] > upper else -1)):
            dr = 1 if c5[j] > upper else -1
            line = max(upper, vwap[j]) if dr > 0 else min(lower, vwap[j])
            e = o5[j + 1]
            sd = max(abs(e - line), 0.002 * e)
            pos = [dr, e, 5 * (j + 1), sd, None, e]
        # stop wewnątrz 30 min (opcjonalny): sprawdzany na minutach do następnej decyzji
        if pos is not None and (mg is not None or hard_stop):
            dr, e, i0, sd, stop, best = pos[:6]
            if stop is None:
                stop = e - dr * (hard_stop or 1e9) * sd
            out = None
            for m in range(max(i0, 5 * (j + 1)), min(5 * (j + 1 + k_step), SESSION - 5)):
                if (dr > 0 and d["l"][m] <= stop) or (dr < 0 and d["h"][m] >= stop):
                    out = (stop, m); break
                if mg is not None and mg.time_end is not None and m >= mg.time_end:
                    out = (d["c"][m], m); break
                if mg is not None and mg.hold is not None and m >= i0 + mg.hold:
                    out = (d["c"][m], m); break
                if mg is not None and mg.part_at is not None and len(pos) == 6:
                    lvl = e + dr * mg.part_at * sd
                    if (dr > 0 and d["h"][m] >= lvl) or (dr < 0 and d["l"][m] <= lvl):
                        total += mg.part_frac * (mg.part_at * sd - cost(lvl, m)) / sd
                        pos.append(1.0 - mg.part_frac)
                if mg is not None and mg.give is not None:
                    g0 = dr * (best - e) / sd
                    if g0 >= mg.give_after:
                        fl = e + dr * (1 - mg.give) * g0 * sd
                        if (dr > 0 and d["l"][m] <= fl) or (dr < 0 and d["h"][m] >= fl):
                            out = (fl, m); break
                best = max(best, d["h"][m]) if dr > 0 else min(best, d["l"][m])
                gain = dr * (best - e) / sd
                if mg is not None and mg.be_at is not None and gain >= mg.be_at:
                    stop = max(stop, e) if dr > 0 else min(stop, e)
                if mg is not None and mg.trail is not None and gain >= mg.trail_after:
                    ts = best - dr * mg.trail * sd
                    stop = max(stop, ts) if dr > 0 else min(stop, ts)
            if out:
                lf = pos[6] if len(pos) > 6 else 1.0
                total += (lf * (dr * (out[0] - e) - cost(out[0], out[1])) - cost(e, i0)) / sd
                pos = None
                if mg is not None and mg.time_end is not None:
                    break
            else:
                pos[4], pos[5] = stop, best
    if pos is not None:
        dr, e, i0, sd = pos[:4]
        lf = pos[6] if len(pos) > 6 else 1.0
        x = d["c"][SESSION - 1]
        total += (lf * (dr * (x - e) - cost(x, SESSION - 1)) - cost(e, i0)) / sd
        pos = None
    return total if total != 0 else None


# ---------------------------------------------------------------- ocena
def evaluate(days, fn):
    rows = []
    for d in days:
        r = fn(d)
        if r is not None:
            rows.append((d["date"], r))
    s = pd.Series([r for _, r in rows], index=[t for t, _ in rows], dtype=float)
    out = {}
    for name, part in (("19-22", s[s.index < "2023-01-01"]), ("23-26", s[s.index >= "2023-01-01"])):
        n = len(part)
        m = part.mean() if n else np.nan
        t = m / (part.std(ddof=1) / np.sqrt(n)) if n > 2 and part.std() > 0 else np.nan
        out[name] = (n, m, t)
    return out


def fmt(res):
    return "  ".join(f"{k}: n={n:4d} {m:+.3f}R t={t:+.2f}" for k, (n, m, t) in res.items())


def main(path):
    days = load(path)
    print(f"sesji: {len(days)} ({days[0]['date']:%Y-%m-%d} – {days[-1]['date']:%Y-%m-%d})\n")
    # filtr wąskiego zakresu: szerokość zakresu < mediana z 20 poprzednich sesji (liczona po kolei)
    hist_r: dict[int, list[float]] = {3: [], 6: []}
    narrow = {}
    for d in days:
        for nb in (3, 6):
            r = d["h5"][:nb].max() - d["l5"][:nb].min()
            hs = hist_r[nb][-20:]
            narrow[(id(d), nb)] = (len(hs) >= 10, r / d["o"][0] < np.median(hs) if hs else False)
            hist_r[nb].append(r / d["o"][0])

    def is_narrow(nb):
        return lambda d, r: narrow[(id(d), nb)][0] and narrow[(id(d), nb)][1]

    def is_wide(nb):
        return lambda d, r: narrow[(id(d), nb)][0] and not narrow[(id(d), nb)][1]

    base_mg = {"orb5": Mgmt(10), "orb15": Mgmt(2), "orb30": Mgmt(2), "gap": Mgmt(1.0), "mom": Mgmt(None)}
    mgs = {
        "bazowo": None,
        "stop na zero po +1R": dict(be_at=1.0),
        "stop na zero po +0,5R": dict(be_at=0.5),
        "kroczący 1R": dict(trail=1.0),
        "kroczący 1R od +1R": dict(trail=1.0, trail_after=1.0),
        "kroczący 0,5R od +1R": dict(trail=0.5, trail_after=1.0),
        "bez celu + kroczący 1R od +1R": dict(target_r=None, trail=1.0, trail_after=1.0),
        "bez celu + kroczący 2R": dict(target_r=None, trail=2.0),
        "cel 1R": dict(target_r=1.0),
        "cel 1,5R": dict(target_r=1.5),
        "cel 3R": dict(target_r=3.0),
        "bez celu (do końca sesji)": dict(target_r=None),
    }

    def mk(key, extra):
        b = base_mg[key]
        if extra is None:
            return b
        kw = dict(target_r=b.target_r, be_at=None, trail=None, trail_after=0.0)
        kw.update(extra)
        return Mgmt(**kw)

    print("=== ORB 5 ===")
    for name, ex in mgs.items():
        print(f"{name:32s}", fmt(evaluate(days, lambda d: orb5(d, mk("orb5", ex)))))
    print(f"{'tylko zgodnie z luką otwarcia':32s}", fmt(evaluate(days, lambda d: orb5(d, base_mg['orb5'], with_trend=True))))

    for key, nb in (("orb15", 3), ("orb30", 6)):
        print(f"\n=== {key.upper()} ===")
        for name, ex in mgs.items():
            print(f"{name:32s}", fmt(evaluate(days, lambda d: orb_close(d, nb, mk(key, ex)))))
        b = base_mg[key]
        print(f"{'wejście: zlecenie na granicy':32s}", fmt(evaluate(days, lambda d: orb_stop_entry(d, nb, b))))
        print(f"{'wejście: 10% zakresu za granicą':32s}", fmt(evaluate(days, lambda d: orb_stop_entry(d, nb, b, off_r=0.1))))
        print(f"{'wejście: bufor 10% + zamknięcie':32s}", fmt(evaluate(days, lambda d: orb_close(d, nb, b, buf=0.1))))
        print(f"{'wejście: powrót do granicy':32s}", fmt(evaluate(days, lambda d: orb_close(d, nb, b, retest=True))))
        print(f"{'filtr: wąski zakres':32s}", fmt(evaluate(days, lambda d: orb_close(d, nb, b, rng_filter=is_narrow(nb)))))
        print(f"{'filtr: szeroki zakres':32s}", fmt(evaluate(days, lambda d: orb_close(d, nb, b, rng_filter=is_wide(nb)))))
        print(f"{'filtr: zgodnie z luką otwarcia':32s}", fmt(evaluate(days, lambda d: orb_close(d, nb, b, with_trend=True))))

    print("\n=== ORB 15 dynamiczne (5 pkt za zakresem, cel 15, stop 15 – w pkt przy indeksie 28 000) ===")
    for sl in (10, 15, 20, 30):
        for tg in (15, 30):
            print(f"{f'stop {sl} pkt, cel {tg} pkt':32s}", fmt(evaluate(days, lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=sl, tgt_pts=tg))))
    for off in (0, 10, 20):
        print(f"{f'odstęp {off} pkt, stop 15, cel 15':32s}", fmt(evaluate(days, lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=off, sl_pts=15, tgt_pts=15))))
    print(f"{'stop 15, cel 15, zero po +10 pkt':32s}", fmt(evaluate(days, lambda d: orb_stop_entry(d, 3, Mgmt(None, be_at=10 / 15), off_pts=5, sl_pts=15, tgt_pts=15))))

    print("\n=== Luka ===")
    for name, ex in list(mgs.items())[:6]:
        print(f"{name:32s}", fmt(evaluate(days, lambda d: gap(d, mk("gap", ex)))))
    for mg_, mx in ((0.003, 0.01), (0.005, None), (0.002, None)):
        print(f"{f'luka od {mg_:.1%}' + (f' do {mx:.0%}' if mx else ''):32s}", fmt(evaluate(days, lambda d: gap(d, base_mg['gap'], mg_, mx))))

    print("\n=== Momentum ===")
    for sp in (0.002, 0.004, 0.008):
        print(f"{f'stop {sp:.1%}':32s}", fmt(evaluate(days, lambda d: mom(d, Mgmt(None), stop_pct=sp))))
    print(f"{'stop 0,4% + zero po +0,5R':32s}", fmt(evaluate(days, lambda d: mom(d, Mgmt(None, be_at=0.5)))))
    print(f"{'wejście 15:00 NY':32s}", fmt(evaluate(days, lambda d: mom(d, Mgmt(None), start=330))))

    print("\n=== Szum ===")
    print(f"{'bazowo':32s}", fmt(evaluate(days, lambda d: noise(d))))
    for bm in (0.8, 1.2, 1.5):
        print(f"{f'pasmo × {bm}':32s}", fmt(evaluate(days, lambda d: noise(d, band_mult=bm))))
    print(f"{'decyzje co 15 min':32s}", fmt(evaluate(days, lambda d: noise(d, step=15))))
    print(f"{'decyzje co 60 min':32s}", fmt(evaluate(days, lambda d: noise(d, step=60))))
    print(f"{'stop twardy 1R':32s}", fmt(evaluate(days, lambda d: noise(d, hard_stop=1.0))))
    print(f"{'stop na zero po +1R':32s}", fmt(evaluate(days, lambda d: noise(d, Mgmt(None, be_at=1.0)))))
    print(f"{'kroczący 1R od +1R':32s}", fmt(evaluate(days, lambda d: noise(d, Mgmt(None, trail=1.0, trail_after=1.0)))))




# ---------------------------------------------------------------- etap 2: kandydaci
def stage2(path):
    """Kandydaci z etapu 1: sąsiednie ustawienia, koszty 1,5–3×, wynik rok po roku i poprawka na liczbę prób."""
    global COST_PTS
    days = load(path)
    cands = {
        "Szum bazowo": lambda d: noise(d),
        "Szum + stop 0,75R": lambda d: noise(d, hard_stop=0.75),
        "Szum + stop 1R": lambda d: noise(d, hard_stop=1.0),
        "Szum + stop 1,5R": lambda d: noise(d, hard_stop=1.5),
        "ORB 30 bazowo": lambda d: orb_close(d, 6, Mgmt(2)),
        "ORB 30 zlecenie na granicy": lambda d: orb_stop_entry(d, 6, Mgmt(2)),
        "ORB 30 zlecenie na granicy, cel 3R": lambda d: orb_stop_entry(d, 6, Mgmt(3)),
        "ORB 15 bazowo": lambda d: orb_close(d, 3, Mgmt(2)),
        "ORB 15 zlecenie na granicy": lambda d: orb_stop_entry(d, 3, Mgmt(2)),
        "ORB 15 dyn. 5/15/15 (obecne)": lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=15, tgt_pts=15),
        "ORB 15 dyn. stop 8, cel 30": lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=8, tgt_pts=30),
        "ORB 15 dyn. stop 10, cel 30": lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=10, tgt_pts=30),
        "ORB 15 dyn. stop 12, cel 30": lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=12, tgt_pts=30),
        "ORB 15 dyn. stop 10, cel 25": lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=10, tgt_pts=25),
        "ORB 15 dyn. stop 10, cel 40": lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=10, tgt_pts=40),
        "ORB 15 dyn. stop 10, cel 60": lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=10, tgt_pts=60),
        "ORB 15 dyn. odstęp 0, stop 10, cel 30": lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=0, sl_pts=10, tgt_pts=30),
        "ORB 15 dyn. stop 10, cel 30, kroczący od +15": lambda d: orb_stop_entry(d, 3, Mgmt(None, trail=1.0, trail_after=1.5), off_pts=5, sl_pts=10, tgt_pts=30),
        "ORB 5 bazowo (cel 10R)": lambda d: orb5(d, Mgmt(10)),
        "ORB 5 bez celu": lambda d: orb5(d, Mgmt(None)),
    }
    N_TESTS = 110      # tyle wariantów sprawdziliśmy łącznie w etapach 1–2
    from math import erf, sqrt
    for name, fn in cands.items():
        line = []
        for mult in (1.0, 1.5, 2.0, 3.0):
            COST_PTS = BASE_COST * mult
            rows = [(d["date"], fn(d)) for d in days]
            s = pd.Series([r for _, r in rows if r is not None], index=[t for t, r in rows if r is not None], dtype=float)
            t = s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))
            if mult == 1.0:
                yr = s.groupby(s.index.year).mean()
                p = 1 - 0.5 * (1 + erf(t / sqrt(2)))
                p_adj = min(1.0, p * N_TESTS)
                yrs = " ".join(f"{y % 100:02d}:{v:+.2f}" for y, v in yr.items())
                line.append(f"n={len(s)} {s.mean():+.3f}R t={t:+.2f} p(popr.)={p_adj:.2f} | lata {yrs}")
            else:
                line.append(f"koszty×{mult}: {s.mean():+.3f}R")
        COST_PTS = BASE_COST
        print(f"{name:44s}", " | ".join(line))


# ---------------------------------------------------------------- etap 3 (23.12.2026): stop podążający w Szumie, odporność ORB 10/40
def _line(s: pd.Series) -> str:
    from math import erf, sqrt
    t = s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))
    a, b = s[s.index < "2023-01-01"], s[s.index >= "2023-01-01"]
    yr = s.groupby(s.index.year).mean()
    neg = int((yr < 0).sum())
    p = 1 - 0.5 * (1 + erf(t / sqrt(2)))
    return (f"n={len(s):4d} {s.mean():+.3f}R t={t:+.2f} p1={p:.3f} | 19-22 {a.mean():+.3f} 23-26 {b.mean():+.3f}"
            f" | lat na minusie {neg}/{len(yr)}")


def stage3(path):
    global COST_PTS, PESSIMISTIC
    days = load(path)

    def ser(fn):
        rows = [(d["date"], fn(d)) for d in days]
        return pd.Series([r for _, r in rows if r is not None], index=[t for t, r in rows if r is not None], dtype=float)

    print(f"sesji: {len(days)}\n\n=== Szum + stop 1R (obecny noise1r) z różnym stopem podążającym ===")
    noise_v = {
        "bez podążania (obecny)": None,
        "stop na zero po +1R": Mgmt(None, be_at=1.0),
        "podążający 1R od razu": Mgmt(None, trail=1.0),
        "podążający 1R od +1R": Mgmt(None, trail=1.0, trail_after=1.0),
        "podążający 0,5R od +1R": Mgmt(None, trail=0.5, trail_after=1.0),
        "podążający 1,5R od +1,5R": Mgmt(None, trail=1.5, trail_after=1.5),
        "podążający 1R od +2R": Mgmt(None, trail=1.0, trail_after=2.0),
        "podążający 2R od +2R": Mgmt(None, trail=2.0, trail_after=2.0),
    }
    for name, mg in noise_v.items():
        out = []
        for mult in (1.0, 2.0, 3.0):
            COST_PTS = BASE_COST * mult
            s = ser(lambda d: noise(d, mg, hard_stop=1.0))
            out.append(_line(s) if mult == 1.0 else f"koszty×{mult:.0f}: {s.mean():+.3f}R")
        COST_PTS = BASE_COST
        print(f"{name:28s}", " | ".join(out))

    print("\n=== ORB 15 dyn.: sąsiednie ustawienia (odstęp 5 pkt) ===")
    for sl in (8, 9, 10, 11, 12):
        for tg in (35, 40, 45):
            print(f"{f'stop {sl}, cel {tg}':28s}", _line(ser(lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=sl, tgt_pts=tg))))
    for off in (3, 7):
        print(f"{f'odstęp {off}, stop 10, cel 40':28s}", _line(ser(lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=off, sl_pts=10, tgt_pts=40))))

    print("\n=== ORB 15 dyn. 10/40: koszty i poślizg (koszt na stronę w pkt: 1 = spread 0,5 + poślizg 0,5) ===")
    fn = lambda d: orb_stop_entry(d, 3, Mgmt(None), off_pts=5, sl_pts=10, tgt_pts=40)
    for c in (1.0, 1.5, 2.0, 3.0):
        COST_PTS = BASE_COST * c
        print(f"{f'koszt {c} pkt/stronę':28s}", _line(ser(fn)))
    COST_PTS = BASE_COST
    PESSIMISTIC = True
    print(f"{'minuta wejścia: stop po high/low':28s}", _line(ser(fn)))
    print(f"{'  … i koszt 2 pkt/stronę':28s}", end=" ")
    COST_PTS = 2 * BASE_COST
    print(_line(ser(fn)))
    COST_PTS = BASE_COST
    PESSIMISTIC = False


# ---------------------------------------------------------------- etap 4 (24.12.2026): ten sam test odporności dla pozostałych strategii CFD
def stage4(path):
    global COST_PTS
    days = load(path)

    def ser(fn):
        rows = [(d["date"], fn(d)) for d in days]
        return pd.Series([r for _, r in rows if r is not None], index=[t for t, r in rows if r is not None], dtype=float)

    def row(name, fn):
        global COST_PTS
        out = []
        for mult in (1.0, 2.0, 3.0):
            COST_PTS = BASE_COST * mult
            s = ser(fn)
            out.append(_line(s) if mult == 1.0 else f"koszty×{mult:.0f}: {s.mean():+.3f}R")
        COST_PTS = BASE_COST
        print(f"{name:34s}", " | ".join(out), flush=True)

    trails = {
        "": None,
        " + podążający 1R od +1R": dict(trail=1.0, trail_after=1.0),
        " + podążający 1R od +2R": dict(trail=1.0, trail_after=2.0),
        " + stop na zero po +1R": dict(be_at=1.0),
    }
    print(f"sesji: {len(days)}")
    print("\n=== ORB 5 (obecnie cel 10R) ===")
    for tr in (5, 10, 15):
        for k, ex in trails.items():
            row(f"cel {tr}R{k}", lambda d: orb5(d, Mgmt(tr, **(ex or {}))))
    for key, nb in (("ORB 15 (cel 2R)", 3), ("ORB 30 (cel 2R)", 6)):
        print(f"\n=== {key} ===")
        for tr in (1.5, 2.0, 2.5):
            for k, ex in trails.items():
                row(f"cel {tr}R{k}", lambda d: orb_close(d, nb, Mgmt(tr, **(ex or {}))))
    print("\n=== ORB 30 zlecenie na granicy (cel 2R) ===")
    for tr in (1.5, 2.0, 2.5):
        for k, ex in trails.items():
            row(f"cel {tr}R{k}", lambda d: orb_stop_entry(d, 6, Mgmt(tr, **(ex or {}))))
    print("\n=== Luka (od 0,3%, cel 1R, do 60 min) ===")
    for mg_ in (0.002, 0.003, 0.004):
        for tr in (0.75, 1.0, 1.25):
            row(f"luka od {mg_:.1%}, cel {tr}R", lambda d: gap(d, Mgmt(tr), mg_))
    row("luka od 0,3%, cel 1R + na zero po 0,5R", lambda d: gap(d, Mgmt(1.0, be_at=0.5)))
    print("\n=== Momentum (wejście 15:30 NY, stop 0,4%) ===")
    for sp in (0.003, 0.004, 0.005):
        for st_ in (330, 360):
            row(f"stop {sp:.1%}, wejście {'15:00' if st_ == 330 else '15:30'}", lambda d: mom(d, Mgmt(None), start=st_, stop_pct=sp))
    row("stop 0,4% + podążający 1R od +1R", lambda d: mom(d, Mgmt(None, trail=1.0, trail_after=1.0)))
    print("\n=== Szum (bez stopu, dla porównania) ===")
    for bm in (0.9, 1.0, 1.1):
        row(f"pasmo × {bm}", lambda d: noise(d, band_mult=bm))


# ---------------------------------------------------------------- etap 5 (24.12.2026): jak nie oddawać zysku w trakcie sesji
def _risk_line(s: pd.Series) -> str:
    eq = s.cumsum()
    dd = (eq - eq.cummax()).min()
    day = s.groupby(s.index).sum()
    t = s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))
    a, b = s[s.index < "2023-01-01"], s[s.index >= "2023-01-01"]
    return (f"n={len(s):4d} {s.mean():+.3f}R t={t:+.2f} | wahania {s.std():.2f}R | największe obsunięcie {dd:+.0f}R"
            f" | trafne {(s > 0).mean():.0%} | 19-22 {a.mean():+.3f} 23-26 {b.mean():+.3f}")


def stage5(path):
    global COST_PTS
    days = load(path)

    def ser(fn):
        rows = [(d["date"], fn(d)) for d in days]
        return pd.Series([r for _, r in rows if r is not None], index=[t for t, r in rows if r is not None], dtype=float)

    def row(name, fn):
        global COST_PTS
        s = ser(fn)
        COST_PTS = 2 * BASE_COST
        s2 = ser(fn)
        COST_PTS = BASE_COST
        print(f"{name:40s}", _risk_line(s), f"| koszty×2: {s2.mean():+.3f}R", flush=True)

    exits = {
        "obecne wyjście": {},
        "połowa na +1R, reszta dalej": dict(part_at=1.0),
        "połowa na +1,5R, reszta dalej": dict(part_at=1.5),
        "połowa na +2R, reszta dalej": dict(part_at=2.0),
        "oddanie 50% zysku po +1R": dict(give=0.5, give_after=1.0),
        "oddanie 50% zysku po +2R": dict(give=0.5, give_after=2.0),
        "oddanie 33% zysku po +2R": dict(give=0.33, give_after=2.0),
        "połowa na +1R + oddanie 50% po +2R": dict(part_at=1.0, give=0.5, give_after=2.0),
    }
    print(f"sesji: {len(days)}\n\n=== Szum + stop 1R ===")
    for name, kw in exits.items():
        row(name, lambda d: noise(d, Mgmt(None, **kw) if kw else None, hard_stop=1.0))
    for te, lab in ((270, "14:00"), (330, "15:00"), (360, "15:30")):
        row(f"wyjście najpóźniej {lab} NY", lambda d: noise(d, Mgmt(None, time_end=te), hard_stop=1.0))
    for key, fn in (("ORB 30 zlecenie na granicy (cel 2R)", lambda d, mg: orb_stop_entry(d, 6, mg)),
                    ("ORB 15 (cel 2R)", lambda d, mg: orb_close(d, 3, mg))):
        print(f"\n=== {key} ===")
        for name, kw in exits.items():
            row(name, lambda d: fn(d, Mgmt(2, **kw)))
        for name, kw in (("bez celu, połowa na +1R, oddanie 50% po +2R", dict(part_at=1.0, give=0.5, give_after=2.0)),
                         ("bez celu, oddanie 50% po +2R", dict(give=0.5, give_after=2.0))):
            row(name, lambda d: fn(d, Mgmt(None, **kw)))
        for te, lab in ((120, "11:30"), (240, "13:30")):
            row(f"wyjście najpóźniej {lab} NY", lambda d: fn(d, Mgmt(2, time_end=te)))


def stage6(path):
    """Day trading z krótszym trzymaniem (27.12.2026, prośba właściciela): wyjście najpóźniej po 1, 2, 3 h od wejścia."""
    global COST_PTS
    days = load(path)

    def ser(fn):
        rows = [(d["date"], fn(d)) for d in days]
        return pd.Series([r for _, r in rows if r is not None], index=[t for t, r in rows if r is not None], dtype=float)

    def row(name, fn):
        global COST_PTS
        s = ser(fn)
        out = []
        for mult in (2.0, 3.0):
            COST_PTS = BASE_COST * mult
            out.append(ser(fn).mean())
        COST_PTS = BASE_COST
        print(f"{name:34s}", _risk_line(s), f"| koszty×2: {out[0]:+.3f}R | koszty×3: {out[1]:+.3f}R", flush=True)

    print(f"sesji: {len(days)}")
    holds = ((None, "do końca sesji (obecnie)"), (60, "najdłużej 1 h"), (90, "najdłużej 1,5 h"),
             (120, "najdłużej 2 h"), (180, "najdłużej 3 h"))
    print("\n=== Szum + stop 1R ===")
    for h, lab in holds:
        row(lab, lambda d: noise(d, Mgmt(None, hold=h) if h else None, hard_stop=1.0))
    print("\n=== Szum + ochrona (oddanie 50% po +2R) ===")
    for h, lab in holds:
        row(lab, lambda d: noise(d, Mgmt(None, give=0.5, give_after=2.0, hold=h), hard_stop=1.0))
    for key, fn in (("ORB 30 zlecenie na granicy (cel 2R)", lambda d, mg: orb_stop_entry(d, 6, mg)),
                    ("ORB 15 (cel 2R)", lambda d, mg: orb_close(d, 3, mg))):
        print(f"\n=== {key} ===")
        for h, lab in holds:
            row(lab, lambda d: fn(d, Mgmt(2, hold=h)))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[2] == "etap6":
        stage6(sys.argv[1]); sys.exit()
    if len(sys.argv) > 2 and sys.argv[2] == "etap5":
        stage5(sys.argv[1]); sys.exit()
    if len(sys.argv) > 2 and sys.argv[2] == "etap4":
        stage4(sys.argv[1]); sys.exit()
    if len(sys.argv) > 2 and sys.argv[2] == "etap3":
        stage3(sys.argv[1]); sys.exit()
    src = sys.argv[1] if len(sys.argv) > 1 else "/tmp/nas1m.parquet"
    stage2(src) if len(sys.argv) > 2 and sys.argv[2] == "etap2" else main(src)
