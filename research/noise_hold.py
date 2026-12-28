"""Szum z wejściem, gdy cena utrzyma się za linią przez N minut (prośba właściciela 28.12.2026).

    python research/noise_hold.py <plik 1-min jak w cfd_polish.py>

Zasady ustalone PRZED testem:
- główny wariant: dwa kolejne zamknięcia świec 5-min (10 minut) za linią Szumu, każde względem linii ze swojej godziny →
  wejście na otwarciu następnej świecy, o dowolnej porze od 10:00 NY (tak jak dziś najwcześniej);
- wyjście bez zmian: co 30 min zegarowo, gdy zamknięcie wróci za linię/VWAP; stop 1R i koszty jak dotąd;
- po wyjściu z pozycji 10 minut liczy się od nowa;
- warianty kontrolne: 5/15/20/30 min utrzymania (czy 10 to nie przypadek), ścisłe 10 minut (cała cena za linią, także knoty),
  wyjście też po 10 minutach po drugiej stronie oraz 10 minut tylko jako dodatkowy filtr przy sprawdzaniu co 30 min.
Kolumna „różnica” porównuje te same sesje (sesja bez zagrania = 0 R) z obecną zasadą; t od ok. ±2 to różnica trudna do
wytłumaczenia przypadkiem (przy 8 wariantach próg powinien być wyższy, ok. 2,7).
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfd_polish as CP  # noqa: E402


def noise_hold(d, bars=2, entry="any", exit_="grid", hard=True, strict=False):
    """Lista zagrań (kierunek, minuta wejścia, minuta wyjścia, wynik w R po kosztach).
    entry: "any" = każda świeca 5-min, "grid" = tylko co 30 min; exit_: "grid" = co 30 min, "hold" = `bars` zamknięć po drugiej stronie."""
    sig, p = d["sigma"], d["prev"]
    if sig is None or not p:
        return []
    o5, c5, h5, l5 = d["o5"], d["c5"], d["h5"], d["l5"]
    upper, lower = max(o5[0], p) * (1 + sig), min(o5[0], p) * (1 - sig)
    vwap = np.cumsum((h5 + l5 + c5) / 3) / np.arange(1, 79)
    out, pos = [], None
    up = dn = back = 0                       # ile kolejnych świec za górną / dolną linią / po złej stronie linii wyjścia

    def close(x, m):
        nonlocal pos, up, dn, back
        dr, e, i0, sd = pos
        out.append((dr, i0, m, (dr * (x - e) - CP.cost(x, m) - CP.cost(e, i0)) / sd))
        pos, up, dn, back = None, 0, 0, 0

    for j in range(77):
        a, b = (l5[j], h5[j]) if strict else (c5[j], c5[j])
        up = up + 1 if a > upper[j] else 0
        dn = dn + 1 if b < lower[j] else 0
        if j < 5:
            continue
        grid = (j + 1) % 6 == 0
        if pos is not None:
            dr = pos[0]
            line = max(upper[j], vwap[j]) if dr > 0 else min(lower[j], vwap[j])
            back = back + 1 if dr * (c5[j] - line) < 0 else 0
            if (grid and back) if exit_ == "grid" else back >= bars:
                keep = (up, dn)
                close(o5[j + 1], 5 * (j + 1))
                if bars == 1:                # jak dziś: ta sama świeca może od razu otworzyć pozycję w drugą stronę
                    up, dn = keep
        if pos is None and (grid or entry == "any") and max(up, dn) >= bars:
            dr = 1 if up else -1
            line = max(upper[j], vwap[j]) if dr > 0 else min(lower[j], vwap[j])
            e = o5[j + 1]
            pos, back = (dr, e, 5 * (j + 1), max(abs(e - line), 0.002 * e)), 0
        if pos is not None and hard:
            dr, e, _, sd = pos
            stop = e - dr * sd
            for m in range(5 * (j + 1), min(5 * (j + 2), CP.SESSION - 5)):
                if (d["l"][m] <= stop) if dr > 0 else (d["h"][m] >= stop):
                    close(stop, m)
                    break
    if pos is not None:
        close(d["c"][CP.SESSION - 1], CP.SESSION - 1)
    return out


VARIANTS = {
    "OBECNIE: co 30 min": dict(bars=1, entry="grid"),
    "10 min za linią (pomysł)": dict(bars=2),
    "  sąsiad: 5 min": dict(bars=1),
    "  sąsiad: 15 min": dict(bars=3),
    "  sąsiad: 20 min": dict(bars=4),
    "  sąsiad: 30 min": dict(bars=6),
    "  10 min, także knoty za linią": dict(bars=2, strict=True),
    "  10 min, wyjście też po 10 min": dict(bars=2, exit_="hold"),
    "  co 30 min + filtr 10 min": dict(bars=2, entry="grid"),
}


def tstat(s):
    return s.mean() / (s.std(ddof=1) / np.sqrt(len(s)))


def main(path):
    days = CP.load(path)
    idx = pd.DatetimeIndex([d["date"] for d in days])
    late = idx >= "2023-01-01"
    print(f"sesji: {len(days)} ({idx[0]:%Y-%m-%d} – {idx[-1]:%Y-%m-%d})")
    # kontrola: przy obecnych zasadach wynik musi być identyczny jak w cfd_polish.noise
    for hard in (None, 1.0):
        for d in days:
            x, y = CP.noise(d, hard_stop=hard) or 0.0, sum(t[3] for t in noise_hold(d, 1, "grid", hard=bool(hard)))
            assert abs(x - y) < 1e-9, (d["date"], x, y)
    print("kontrola: obecna zasada = cfd_polish.noise, identycznie w każdej sesji")
    for hard, lab in ((True, "Szum + stop 1R"), (False, "Szum bez stopu")):
        print(f"\n=== {lab} ===")
        base = None
        for name, kw in VARIANTS.items():
            res = {}
            for mult in (1.0, 2.0, 3.0):
                CP.COST_PTS = CP.BASE_COST * mult
                res[mult] = [noise_hold(d, hard=hard, **kw) for d in days]
            CP.COST_PTS = CP.BASE_COST
            tr = res[1.0]
            s = pd.Series([sum(t[3] for t in x) for x in tr], index=idx)
            r = np.array([t[3] for x in tr for t in x])
            eq = s.cumsum()
            yr = s.groupby(idx.year).sum()
            line = (f"{name:33s} zagrań {len(r):4d} | na zagranie {r.mean():+.3f}R trafne {(r > 0).mean():.0%} | suma {s.sum():+5.0f}R "
                    f"(t={tstat(s):+.2f}) 19-22 {s[~late].sum():+4.0f} 23-26 {s[late].sum():+4.0f} | obsunięcie {(eq - eq.cummax()).min():+.0f}R"
                    f" | koszty×2 {sum(t[3] for x in res[2.0] for t in x):+.0f}R ×3 {sum(t[3] for x in res[3.0] for t in x):+.0f}R")
            if base is None:
                base = s
            else:
                df = s - base
                line += f" | różnica {df.sum():+.0f}R t={tstat(df):+.2f} (19-22 {df[~late].sum():+.0f}, 23-26 {df[late].sum():+.0f})"
            print(line)
            print(" " * 34 + "lata " + " ".join(f"{y % 100:02d}:{v:+.0f}" for y, v in yr.items()), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
