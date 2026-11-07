"""Statystyki wyników."""
from __future__ import annotations

import numpy as np
import pandas as pd


def summary(trades: pd.DataFrame, equity: pd.Series, start_capital: float) -> dict:
    n = len(trades)
    out = {"trades": n}
    if len(equity) > 0:
        final = float(equity.iloc[-1])
        out["final_equity"] = round(final, 2)
        out["return_pct"] = round((final / start_capital - 1) * 100, 2)
        peak = equity.cummax()
        out["max_drawdown_pct"] = round(float(((equity / peak) - 1).min() * 100), 2)
        daily = equity.pct_change().dropna()
        out["sharpe"] = round(float(daily.mean() / daily.std() * np.sqrt(252)), 2) if daily.std() > 0 else 0.0
    if n:
        r = trades["r_multiple"]
        wins = trades[trades["pnl_pln"] > 0]["pnl_pln"].sum()
        losses = -trades[trades["pnl_pln"] < 0]["pnl_pln"].sum()
        out["win_rate_pct"] = round(float((trades["pnl_pln"] > 0).mean() * 100), 1)
        out["avg_r"] = round(float(r.mean()), 3)
        out["profit_factor"] = round(float(wins / losses), 2) if losses > 0 else None
        out["avg_days"] = round(float(trades["days"].mean()), 1)
        out["t_stat"] = round(float(r.mean() / (r.std(ddof=1) / np.sqrt(n))), 2) if n > 1 and r.std(ddof=1) > 0 else 0.0
    return out


def yearly_r(trades: pd.DataFrame) -> pd.Series:
    if trades.empty:
        return pd.Series(dtype=float)
    t = trades.copy()
    t["year"] = pd.to_datetime(t["exit_date"]).dt.year
    return t.groupby("year")["r_multiple"].sum()


def prob_better(r_new: np.ndarray, r_old: np.ndarray, n_boot: int = 4000, seed: int = 7) -> float:
    """Prawdopodobieństwo (bootstrap), że średni wynik R nowej wersji jest wyższy niż starej."""
    r_new, r_old = np.asarray(r_new, float), np.asarray(r_old, float)
    if len(r_new) == 0:
        return 0.0
    if len(r_old) == 0:
        return float(np.mean(r_new) > 0)
    rng = np.random.default_rng(seed)
    a = rng.choice(r_new, (n_boot, len(r_new))).mean(axis=1)
    b = rng.choice(r_old, (n_boot, len(r_old))).mean(axis=1)
    return float((a > b).mean())
