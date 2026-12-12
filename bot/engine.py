"""Symulator wirtualnego portfela (PLN) – wspólny dla backtestów i paper tradingu.

Zasady wykonania:
- sygnały liczone na zamknięciu dnia, wejście/wyjście na otwarciu następnej sesji danej spółki,
- stop loss sprawdzany na minimum dnia; przy luce cenowej realizacja po cenie otwarcia,
- wielkość pozycji: ryzyko = risk_per_trade * kapitał, podzielone przez odległość do stopu,
- koszty: poślizg, prowizja, przewalutowanie dla akcji z USA (w obie strony),
- akcje ułamkowe są dozwolone (XTB je oferuje).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .data import MarketData
from .indicators import gappy, pinned
from .strategies import Strategy, in_universe, vix_ok


@dataclass
class Position:
    symbol: str
    market: str
    shares: float
    entry_date: pd.Timestamp
    entry_price: float
    stop: float
    initial_stop: float
    cost_pln: float
    risk_pln: float
    days_held: int = 0
    pending_exit: str | None = None
    last_close: float = 0.0


@dataclass
class Signal:
    symbol: str
    market: str
    date: pd.Timestamp
    close: float
    stop: float
    score: float
    atr: float


@dataclass
class Result:
    trades: pd.DataFrame
    equity: pd.Series
    positions: list[Position]
    pending_entries: list[Signal]
    candidates_last_day: list[Signal] = field(default_factory=list)
    cash: float = 0.0
    last_date: pd.Timestamp | None = None


TRADE_COLS = ["symbol", "market", "entry_date", "entry_price", "exit_date", "exit_price",
              "shares", "pnl_pln", "r_multiple", "days", "reason"]


class Simulator:
    def __init__(self, md: MarketData, strategy: Strategy, params: dict, risk: dict, costs: dict):
        self.md, self.s, self.p, self.risk, self.costs = md, strategy, params, risk, costs
        self.features: dict[str, pd.DataFrame] = {}
        for sym, df in md.prices.items():
            m = md.market_of[sym]
            if not in_universe(md, sym, params) or m not in md.index:
                continue
            f = strategy.prepare(df, md.index[m], params)
            f["entry"] = (f["entry"] & vix_ok(md.vix, f.index, params) & ~pinned(df)
                          & ~gappy(df, md.index[m].index))
            f = f.join(df[["Open", "High", "Low", "Close"]])
            self.features[sym] = f
        if params.get("meta_filter"):
            from .meta import entry_mask  # model jakości sygnałów (walk-forward)

            mask = entry_mask(md, strategy.name, params, costs)
            for sym, f in self.features.items():
                k = mask.get(sym)
                ok = k.reindex(f.index).fillna(False).astype(bool) if k is not None else False
                f["entry"] = f["entry"] & ok

    def _slip(self, symbol: str, market: str) -> float:
        seg = getattr(self.md, "segment_of", {}).get(symbol)
        return float(self.costs.get("slippage_pct_segment", {}).get(seg, self.costs["slippage_pct"][market]))

    def _fx(self, fx: pd.Series, d) -> float:
        return float(fx.loc[d])

    def run(self, start: str | pd.Timestamp | None = None, end: str | pd.Timestamp | None = None,
            state: dict | None = None) -> Result:
        """Symulacja od `start` (pusty portfel) albo kontynuacja od zapisanego stanu (`state`).

        state = {"cash", "equity", "last_date", "positions": [Position], "pending": [Signal]}
        – przetwarzane są wtedy tylko sesje po state["last_date"].
        """
        risk, costs, p = self.risk, self.costs, self.p
        start = pd.Timestamp(start) if start is not None else None
        end = pd.Timestamp(end) if end is not None else None
        after = pd.Timestamp(state["last_date"]) if state else None

        dates = sorted(set().union(*[set(f.index) for f in self.features.values()])) if self.features else []
        dates = [d for d in dates if (start is None or d >= start) and (end is None or d <= end)
                 and (after is None or d > after)]
        if not dates:
            return Result(pd.DataFrame(columns=TRADE_COLS), pd.Series(dtype=float),
                          list(state["positions"]) if state else [], list(state["pending"]) if state else [],
                          [], float(state["cash"]) if state else float(risk["start_capital_pln"]), after)
        fx = self.md.usdpln.reindex(pd.DatetimeIndex(dates).union(self.md.usdpln.index)).sort_index().ffill().bfill()

        # Szybki dostęp do wierszy: symbol -> {data: krotka wartości}
        rows: dict[str, dict] = {}
        for sym, f in self.features.items():
            sub = f.loc[(f.index >= dates[0]) & (f.index <= dates[-1])] if dates else f.iloc[0:0]
            rows[sym] = {d: r for d, r in zip(sub.index, sub[["Open", "High", "Low", "Close", "entry", "exit", "score", "atr"]].itertuples(index=False, name=None))}

        cash = float(state["cash"]) if state else float(risk["start_capital_pln"])
        equity_now = float(state["equity"]) if state else cash
        positions: dict[str, Position] = {ps.symbol: ps for ps in state["positions"]} if state else {}
        pending: list[Signal] = list(state["pending"]) if state else []
        trades: list[dict] = []
        equity_curve: list[tuple] = []
        candidates_last: list[Signal] = []
        max_pos = int(risk["max_positions"])
        trailing = self.s.stop_type == "trailing"
        # Zabezpieczenia (wzorowane na freqtrade „Protections”; domyślnie wyłączone):
        cooldown = int(p.get("cooldown_days", 0) or 0)          # przerwa na spółce po wyjściu
        g_k = int(p.get("sl_guard_trades", 0) or 0)             # tyle stopów w oknie...
        g_look = int(p.get("sl_guard_lookback", 24) or 24)      # ...dni (kalendarzowych)
        g_pause = int(p.get("sl_guard_pause", 4) or 4)          # -> przerwa w nowych wejściach (dni)
        dd_max = float(p.get("dd_max", 0) or 0)                 # spadek kapitału od szczytu...
        dd_pause = int(p.get("dd_pause", 12) or 12)             # -> przerwa (dni)
        last_exit: dict[str, pd.Timestamp] = {}
        stop_dates: list[pd.Timestamp] = []
        pause_until: pd.Timestamp | None = None
        peak = equity_now

        def close_position(pos: Position, d, price: float, reason: str):
            nonlocal cash
            m = pos.market
            slip = self._slip(pos.symbol, m)
            fee = costs["fx_fee_pct"] if m == "US" else 0.0
            fxr = self._fx(fx, d) if m == "US" else 1.0
            gross = pos.shares * price * (1 - slip) * fxr
            proceeds = gross * (1 - fee) * (1 - costs["commission_pct"])
            cash += proceeds
            pnl = proceeds - pos.cost_pln
            last_exit[pos.symbol] = d
            if reason == "stop":
                stop_dates.append(d)
            trades.append({
                "symbol": pos.symbol, "market": m, "entry_date": pos.entry_date, "entry_price": pos.entry_price,
                "exit_date": d, "exit_price": price, "shares": pos.shares, "pnl_pln": pnl,
                "r_multiple": pnl / pos.risk_pln if pos.risk_pln > 0 else 0.0,
                "days": pos.days_held, "reason": reason,
            })
            del positions[pos.symbol]

        for d in dates:
            # 1) Wyjścia na otwarciu / stopy
            for sym in list(positions):
                r = rows.get(sym, {}).get(d)
                if r is None:
                    continue
                o, h, l, c = r[0], r[1], r[2], r[3]
                pos = positions[sym]
                if pos.pending_exit:
                    close_position(pos, d, o, pos.pending_exit)
                elif l <= pos.stop:
                    close_position(pos, d, min(o, pos.stop), "stop")

            # 2) Wejścia na otwarciu
            still_pending = []
            for sig in sorted(pending, key=lambda s: -s.score):
                r = rows.get(sig.symbol, {}).get(d)
                if r is None:
                    if (d - sig.date).days <= 5:
                        still_pending.append(sig)
                    continue
                if len(positions) >= max_pos or sig.symbol in positions:
                    continue
                o, h, l, c = r[0], r[1], r[2], r[3]
                m = sig.market
                slip = self._slip(sig.symbol, m)
                fee = costs["fx_fee_pct"] if m == "US" else 0.0
                fxr = self._fx(fx, d) if m == "US" else 1.0
                if costs.get("entry_order", "market") == "limit":
                    limit = sig.close
                    if o <= limit:
                        base = o
                    elif l <= limit * (1 - costs.get("limit_fill_buffer", 0.0)):
                        # Samo dotknięcie limitu nie gwarantuje realizacji (kolejka zleceń) –
                        # wymagamy, żeby cena zeszła wyraźnie poniżej.
                        base = limit
                    else:
                        continue  # cena nie spadła do limitu – zlecenie wygasa
                else:
                    base = o
                fill = base * (1 + slip)
                stop = base - float(p["stop_atr"]) * sig.atr
                if not np.isfinite(stop) or stop <= 0 or fill <= stop:
                    continue
                risk_pln = float(risk["risk_per_trade"]) * equity_now
                shares = risk_pln / ((fill - stop) * fxr)
                value = shares * fill * fxr
                cap = min(float(risk["max_position_pct"]) * equity_now, cash / (1 + fee))
                if value > cap:
                    shares *= cap / value
                    value = cap
                if m == "GPW":
                    # Na GPW tylko całe akcje (ułamki w XTB dotyczą rynków zagranicznych).
                    shares = float(np.floor(shares))
                    value = shares * fill * fxr
                if shares <= 0 or value < float(risk["min_position_pln"]):
                    continue
                cost = value * (1 + fee) * (1 + costs["commission_pct"])
                cash -= cost
                actual_risk = (fill - stop) * fxr * shares
                pos = Position(sig.symbol, m, shares, d, fill, stop, stop, cost, max(actual_risk, 1e-9), last_close=c)
                positions[sig.symbol] = pos
                if l <= stop:  # stop trafiony tego samego dnia
                    close_position(pos, d, stop, "stop")
            pending = still_pending

            # 3) Zamknięcie dnia: aktualizacja pozycji, sygnały wyjścia
            for sym, pos in positions.items():
                r = rows.get(sym, {}).get(d)
                if r is None:
                    continue
                c, ex, a = r[3], r[5], r[7]
                pos.last_close = c
                pos.days_held += 1
                if trailing and np.isfinite(a):
                    pos.stop = max(pos.stop, c - float(p["trail_atr"]) * a)
                if pos.pending_exit is None:
                    if bool(ex) and pos.days_held >= 1:
                        pos.pending_exit = "signal"
                    elif pos.days_held >= int(p["max_days"]):
                        pos.pending_exit = "time"

            # 4) Wycena portfela
            mtm = 0.0
            for pos in positions.values():
                fxr = self._fx(fx, d) if pos.market == "US" else 1.0
                mtm += pos.shares * pos.last_close * fxr
            equity_now = cash + mtm
            equity_curve.append((d, equity_now))
            peak = max(peak, equity_now)
            if g_k and len([x for x in stop_dates if (d - x).days <= g_look]) >= g_k:
                pause_until = max(pause_until or d, d + pd.Timedelta(days=g_pause))
                stop_dates.clear()
            if dd_max and equity_now < peak * (1 - dd_max):
                pause_until = max(pause_until or d, d + pd.Timedelta(days=dd_pause))
                peak = equity_now  # po przerwie liczymy spadek od nowa

            # 5) Nowe sygnały wejścia
            cands = []
            pend_syms = {s.symbol for s in pending}
            for sym, rd in rows.items():
                r = rd.get(d)
                if r is None or not bool(r[4]) or sym in positions or sym in pend_syms:
                    continue
                if pause_until is not None and d < pause_until:
                    continue
                if cooldown and sym in last_exit and (d - last_exit[sym]).days < cooldown:
                    continue
                c, score, a = r[3], r[6], r[7]
                if not np.isfinite(a) or a <= 0:
                    continue
                score = float(score) if np.isfinite(score) else 0.0
                cands.append(Signal(sym, self.md.market_of[sym], d, c, c - float(p["stop_atr"]) * a, score, a))
            cands.sort(key=lambda s: -s.score)
            active = sum(1 for ps in positions.values() if ps.pending_exit is None)
            free = max(0, max_pos - active - len(pending))
            pending.extend(cands[:free])
            candidates_last = cands

        tr = pd.DataFrame(trades, columns=TRADE_COLS)
        eq = pd.Series({d: v for d, v in equity_curve}, dtype=float)
        return Result(tr, eq, list(positions.values()), pending, candidates_last, cash, dates[-1])
