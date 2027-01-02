"""Raporty: dzienny tekst z sygnałami i pliki w reports/."""
from __future__ import annotations

import json

import pandas as pd

from . import variants as V
from .data import ROOT, MarketData, display_name, is_session, load_config, next_gpw_session
from .engine import Result
from .metrics import summary
from .strategies import STRATEGIES

REPORTS = ROOT / "reports"
NAMES = {"A_reversal": "A – odbicie", "B_breakout": "B – wybicie", "C_reclaim": "C – powrót nad średnią"}


def _fmt_price(x: float, market: str) -> str:
    return f"{x:,.2f} {'zł' if market == 'GPW' else '$'}".replace(",", " ")


def next_session(d: pd.Timestamp, market: str = "GPW") -> pd.Timestamp:
    if market == "GPW":
        return next_gpw_session(d)
    n = pd.Timestamp(d).normalize() + pd.offsets.BDay(1)
    while not is_session(n, market):        # święta na NYSE (np. 1.01, Dzień Martina Luthera Kinga)
        n += pd.offsets.BDay(1)
    return n


def _nth_session(start: pd.Timestamp, n: int, market: str) -> pd.Timestamp:
    d = start
    for _ in range(n - 1):
        d = next_session(d, market)
    return d


def exit_plan(v: dict, symbol: str, market: str, md: MarketData, entry_day: pd.Timestamp | None = None,
              days_held: int = 0) -> str:
    """Kiedy sprzedać – opis po ludzku dla danej strategii."""
    p = V.full_params(v)
    max_days = int(p["max_days"])
    if entry_day is None:
        entry_day = next_session(md.last_date, market)
    deadline = _nth_session(pd.Timestamp(entry_day), max_days, market)
    if STRATEGIES[v["strategy"]].stop_type == "trailing":
        return (f"Wyjście: SL od razu w XTB, przesuwaj za botem (stop kroczący); sprzedaj na 🔴 SPRZEDAJ, "
                f"najpóźniej ok. {deadline:%d.%m} ({max_days} sesji).")
    close = md.prices[symbol]["Close"]
    target = float(close.rolling(int(p["exit_sma"])).mean().iloc[-1])
    return (f"Wyjście: SL od razu w XTB; sprzedaj na 🔴 SPRZEDAJ – po zamknięciu powyżej średniej "
            f"{int(p['exit_sma'])} dni (dziś ok. {_fmt_price(target, market)}), najpóźniej ok. {deadline:%d.%m} "
            f"({max_days} sesji).")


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
    if market == "GPW":
        value = (value // close) * close  # tylko całe akcje
    return value, value / (close * fx) * per_share


def market_mood(md: MarketData) -> str | None:
    if md.vix is None or md.vix.empty:
        return None
    v = float(md.vix.iloc[-1])
    chg = (v / float(md.vix.iloc[-6]) - 1) * 100 if len(md.vix) > 6 else 0.0
    mood = "spokojnie" if v < 20 else "lekka nerwowość" if v < 25 else "nerwowo" if v < 35 else "panika"
    return f"🌡 VIX {v:.1f} – {mood} ({chg:+.0f}% w tydzień)"


def fx_fee_pln_account() -> float:
    """Opłata XTB za przewalutowanie przy rachunku w zł (do przypomnienia; symulacja zakłada rachunek w USD)."""
    try:
        return float(load_config("costs.yaml").get("fx_fee_pln_account", 0.005))
    except Exception:
        return 0.005


def fx_reminder(value_pln: float, side: str = "buy", fee: float | None = None) -> str:
    """Przypomnienie o przewalutowaniu przy każdej transakcji na rynku USA."""
    fee = fx_fee_pln_account() if fee is None else fee
    cost = value_pln * fee
    if side == "buy":
        return (f"💱 PRZEWALUTOWANIE: kupuj z rachunku w USD (dolary wymień w eWallecie XTB); z rachunku w zł opłata "
                f"ok. {cost:.2f} zł ({fee:.1%}) teraz i drugie tyle przy sprzedaży.")
    return (f"💱 PRZEWALUTOWANIE: środki zostają w $ na rachunku w USD (na zł wymieniaj w eWallecie); z rachunku w zł opłata "
            f"ok. {cost:.2f} zł ({fee:.1%}).")


def variant_block(v: dict, res: Result, md: MarketData, risk: dict, with_signals: bool,
                  news_fn=None, names: dict | None = None, earnings_fn=None, quality_fn=None) -> list[str]:
    lines = []
    if with_signals:
        if res.pending_entries:
            for s in res.pending_entries:
                value, r_pln = suggested_size(res, md, s.close, s.stop, s.market, risk)
                if value < risk["min_position_pln"]:
                    continue
                pct = (s.stop / s.close - 1) * 100
                qty = f"{int(round(value / s.close))} szt. = " if s.market == "GPW" else ""
                lines.append(f"  🟢 KUP {display_name(s.symbol)}: limit {_fmt_price(s.close, s.market)}, "
                             f"SL {_fmt_price(s.stop, s.market)} ({pct:.1f}%), {qty}~{value:.0f} zł, ryzyko ~{r_pln:.0f} zł")
                if res.last_date is not None and pd.Timestamp(s.date) < pd.Timestamp(res.last_date):
                    lines.append(f"     ⏳ Sygnał z {pd.Timestamp(s.date):%d.%m} (brakowało notowań kolejnej sesji) – "
                                 f"sprawdź aktualny kurs przed złożeniem.")
                lines.append(f"     {exit_plan(v, s.symbol, s.market, md)}")
                if s.market == "US":
                    lines.append(f"     {fx_reminder(value, 'buy')}")
                if quality_fn is not None:
                    q = quality_fn(v["strategy"], s.symbol)
                    if q:
                        prob, thr = q
                        verdict = "lepsza połowa" if prob >= thr else "słabsza połowa – wersja z modelem pominęłaby"
                        lines.append(f"     🧠 Model: {prob:.0%} szans na zysk ({verdict})")
                if earnings_fn is not None:
                    warn = earnings_fn(s.symbol, s.market)
                    if warn:
                        lines.append(f"     {warn}")
                if news_fn is not None:
                    heads = news_fn(s.symbol, s.market, (names or {}).get(s.symbol))
                    if heads:
                        lines.append("     📰 Sprawdź przed kupnem:")
                        lines += [f"       – {h}" for h in heads]
                    else:
                        lines.append("     📰 Brak świeżych wiadomości.")
        for p in res.positions:
            if p.pending_exit:
                why = {"signal": "cel osiągnięty (odbicie)", "time": "limit czasu"}.get(p.pending_exit, p.pending_exit)
                lines.append(f"  🔴 SPRZEDAJ {display_name(p.symbol)} na otwarciu – {why}; anuluj SL w XTB")
                if p.market == "US":
                    fx = float(md.usdpln.iloc[-1]) if md.usdpln is not None and len(md.usdpln) else 4.0
                    lines.append(f"     {fx_reminder(p.shares * p.last_close * fx, 'sell')}")
        if not lines:
            lines.append("  Brak sygnałów.")
    held = [p for p in res.positions if not p.pending_exit]
    if held:
        lines.append("  Otwarte:")
        for p in held:
            chg = (p.last_close / p.entry_price - 1) * 100
            pp = V.full_params(v)
            left = int(pp["max_days"]) - p.days_held
            if STRATEGIES[v["strategy"]].stop_type == "trailing":
                how = f"SL {_fmt_price(p.stop, p.market)} (przesuń w XTB)"
            else:
                tgt = float(md.prices[p.symbol]["Close"].rolling(int(pp["exit_sma"])).mean().iloc[-1]) \
                    if p.symbol in md.prices else float("nan")
                how = f"SL {_fmt_price(p.stop, p.market)}, sprzedaż po zamknięciu > {_fmt_price(tgt, p.market)}"
            lines.append(f"   • {display_name(p.symbol)}: wejście {_fmt_price(p.entry_price, p.market)}, teraz {chg:+.1f}%, "
                         f"{how}; max {max(left, 0)} sesji")
    return lines


def daily_message(md: MarketData, reg: dict, results: dict[str, Result], risk: dict, news_fn=None,
                  earnings_fn=None, data_issues: list[str] | None = None,
                  extra_lines: list[str] | None = None, quality_fn=None, now: pd.Timestamp | None = None) -> str:
    from .fillcheck import timing_note

    last = md.last_date
    if md.lagging:
        g, u = md.market_last("GPW") or last, md.market_last("US") or last
        out = [f"📊 Plan: GPW {next_session(g, 'GPW'):%d.%m}, USA {next_session(u, 'US'):%d.%m} "
               f"(zamknięcia: GPW {g:%d.%m}, USA {u:%d.%m})"]
    else:
        g = last
        out = [f"📊 Plan: GPW {next_session(last, 'GPW'):%d.%m}, USA {next_session(last, 'US'):%d.%m} "
               f"(zamknięcie {last:%d.%m})"]
    note = timing_note(md, now, next_session(md.market_last("GPW") or g, "GPW"))
    if note:
        out.append(note)
    mood = market_mood(md)
    if mood:
        out.append(mood)
    out.append("")
    names = load_config("universe.yaml").get("names", {}) if news_fn is not None else {}
    for champ in V.signal_champions(reg):
        strategy = champ["strategy"]
        block = variant_block(champ, results[champ["id"]], md, risk, with_signals=True, news_fn=news_fn,
                              names=names, earnings_fn=earnings_fn, quality_fn=quality_fn)
        head = f"{NAMES.get(strategy, strategy)} (👑 {champ['id']}):"
        if block and block[0] == "  Brak sygnałów.":
            out.append(f"{head} brak sygnałów")  # bez sygnałów – jedna linia
            block = block[1:]
        else:
            out.append(head)
        out += block
    out.append("")
    if extra_lines:
        out += extra_lines
        out.append("")
    if data_issues:
        out.append("⚠️ Dane:")
        out += [f"  • {i}" for i in data_issues[:8]]
        out.append("")
    out.append(f"💼 Na niby (start {risk['start_capital_pln']:.0f} zł):")
    shown = {c["id"] for c in V.signal_champions(reg)}
    idle: dict[str, list[str]] = {}   # wersje bez żadnej transakcji i pozycji – w jednej linii, wg daty startu
    for v in V.active(reg):
        res = results[v["id"]]
        s = summary(res.trades, res.equity, risk["start_capital_pln"])
        tag = "🧪" if V.is_experimental(v) else "👑" if v["role"] == "champion" else "🥊"
        start = pd.Timestamp(v["paper_start"])
        if s["trades"] == 0 and not res.positions and not res.pending_entries \
                and abs(s.get("final_equity", risk["start_capital_pln"]) - risk["start_capital_pln"]) < 0.5:
            idle.setdefault(f"{start:%d.%m}", []).append(f"{tag} {v['id']}")
            continue
        out.append(f"  {tag} {v['id']}: {s.get('final_equity', risk['start_capital_pln']):.0f} zł "
                   f"({s.get('return_pct', 0):+.1f}%), {s['trades']} tr., od {start:%d.%m}")
        out += paper_activity(v, res, md, positions_shown=v["id"] in shown)
    if idle:
        out.append(f"  Bez transakcji ({risk['start_capital_pln']:.0f} zł): "
                   + " · ".join(f"{', '.join(ids)} od {d}" for d, ids in idle.items()))
    out.append("👑 mistrz (sygnały wyżej) · 🥊 pretendent · 🧪 eksperyment (tylko na niby). Litera w ID = strategia.")
    out.append("Sygnały z reguł, nie porada. Limit = ostatnie zamknięcie. W nawiasie symbol w XTB.")
    return "\n".join(out)


def paper_activity(v: dict, res: Result, md: MarketData, positions_shown: bool = False) -> list[str]:
    """Co portfel na niby zrobił: transakcje zamknięte w ostatniej przetworzonej sesji i otwarte pozycje.

    Pozycje mistrzów wysyłających sygnały są już opisane wyżej (z planem wyjścia) – wtedy positions_shown=True.
    """
    lines = []
    tr = res.trades
    if res.last_date is not None and len(tr):
        last = pd.Timestamp(res.last_date)
        for t in tr[pd.to_datetime(tr["exit_date"]) == last].itertuples():
            why = {"stop": "stop loss", "signal": "sygnał wyjścia", "time": "limit czasu"}.get(t.reason, t.reason)
            chg = (t.exit_price / t.entry_price - 1) * 100
            lines.append(f"     ✔️ zamknięta: {display_name(t.symbol)} {chg:+.1f}% ({t.pnl_pln:+.2f} zł), {why}, "
                         f"{int(t.days)} ses.")
    if not positions_shown:
        for p in res.positions:
            chg = (p.last_close / p.entry_price - 1) * 100
            qty = f"{int(p.shares)} szt." if p.market == "GPW" else f"{p.shares:.3f} szt."
            lines.append(f"     • {display_name(p.symbol)} {qty} {pd.Timestamp(p.entry_date):%d.%m} po "
                         f"{_fmt_price(p.entry_price, p.market)}, teraz {chg:+.1f}%, SL {_fmt_price(p.stop, p.market)}")
    return lines


def write_daily(md: MarketData, reg: dict, results: dict[str, Result], risk: dict, message: str) -> None:
    day = md.last_date.strftime("%Y-%m-%d")
    (REPORTS / "daily").mkdir(parents=True, exist_ok=True)
    (REPORTS / "daily" / f"{day}.md").write_text(message + "\n", encoding="utf-8")
    (REPORTS / "latest.md").write_text(message + "\n", encoding="utf-8")
    summ = {"data_until": day, "variants": {}}
    for v in V.active(reg):
        res = results[v["id"]]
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


def weekly_report(md: MarketData, reg: dict, paper: dict[str, Result], hist: dict[str, dict], changes: list[str], risk: dict,
                  extra_lines: list[str] | None = None) -> str:
    day = md.last_date.strftime("%Y-%m-%d")
    out = [f"🗓 Raport tygodniowy ({day})", ""]
    if changes:
        out.append("Zmiany optymalizatora:")
        out += [f"  • {c}" for c in changes]
    else:
        out.append("Optymalizator: bez zmian w tym tygodniu.")
    out.append("")
    out.append("Wersje – na niby | historia 5 lat (po podatku; R = śr. wynik w jedn. ryzyka; DD = maks. spadek):")
    for v in V.active(reg):
        s = summary(paper[v["id"]].trades, paper[v["id"]].equity, risk["start_capital_pln"])
        h = hist.get(v["id"], {})
        tag = "🧪" if V.is_experimental(v) else "👑" if v["role"] == "champion" else "🥊"
        out.append(f"  {tag} {v['id']}: {s.get('return_pct', 0):+.1f}% ({s['trades']} tr.) | "
                   f"{h.get('return_pct', 0):+.1f}% ({h.get('return_after_tax_pct', 0):+.1f}%), "
                   f"{h.get('trades', 0)} tr., R {h.get('avg_r', 0):.2f}, DD {h.get('max_drawdown_pct', 0):.1f}%")
    if extra_lines:
        out.append("")
        out += extra_lines
    out.append("")
    out.append("Historia na dzisiejszym składzie indeksów (bez spółek, które wypadły) – raczej zawyżona. "
               "Liczą się wyniki na niby.")
    text = "\n".join(out)
    (REPORTS / "weekly").mkdir(parents=True, exist_ok=True)
    (REPORTS / "weekly" / f"{day}.md").write_text(text + "\n", encoding="utf-8")
    return text
