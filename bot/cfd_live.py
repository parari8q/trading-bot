"""Powiadomienia CFD na czas (Telegram), także gdy aplikacja jest zamknięta – na niby, nic nie składa zleceń.

Uruchamiane w GitHub Actions w trakcie sesji USA: co ~20 s pobiera świece 1-min indeksu z Yahoo, skleja je w 5-min
i liczy te same zasady co `bot/cfd.py` (`simulate_day`). Przy nowym sygnale wysyła na Telegram gotowe zlecenie
(kierunek, SL i TP w punktach), przy wyjściu – „zamknij”. Strategie i rynki: `config/cfd_alerts.yaml`.

Uruchom: python -m bot.cfd_live [--minutes 350]
"""
from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

import pandas as pd
import yaml

from . import cfd as C
from . import telegram
from .data import ROOT

log = logging.getLogger(__name__)
CFG = ROOT / "config" / "cfd_alerts.yaml"
APP = "https://parari8q.github.io/trading-bot/#/asystent/"


def load_cfg() -> dict:
    if CFG.exists():
        return yaml.safe_load(CFG.read_text()) or {}
    return {}


def fetch_1m(sym: str) -> pd.DataFrame:
    import yfinance as yf
    raw = yf.download(sym, period="1d", interval="1m", auto_adjust=False, progress=False, prepost=False)
    return C._clean(raw)


def to_5m(df1: pd.DataFrame, open_t: pd.Timestamp) -> pd.DataFrame:
    """Świece 1-min → 5-min liczone od otwarcia sesji (ostatnia może się jeszcze tworzyć)."""
    if df1.empty:
        return df1
    df1 = df1[df1.index >= open_t]
    g = df1.resample("5min", origin=open_t, label="left", closed="left")
    out = pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(), "Close": g["Close"].last()}).dropna()
    return out


def session_state(now: pd.Timestamp):
    """(otwarcie, zamknięcie) dzisiejszej sesji bieżącego rynku w UTC albo None w weekend."""
    loc = now.tz_convert(C.M.tz)
    if loc.weekday() >= 5:
        return None
    o = loc.normalize() + pd.Timedelta(minutes=C.M.open[0] * 60 + C.M.open[1])
    ch, cm = C.close_for(f"{loc:%Y-%m-%d}")
    c = loc.normalize() + pd.Timedelta(minutes=ch * 60 + cm)
    return o.tz_convert("UTC"), c.tz_convert("UTC")


def history():
    """Wczorajsze zamknięcie i poprzednie sesje (do szerokości szumu) z archiwum 5-min."""
    days = [(d, x) for d, x in C.split_days(C.load_archive()) if C._full_session(x)]
    today = pd.Timestamp.now(tz=C.M.tz).normalize().tz_localize(None)
    days = [(d, x) for d, x in days if d < today]
    prev_close = float(days[-1][1]["Close"].iloc[-1]) if days else None
    return prev_close, [x for _, x in days]


def fmt_order(mk, tr, day, name) -> str:
    sd = abs(tr.entry - tr.stop)
    tp = f"{abs(tr.target - tr.entry):.1f} pkt" if tr.target else ("bez TP – zamknięcie, gdy cena wróci do szumu (dam znać)"
                                                                    if tr.strategy in ("noise", "noise1r", "noise1g") else "bez TP – zamknięcie o czasie (dam znać)")
    side = "⬆ KUP" if tr.dir > 0 else "⬇ SPRZEDAJ"
    t = day.index[tr.entry_i].tz_convert("Europe/Warsaw")
    return (f"🔔 {side} {mk.xtb} po rynku\n{name} · sygnał {t:%H:%M}\n"
            + (f"Stop loss: brak – wersja bez stopu wychodzi tylko przy sprawdzeniu co 30 min (1 R = {sd:.1f} pkt)\n"
               if tr.strategy == "noise" else f"Stop loss: {sd:.1f} pkt (indeks {tr.stop:.1f})\n")
            + f"Take profit: {tp}\n"
            f"Na niby – zlecenie wpisuje się ręcznie w XTB.\n{APP}{mk.id}")


def fmt_exit(mk, tr, day, name) -> str:
    why = {"stop": "zadziałał stop loss", "cel": "osiągnięty cel", "czas": "koniec czasu strategii – zamknij po rynku",
           "powrót do szumu": "cena wróciła do szumu – zamknij po rynku"}.get(tr.reason, tr.reason)
    return f"{'✅' if (tr.r or 0) >= 0 else '⛔'} {mk.xtb}: {why}\n{name} · wynik {tr.r:+.2f} R po kosztach"


def step(mk, strats, day, prev_close, prev_days, complete, st: dict, first: bool) -> list[str]:
    """Jedno sprawdzenie: nowe sygnały i wyjścia od ostatniego razu (st pamięta, co już wysłano)."""
    out = []
    for tr in C.simulate_day(day, prev_close, prev_days, {}, complete):
        if tr.strategy not in strats:
            continue
        key = f"{tr.strategy}|{day.index[tr.entry_i]}"
        done = tr.r is not None
        name = C.STRATEGIES[tr.strategy]["name"]
        if key not in st:
            if not first or tr.entry_i >= len(day) - 1:       # po restarcie nie powtarzamy starych sygnałów
                out.append(fmt_order(mk, tr, day, name))
                if done:
                    out.append(fmt_exit(mk, tr, day, name))
        elif not st[key] and done:
            out.append(fmt_exit(mk, tr, day, name))
        st[key] = done
    return out


def run(minutes: int = 350, poll: int = 20, once: bool = False) -> None:
    cfg = load_cfg()
    markets = cfg.get("markets", {"US100": ["noise", "orb30"]})
    start = time.time()
    state = {}                                   # rynek → {klucz zagrania: zakończone?}
    ctx = {}
    for mid in markets:
        with C.use(mid):
            ctx[mid] = history()
    while True:
        now = pd.Timestamp.now(tz="UTC")
        active = False
        for mid, strats in markets.items():
            with C.use(mid) as mk:
                ss = session_state(now)
                if not ss or not (ss[0] <= now < ss[1] + pd.Timedelta(minutes=2)):
                    continue
                active = True
                try:
                    day = to_5m(C.session_only(fetch_1m(mk.symbols[0])), ss[0])
                except Exception as e:  # noqa: BLE001
                    log.warning("Yahoo %s: %s", mid, e)
                    continue
                if len(day) < 2:
                    continue
                prev_close, prev_days = ctx[mid]
                first = mid not in state
                st = state.setdefault(mid, {})
                for msg in step(mk, strats, day, prev_close, prev_days, now >= ss[1], st, first):
                    ok = telegram.send(msg)
                    log.info("Powiadomienie %s: %s", "wysłane" if ok else "NIE wysłane", msg.splitlines()[0])
        if active and int(time.time() - start) % 1800 < poll:
            log.info("Działa: %s", ", ".join(f"{m} {len(v)} zagrań" for m, v in state.items()) or "czekam na świece")
        if once or time.time() - start > minutes * 60:
            break
        if not active:
            ends = []
            for mid in markets:
                with C.use(mid):
                    x = session_state(now)
                    if x:
                        ends.append(x[1])
            if state or not ends or now > max(ends):       # sesja się skończyła albo dziś jej nie ma
                break
        time.sleep(poll)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=350)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    run(a.minutes, once=a.once)


if __name__ == "__main__":
    main()
