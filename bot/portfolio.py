"""Zamrożony dziennik transakcji na niby (forward test).

Każda wersja strategii ma zapisany stan portfela (gotówka, pozycje, zlecenia na jutro)
i dziennik transakcji, który tylko rośnie. Codziennie przetwarzane są wyłącznie nowe sesje.

Dzięki temu wynik testu na niby jest uczciwy: późniejsze zmiany kodu, korekty danych
czy dywidendowe korekty cen w Yahoo NIE przepisują już wykonanych transakcji.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from . import variants as V
from .data import ROOT, MarketData
from .engine import TRADE_COLS, Position, Result, Signal, Simulator
from .strategies import STRATEGIES

PORTFOLIO_DIR = ROOT / "state" / "portfolios"
LEDGER_DIR = ROOT / "state" / "ledger"


def _paths(vid: str) -> tuple[Path, Path, Path]:
    return PORTFOLIO_DIR / f"{vid}.json", LEDGER_DIR / f"{vid}_trades.csv", LEDGER_DIR / f"{vid}_equity.csv"


def _pos_to_dict(p: Position) -> dict:
    d = dict(p.__dict__)
    d["entry_date"] = str(pd.Timestamp(p.entry_date).date())
    return d


def _sig_to_dict(s: Signal) -> dict:
    d = dict(s.__dict__)
    d["date"] = str(pd.Timestamp(s.date).date())
    return d


def load_state(vid: str) -> dict | None:
    sp, _, _ = _paths(vid)
    if not sp.exists():
        return None
    raw = json.loads(sp.read_text(encoding="utf-8"))
    raw["positions"] = [Position(**{**p, "entry_date": pd.Timestamp(p["entry_date"])}) for p in raw["positions"]]
    raw["pending"] = [Signal(**{**s, "date": pd.Timestamp(s["date"])}) for s in raw["pending"]]
    return raw


def ledger(vid: str) -> pd.DataFrame:
    _, tp, _ = _paths(vid)
    if not tp.exists():
        return pd.DataFrame(columns=TRADE_COLS)
    return pd.read_csv(tp, parse_dates=["entry_date", "exit_date"])


def equity(vid: str) -> pd.Series:
    _, _, ep = _paths(vid)
    if not ep.exists():
        return pd.Series(dtype=float)
    df = pd.read_csv(ep, index_col=0, parse_dates=True)
    return df.iloc[:, 0]


def advance(md: MarketData, v: dict, risk: dict, costs: dict) -> Result:
    """Przesuwa portfel na niby wersji `v` o nowe sesje i zwraca pełny obraz (historia + stan)."""
    sp, tp, ep = _paths(v["id"])
    state = load_state(v["id"])
    params = V.full_params(v)
    sim = Simulator(md, STRATEGIES[v["strategy"]], params, risk, costs)
    end = md.paper_end(params.get("markets", ["GPW", "US"]))  # czekaj na rynek bez najnowszej sesji
    if state is None:
        res = sim.run(start=v["paper_start"], end=end)
    else:
        res = sim.run(state=state, end=end)

    PORTFOLIO_DIR.mkdir(parents=True, exist_ok=True)
    LEDGER_DIR.mkdir(parents=True, exist_ok=True)
    if len(res.trades):
        res.trades.to_csv(tp, mode="a", header=not tp.exists(), index=False)
    if len(res.equity):
        eq = res.equity.rename("equity_pln").round(2)
        eq.index.name = "date"
        eq.to_csv(ep, mode="a", header=not ep.exists())
    last = res.last_date if res.last_date is not None else (pd.Timestamp(state["last_date"]) if state else None)
    if last is not None:
        eq_now = float(res.equity.iloc[-1]) if len(res.equity) else (float(state["equity"]) if state else float(risk["start_capital_pln"]))
        sp.write_text(json.dumps({
            "variant": v["id"], "last_date": str(pd.Timestamp(last).date()),
            "cash": round(res.cash, 6), "equity": round(eq_now, 6),
            "positions": [_pos_to_dict(p) for p in res.positions],
            "pending": [_sig_to_dict(s) for s in res.pending_entries],
        }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return Result(ledger(v["id"]), equity(v["id"]), res.positions, res.pending_entries,
                  res.candidates_last_day, res.cash, last)


def view(v: dict) -> Result:
    """Obraz portfela na niby z zapisanych plików (bez przeliczania)."""
    state = load_state(v["id"])
    return Result(ledger(v["id"]), equity(v["id"]), state["positions"] if state else [],
                  state["pending"] if state else [], [], state["cash"] if state else 0.0,
                  pd.Timestamp(state["last_date"]) if state else None)
