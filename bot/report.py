"""Raporty: wiadomość z sygnałami na Telegram i pliki w reports/."""
from __future__ import annotations

import json

import pandas as pd

from . import variants as V
from .data import ROOT, MarketData
from .engine import Result
from .metrics import summary
from .strategies import STRATEGIES

REPORTS = ROOT / "reports"
NAMES = {"A_reversal": "A – odbicie", "B_breakout": "B – wybicie"}


def _fmt_price(x: float, market: str) -> str:
    return f"{x:,.2f} {'zł' if market == 'GPW' else '$'}".replace(",", " ")


def next_session(d: pd.Timestamp) -> pd.Timestamp:
    return d + pd.offsets.BDay(1)


def suggested_size(res: Result, md: MarketData, close: float, stop: float, market: str, risk: dict) -> tuple[float, float]:
    """Proponowana kwota (PLN) i ryzyko (PLN) – te same zasady co w symulatorze."""
    equity = float(res.equity.iloc[-1]) if len(res.equity) else float(risk["start_capital_pln"])
    fx = float(md.usdpln.iloc[-1]) if market == "US" else 1.0
    in_pos = sum(p.shares * p.last_close * (fx if p.market == "US" else 1.0) for p in res.positions)
    cash = equity - in_pos
    risk_pln = risk["risk_per_trade"] * equity
    per_share = (close - stop) * fx
    if per_share <= 0:
        return 0.0, 0.0
    value = risk_pln / per_share * close * fx
    value = min(value, risk["max_position_pct"] * equity, max(cash, 0))
    return value, value / (close * fx) * per_share


def variant_block(v: dict, res: Result, md: MarketData, risk: dict, with_signals: bool) -> list[str]:
    lines = []
    if with_signals:
        if res.pending_entries:
            for s in res.pending_entries:
                value, r_pln = suggested_size(res, md, s.close, s.stop, s.market, risk)
                if value < risk["min_position_pln"]:
                    continue
                pct = (s.stop / s.close - 1) * 100
                lines.append(f"  🟢 KUP {s.symbol}: limit ok. {_fmt_price(s.close, s.market)}, "
                             f"SL {_fmt_price(s.stop, s.market)} ({pct:.1f}%), kwota ~{value:.0f} zł (ryzyko ~{r_pln:.0f} zł)")
        for p in res.positions:
            if p.pending_exit:
                why = {"signal": "cel osiągnięty (odbicie)", "time": "limit czasu"}.get(p.pending_exit, p.pending_exit)
                lines.append(f"  🔴 SPRZEDAJ {p.symbol} na otwarciu – {why}")
        if not lines:
            lines.append("  Brak nowych sygnałów.")
    held = [p for p in res.positions if not p.pending_exit]
    if held:
        lines.append("  Otwarte pozycje:")
        for p in held:
            chg = (p.last_close / p.entry_price - 1) * 100
            lines.append(f"   • {p.symbol}: wejście {_fmt_price(p.entry_price, p.market)}, teraz {chg:+.1f}%, "
                         f"SL {_fmt_price(p.stop, p.market)}, dzień {p.days_held}")
    return lines


def daily_message(md: MarketData, reg: dict, results: dict[str, Result], risk: dict) -> str:
    last = md.last_date
    out = [f"📊 Bot tradingowy – plan na {next_session(last):%d.%m.%Y} (dane do {last:%d.%m})", ""]
    for strategy in STRATEGIES:
        champ = V.champion(reg, strategy)
        if champ is None:
            continue
        out.append(f"Strategia {NAMES.get(strategy, strategy)} (mistrz {champ['id']}):")
        out += variant_block(champ, results[champ["id"]], md, risk, with_signals=True)
        out.append("")
    out.append("Wyniki na niby (start 500 zł):")
    for v in V.active(reg):
        res = results[v["id"]]
        s = summary(res.trades, res.equity, risk["start_capital_pln"])
        tag = "👑" if v["role"] == "champion" else "🥊"
        out.append(f"  {tag} {v['id']} ({v['strategy'][0]}): {s.get('final_equity', 500):.0f} zł "
                   f"({s.get('return_pct', 0):+.1f}%), transakcji: {s['trades']}, od {v['paper_start']}")
    out.append("")
    out.append("To sygnały z reguł, nie porada inwestycyjna. Limit = cena zamknięcia z ostatniej sesji.")
    return "\n".join(out)


def write_daily(md: MarketData, reg: dict, results: dict[str, Result], risk: dict, message: str) -> None:
    day = md.last_date.strftime("%Y-%m-%d")
    (REPORTS / "daily").mkdir(parents=True, exist_ok=True)
    (REPORTS / "trades").mkdir(parents=True, exist_ok=True)
    (REPORTS / "daily" / f"{day}.md").write_text(message + "\n", encoding="utf-8")
    (REPORTS / "latest.md").write_text(message + "\n", encoding="utf-8")
    summ = {"data_until": day, "variants": {}}
    for v in V.active(reg):
        res = results[v["id"]]
        res.trades.to_csv(REPORTS / "trades" / f"{v['id']}.csv", index=False)
        summ["variants"][v["id"]] = {
            "strategy": v["strategy"], "role": v["role"], "paper_start": v["paper_start"],
            **summary(res.trades, res.equity, risk["start_capital_pln"]),
            "open_positions": [
                {"symbol": p.symbol, "entry_date": str(p.entry_date.date()), "entry_price": round(p.entry_price, 4),
                 "stop": round(p.stop, 4), "days": p.days_held, "pending_exit": p.pending_exit}
                for p in res.positions
            ],
            "signals_next_session": [
                {"symbol": s.symbol, "close": round(s.close, 4), "stop": round(s.stop, 4), "score": round(s.score, 4)}
                for s in res.pending_entries
            ],
        }
    (REPORTS / "summary.json").write_text(json.dumps(summ, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def weekly_report(md: MarketData, reg: dict, paper: dict[str, Result], hist: dict[str, dict], changes: list[str], risk: dict) -> str:
    day = md.last_date.strftime("%Y-%m-%d")
    out = [f"🗓 Raport tygodniowy ({day})", ""]
    if changes:
        out.append("Zmiany wprowadzone przez optymalizator:")
        out += [f"  • {c}" for c in changes]
    else:
        out.append("Optymalizator: bez zmian w tym tygodniu.")
    out.append("")
    out.append("Wersje aktywne – wynik na niby | historia 5 lat:")
    for v in V.active(reg):
        s = summary(paper[v["id"]].trades, paper[v["id"]].equity, risk["start_capital_pln"])
        h = hist.get(v["id"], {})
        tag = "👑" if v["role"] == "champion" else "🥊"
        out.append(f"  {tag} {v['id']} {v['strategy']}: {s.get('return_pct', 0):+.1f}% ({s['trades']} tr.) | "
                   f"{h.get('return_pct', 0):+.1f}%, {h.get('trades', 0)} tr., śr. R {h.get('avg_r', 0)}, "
                   f"maks. spadek {h.get('max_drawdown_pct', 0)}%")
    text = "\n".join(out)
    (REPORTS / "weekly").mkdir(parents=True, exist_ok=True)
    (REPORTS / "weekly" / f"{day}.md").write_text(text + "\n", encoding="utf-8")
    return text
