"""Test odporności strategii akcyjnych A/B/C (24.12.2026, na prośbę właściciela).

Dla mistrzów i najważniejszych pretendentów: koszty (poślizg) ×1/×2/×3, sąsiednie parametry, wynik rok po roku
i w dwóch połowach (2019–2022, 2023–2026). Dane zapisane (bez pobierania): python research/stocks_robust.py
"""
from __future__ import annotations

import copy
import json
import logging
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, ".")
from bot import data  # noqa: E402
from bot.engine import Simulator  # noqa: E402
from bot.strategies import STRATEGIES  # noqa: E402

logging.disable(logging.INFO)
MD = data.load_market_data()
RISK, COSTS = data.load_config("risk.yaml"), data.load_config("costs.yaml")
START = MD.last_date - pd.DateOffset(years=8)
VARIANTS = {v["id"]: v for v in json.load(open("state/variants.json"))["variants"]}


def costs_x(mult: float) -> dict:
    c = copy.deepcopy(COSTS)
    c["slippage_pct"] = {k: v * mult for k, v in c["slippage_pct"].items()}
    c["slippage_pct_segment"] = {k: v * mult for k, v in c["slippage_pct_segment"].items()}
    return c


def run(strategy: str, params: dict, mult: float = 1.0):
    s = STRATEGIES[strategy]
    res = Simulator(MD, s, s.params(params), RISK, costs_x(mult)).run(start=START)
    t, eq = res.trades, res.equity
    if t is None or len(t) == 0:
        return None
    r = t["r_multiple"].astype(float)
    tstat = r.mean() / (r.std(ddof=1) / np.sqrt(len(r))) if len(r) > 2 else np.nan
    yr = eq.groupby(eq.index.year).last()
    yr_ret = yr.pct_change().fillna(yr.iloc[0] / RISK["start_capital_pln"] - 1)
    mid = eq[eq.index < "2023-01-01"]
    h1 = mid.iloc[-1] / RISK["start_capital_pln"] - 1 if len(mid) else np.nan
    h2 = eq.iloc[-1] / mid.iloc[-1] - 1 if len(mid) else np.nan
    dd = (eq / eq.cummax() - 1).min()
    return dict(n=len(r), ret=eq.iloc[-1] / RISK["start_capital_pln"] - 1, t=tstat, avg_r=r.mean(), h1=h1, h2=h2,
                dd=dd, neg_years=int((yr_ret < 0).sum()), years=len(yr_ret),
                yrs=" ".join(f"{y % 100:02d}:{v:+.0%}" for y, v in yr_ret.items()))


def line(name, res):
    if res is None:
        return f"{name:38s} brak zagrań"
    return (f"{name:38s} n={res['n']:4d} {res['ret']:+7.0%} t={res['t']:+.2f} śrR={res['avg_r']:+.3f} "
            f"| 19-22 {res['h1']:+.0%} 23-26 {res['h2']:+.0%} | maks. spadek {res['dd']:.0%} | lat<0 {res['neg_years']}/{res['years']}")


NEIGH = {
    "A_reversal": {"z_entry": (1.25, 1.75), "lookback": (4, 6), "stop_atr": (2.5, 3.5), "max_days": (8, 12), "exit_sma": (4, 6)},
    "B_breakout": {"vol_mult": (1.25, 1.75), "mad_min": (1.03, 1.07), "stop_atr": (2.0, 3.0), "trail_atr": (2.5, 3.5),
                   "max_days": (15, 25), "lookback": (200, 300)},
    "C_reclaim": {"ma_len": (18, 22), "stop_atr": (2.0, 3.0), "trail_atr": (2.5, 3.5), "max_days": (15, 25)},
}

if __name__ == "__main__":
    ids = sys.argv[1:] or ["A1", "B1", "B5", "C1"]
    for vid in ids:
        v = VARIANTS[vid]
        st, p = v["strategy"], dict(v["params"])
        print(f"\n=== {vid} ({st}, rola: {v.get('role')}) ===", flush=True)
        for mult in (1.0, 2.0, 3.0):
            print(line(f"koszty ×{mult:.0f}", run(st, p, mult)), flush=True)
        base = run(st, p)
        print(f"{'':38s} lata: {base['yrs'] if base else ''}")
        for k, vals in NEIGH[st].items():
            for val in vals:
                q = dict(p); q[k] = val
                print(line(f"{k} = {val} (zamiast {p.get(k)})", run(st, q)), flush=True)
