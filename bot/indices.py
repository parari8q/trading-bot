"""Same indeksy na wykresach (Nasdaq 100, S&P 500, Dow Jones, WIG20, mWIG40, WIG, DAX) – tylko do oglądania.

Notowania dzienne z Yahoo, zapisywane w data/indices/<ID>.csv (dopisuje je codzienny workflow, poleceniem
`python -m bot.cli indices`). Strategie A/B/C ich nie używają – mają własne dane w data/prices.
"""
from __future__ import annotations

import logging

import pandas as pd

from .data import ROOT, _normalize, fetch_yahoo

log = logging.getLogger(__name__)

DIR = ROOT / "data" / "indices"
# id: (nazwa, symbol Yahoo, rynek dla strefy czasowej)
INDICES = {
    "NDX": ("Nasdaq 100", "^NDX", "US"),
    "GSPC": ("S&P 500", "^GSPC", "US"),
    "DJI": ("Dow Jones", "^DJI", "US"),
    "WIG20": ("WIG20", "WIG20.WA", "GPW"),
    "MWIG40": ("mWIG40", "MWIG40.WA", "GPW"),
    "WIG": ("WIG", "WIG.WA", "GPW"),
    "GDAXI": ("DAX", "^GDAXI", "DE"),
}


def path(iid: str):
    return DIR / f"{iid}.csv"


def read(iid: str) -> pd.DataFrame | None:
    p = path(iid)
    if not p.exists():
        return None
    df = pd.read_csv(p, index_col=0, parse_dates=True)
    return df if len(df) else None


def update(save: bool = True) -> dict[str, pd.DataFrame]:
    """Dociąga brakujące sesje (albo 10 lat przy pierwszym razie). Błąd pobierania = zostają dane z pliku."""
    out = {}
    for iid, (_, sym, _) in INDICES.items():
        old = read(iid)
        start = None if old is None else old.index[-1] - pd.Timedelta(days=7)
        new = fetch_yahoo(sym, start)
        df = old
        if new is not None and len(new):
            df = new if old is None else pd.concat([old, _normalize(new)])
            df = df[~df.index.duplicated(keep="last")].sort_index()
        if df is None:
            continue
        out[iid] = df
        if save:
            DIR.mkdir(parents=True, exist_ok=True)
            df.to_csv(path(iid))
    return out


def load_all(fetch: bool) -> dict[str, pd.DataFrame]:
    return update(save=False) if fetch else {k: d for k in INDICES if (d := read(k)) is not None}
