"""Momentum z EMA 14 / 50 / 200 na US100 (prośba właściciela 27.12.2026) – test odporności jak w cfd_polish.py.

Zasady ustalone PRZED testem (żadnych zmian po obejrzeniu wyników):
- świece 5-min (albo 15-min) tylko z sesji 9:30–16:00 NY, średnie liczone ciągiem przez kolejne sesje;
- kierunek: long, gdy zamknięcie > EMA 200 i EMA 14 > EMA 50 > EMA 200; short odwrotnie;
- P (cofnięcie): w trendzie świeca dotyka EMA 14 (low ≤ EMA 14 dla longa) i zamyka się po stronie trendu → wejście
  na otwarciu następnej świecy; stop 1,5 × ATR(14) tej skali; cel 2R  (P-2R) albo wyjście, gdy EMA 14 przetnie EMA 50 (P-X);
- K (przecięcie): EMA 14 przecina EMA 50 w kierunku EMA 200 → wejście na otwarciu następnej świecy, stop 1,5 × ATR,
  wyjście na przecięciu w drugą stronę;
- bez wejść w pierwszych 15 min i po 15:30 NY, jedno zagranie naraz, najwyżej 3 na sesję, wszystko zamykane na koniec sesji;
- filtr EMA dla istniejących: Szum + stop i ORB 30 zlec. tylko w kierunku trendu (5-min: zamknięcie vs EMA 200 i EMA 50 vs EMA 200).
Sprawdzanych wariantów: 6 nowych (P-2R, P-X, K × 5-min/15-min) + 2 filtry = 8. Sąsiednie ustawienia (ATR 1,0 / 2,0,
cel 1,5R / 2,5R) tylko dla wariantu, który wypadnie najlepiej. Koszty 1×/2×/3× jak w etapie 4.
"""
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import cfd_polish as CP  # noqa: E402


def ema(x, n):
    a = 2 / (n + 1)
    out = np.empty_like(x)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def prep(days, k):
    """Średnie i ATR na świecach k-min (ciągiem przez sesje). Do każdego dnia: e14, e50, e200, atr, o/h/l/c skali k."""
    nb = CP.SESSION // k
    O, H, L, C = [], [], [], []
    for d in days:
        O.append(d["o"][0::k][:nb]); C.append(d["c"][k - 1::k][:nb])
        H.append(d["h"][: nb * k].reshape(-1, k).max(1)); L.append(d["l"][: nb * k].reshape(-1, k).min(1))
    o, h, l, c = (np.concatenate(x) for x in (O, H, L, C))
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    e14, e50, e200, atr = ema(c, 14), ema(c, 50), ema(c, 200), ema(tr, 14)
    for i, d in enumerate(days):
        sl = slice(i * nb, (i + 1) * nb)
        d[f"k{k}"] = dict(o=o[sl], h=h[sl], l=l[sl], c=c[sl], e14=e14[sl], e50=e50[sl], e200=e200[sl], atr=atr[sl], warm=i >= 3)


def trend(z, j):
    if z["c"][j] > z["e200"][j] and z["e14"][j] > z["e50"][j] > z["e200"][j]:
        return 1
    if z["c"][j] < z["e200"][j] and z["e14"][j] < z["e50"][j] < z["e200"][j]:
        return -1
    return 0


def ema_strat(d, k, kind, atr_m=1.5, tgt=2.0):
    z = d[f"k{k}"]
    if not z["warm"]:
        return None
    nb = len(z["c"])
    total, n, j = 0.0, 0, 0
    first, last = max(1, 15 // k), (CP.SESSION - 30) // k   # bez wejść w pierwszych 15 min i po 15:30
    while j < nb - 1 and n < 3:
        if j < max(first - 1, 1) or j >= last:
            j += 1; continue
        dr = 0
        if kind == "K":
            up = z["e14"][j] > z["e50"][j] and z["e14"][j - 1] <= z["e50"][j - 1]
            dn = z["e14"][j] < z["e50"][j] and z["e14"][j - 1] >= z["e50"][j - 1]
            if up and z["c"][j] > z["e200"][j]: dr = 1
            if dn and z["c"][j] < z["e200"][j]: dr = -1
        else:
            t = trend(z, j)
            if t > 0 and z["l"][j] <= z["e14"][j] and z["c"][j] > z["e14"][j]: dr = 1
            if t < 0 and z["h"][j] >= z["e14"][j] and z["c"][j] < z["e14"][j]: dr = -1
        if not dr:
            j += 1; continue
        i = (j + 1) * k                       # minuta wejścia (otwarcie następnej świecy)
        e, sd = d["o"][i], atr_m * z["atr"][j]
        # wyjście na przecięciu (P-X, K): minuta zamknięcia świecy, na której EMA 14 przecięła EMA 50 przeciwnie
        end, jx = CP.SESSION - 1, nb - 1
        if kind in ("K", "PX"):
            for q in range(j + 1, nb):
                if dr * (z["e14"][q] - z["e50"][q]) < 0:
                    end, jx = min((q + 1) * k, CP.SESSION - 1), q; break
        mg = CP.Mgmt(tgt if kind == "P2" else None)
        r = CP.execute(d, dr, i, e, sd, mg, end=end)
        if kind != "K" and kind != "PX":
            # P-2R: następne wejście dopiero po faktycznym wyjściu (stop, cel albo koniec sesji) – uwaga recenzenta 27.12
            stop, tg, xm = e - dr * sd, e + dr * sd * tgt, end
            for mm in range(i, end + 1):
                if (dr > 0 and (d["l"][mm] <= stop or d["h"][mm] >= tg)) or (dr < 0 and (d["h"][mm] >= stop or d["l"][mm] <= tg)):
                    xm = mm; break
            jx = xm // k
        if r is None:
            break
        total += r; n += 1
        # następne wejście dopiero po wyjściu: szacunek – po świecy przecięcia albo po stop/celu (sprawdzamy od jx lub j+3)
        j = jx + 1
    return total if n else None


def allow5(d, j, dr):
    z = d["k5"]
    if not z["warm"]:
        return False
    t = 1 if (z["c"][j] > z["e200"][j] and z["e50"][j] > z["e200"][j]) else -1 if (z["c"][j] < z["e200"][j] and z["e50"][j] < z["e200"][j]) else 0
    return t == dr


def main(path):
    days = CP.load(path)
    for k in (5, 15):
        prep(days, k)
    print(f"sesji: {len(days)}  ({days[0]['date'].date()} – {days[-1]['date'].date()})")

    def ser(fn):
        rows = [(d["date"], fn(d)) for d in days]
        return pd.Series([r for _, r in rows if r is not None], index=[t for t, r in rows if r is not None], dtype=float)

    def row(name, fn):
        out = []
        for mult in (1.0, 2.0, 3.0):
            CP.COST_PTS = CP.BASE_COST * mult
            s = ser(fn)
            out.append(CP._line(s) if mult == 1.0 else f"koszty×{mult:.0f}: {s.mean():+.3f}R")
        CP.COST_PTS = CP.BASE_COST
        print(f"{name:40s}", " | ".join(out), flush=True)

    print("\n=== Nowe: momentum z EMA 14/50/200 (wynik w R na sesję z zagraniem) ===")
    for k in (5, 15):
        row(f"P-2R cofnięcie do EMA14, cel 2R, {k}m", lambda d: ema_strat(d, k, "P2"))
        row(f"P-X cofnięcie, wyjście na przecięciu, {k}m", lambda d: ema_strat(d, k, "PX"))
        row(f"K przecięcie 14/50 z EMA200, {k}m", lambda d: ema_strat(d, k, "K"))
    print("\n=== Filtr EMA dla istniejących ===")
    row("Szum + stop (bez filtra)", lambda d: CP.noise(d, hard_stop=1.0))
    row("Szum + stop, tylko z trendem EMA", lambda d: CP.noise(d, hard_stop=1.0, allow=allow5))
    row("ORB 30 zlec. (bez filtra)", lambda d: CP.orb_stop_entry(d, 6, CP.Mgmt(2.0)))
    row("ORB 30 zlec., tylko z trendem EMA", lambda d: CP.orb_stop_entry(d, 6, CP.Mgmt(2.0), allow=allow5))
    if len(sys.argv) > 2:
        kind, k = sys.argv[2], int(sys.argv[3])
        print(f"\n=== Sąsiednie ustawienia: {kind} {k}m ===")
        for am in (1.0, 1.5, 2.0):
            for tg in ((1.5, 2.0, 2.5) if kind == "P2" else (None,)):
                row(f"ATR×{am}" + (f", cel {tg}R" if tg else ""), lambda d: ema_strat(d, k, kind, am, tg or 2.0))


if __name__ == "__main__":
    main(sys.argv[1])
