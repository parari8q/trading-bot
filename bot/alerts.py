"""Własne alerty cenowe właściciela: poziom ustawiony na wykresie w aplikacji → wiadomość na Telegram, gdy cena go dotknie.

Aplikacja jest statyczna, więc alerty leżą w Firestore (ta sama baza co zgłoszenia błędów i wyszukiwarka mieszkań):
`spaces/{kod}/profiles/{id}`. Zna je tylko ten, kto zna długi losowy kod (reguły nie pozwalają wylistować kodów).
Kod powstaje z tokenu Telegrama (funkcja jednokierunkowa) i jest wysyłany właścicielowi na Telegram jako link do aplikacji –
nie ma go w repozytorium ani w logach (oba są publiczne, więc **niczego o alertach tu nie logujemy**).

Pola dokumentu (schemat z reguł bazy): name = symbol, criteria = JSON {"v": poziom, "dir": "up"|"down"}, createdAt,
archived = usunięty przez właściciela, lastReviewAt = kiedy zadziałał, lastReviewNote = cena przy zadziałaniu.

Uruchamiane w GitHub Actions (`alerty.yml`) w godzinach sesji: co ok. minutę świece 1-min z Yahoo. Sprawdzamy wszystkie
świece od ustawienia alertu, więc przerwa w działaniu tylko opóźnia wiadomość. Nic nie składa zleceń.

  python -m bot.alerts [--minutes 350] [--link]
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import logging
import math
import os
import time

import pandas as pd

from . import indices as IX
from . import telegram
from .data import display_name, instruments

log = logging.getLogger(__name__)
KEY = "AIzaSyCWPm4HBU9b2oIuamit9ocsZz8tlOM3mSs"      # publiczny klucz strony (ten sam co w app/report.js)
BASE = "https://firestore.googleapis.com/v1/projects/wyszukiwarka-mieszkan/databases/(default)/documents/spaces/"
APP = "https://parari8q.github.io/trading-bot/"
MAX_ACTIVE = 50
SESSION = {"GPW": ("Europe/Warsaw", (9, 0), (17, 5)), "DE": ("Europe/Berlin", (9, 0), (17, 35)),
           "US": ("America/New_York", (9, 30), (16, 0))}
TAIL_MIN = 20           # notowania GPW przychodzą z ok. 15-min opóźnieniem – sprawdzamy jeszcze chwilę po sesji


class StoreError(Exception):
    """Błąd bazy – bez adresu w treści, bo adres zawiera kod."""


def space_id() -> str | None:
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return None
    return hmac.new(token.encode(), f"alerty-cenowe:{chat}".encode(), hashlib.sha256).hexdigest()[:40]


# --- baza ---------------------------------------------------------------------------------------
def _call(method: str, path: str, params=None, body=None) -> dict | None:
    import requests

    try:
        r = requests.request(method, BASE + path, params=[("key", KEY), *(params or [])], json=body, timeout=30)
    except Exception as e:  # noqa: BLE001 – treść wyjątku zawiera adres
        raise StoreError(type(e).__name__) from None
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise StoreError(f"HTTP {r.status_code}")
    return r.json()


def _val(f: dict):
    return next(iter(f.values()), None)


def load(space: str) -> list[dict]:
    out, token = [], ""
    while True:
        res = _call("GET", f"{space}/profiles", [("pageSize", "300"), *([("pageToken", token)] if token else [])]) or {}
        for d in res.get("documents", []):
            a = parse(d["name"].rsplit("/", 1)[1], {k: _val(v) for k, v in d.get("fields", {}).items()})
            if a:
                out.append(a)
        token = res.get("nextPageToken")
        if not token:
            return out[:MAX_ACTIVE]


def parse(aid: str, d: dict) -> dict | None:
    """Dokument → czynny alert albo None (usunięty, już zadziałał, uszkodzony)."""
    if d.get("archived") or d.get("lastReviewAt"):
        return None
    try:
        c = json.loads(d["criteria"])
        level, created = float(c["v"]), pd.Timestamp(d["createdAt"])
    except (KeyError, TypeError, ValueError):
        return None
    if c.get("dir") not in ("up", "down") or not math.isfinite(level) or level <= 0 or created is pd.NaT:
        return None
    created = created.tz_localize("UTC") if created.tzinfo is None else created.tz_convert("UTC")
    inst = instrument(str(d.get("name")))
    return inst and {"id": aid, "level": level, "dir": c["dir"], "created": created, **inst}


def mark(space: str, aid: str, when: pd.Timestamp, price: float) -> None:
    fields = {"lastReviewAt": {"stringValue": f"{when:%Y-%m-%dT%H:%M:%SZ}"}, "lastReviewNote": {"stringValue": f"{price:.4f}"}}
    if _call("PATCH", f"{space}/profiles/{aid}", [("updateMask.fieldPaths", k) for k in fields], {"fields": fields}) is None:
        raise StoreError("brak dokumentu")


# --- instrumenty i sprawdzanie --------------------------------------------------------------------
_STOCKS: dict[str, str] | None = None


def instrument(sym: str) -> dict | None:
    """Symbol z wykresu → rynek, nazwa, jednostka i symbol Yahoo tego samego instrumentu, który widać na wykresie."""
    global _STOCKS
    if _STOCKS is None:
        _STOCKS = {i.key: i.market for i in instruments() if i.market in ("GPW", "US")}
    if sym in IX.INDICES:
        name, ysym, market, _ = IX.INDICES[sym]
        unit = {"US": "$", "DE": "€"}.get(market, "zł") if sym in IX.SEGMENT else "pkt"
        if sym in IX.PROXY and not ysym:                 # polski indeks pokazujemy jako fundusz ETF w złotych
            ysym, name = IX.PROXY[sym]
            unit = "zł"
        return ysym and {"symbol": sym, "yahoo": ysym, "market": market, "name": name, "unit": unit}
    if sym in _STOCKS:
        m = _STOCKS[sym]
        return {"symbol": sym, "yahoo": sym, "market": m, "name": display_name(sym), "unit": "zł" if m == "GPW" else "$"}
    return None


def touched(a: dict, bars: pd.DataFrame) -> pd.Timestamp | None:
    """Pierwsza świeca od ustawienia alertu, która dotknęła poziomu."""
    b = bars[bars.index >= a["created"]]
    hit = b.index[b["High"] >= a["level"]] if a["dir"] == "up" else b.index[b["Low"] <= a["level"]]
    return hit[0] if len(hit) else None


def _fmt(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ").replace(".", ",")


def message(a: dict, t: pd.Timestamp, last: float) -> str:
    delay = " (notowania z ok. 15-min opóźnieniem)" if a["market"] == "GPW" else ""
    return (f"🔔 {a['name']}: {'⬆ kurs doszedł do' if a['dir'] == 'up' else '⬇ kurs spadł do'} {_fmt(a['level'])} {a['unit']}\n"
            f"{t.tz_convert('Europe/Warsaw'):%d.%m, %H:%M}{delay} · ostatnio {_fmt(last)} {a['unit']}\n"
            f"Twój alert cenowy, nie sygnał strategii.\n{APP}#/chart/{a['symbol']}")


def fetch(symbols: list[str], period: str) -> dict[str, pd.DataFrame]:
    from .live import fetch_intraday

    return fetch_intraday(symbols, period=period, interval="1m")


def check(space: str, seen_days: set, sent: dict) -> int:
    """Jedno sprawdzenie wszystkich czynnych alertów. `sent` pamięta wysłane, gdy zapis do bazy się nie udał."""
    for aid, (t, p) in list(sent.items()):
        mark(space, aid, t, p)
        del sent[aid]
    alerts = load(space)
    n = 0
    # pierwszy raz pobieramy kilka dni wstecz (na wypadek przerwy), potem tylko bieżący
    for period in ("5d", "1d"):
        group = [a for a in alerts if (a["id"] in seen_days) == (period == "1d")]
        bars = fetch(sorted({a["yahoo"] for a in group}), period) if group else {}
        for a in group:
            b = bars.get(a["yahoo"])
            if b is None or not len(b):
                continue
            seen_days.add(a["id"])
            t = touched(a, b)
            if t is None:
                continue
            last = float(b["Close"].iloc[-1])
            if telegram.send(message(a, t, last)):
                n += 1
                sent[a["id"]] = (t, last)
                mark(space, a["id"], t, last)
                del sent[a["id"]]
    return n


def market_active(now: pd.Timestamp) -> bool:
    for tz, (oh, om), (ch, cm) in SESSION.values():
        t = now.tz_convert(tz)
        m = t.hour * 60 + t.minute
        if t.weekday() < 5 and oh * 60 + om <= m < ch * 60 + cm + TAIL_MIN:
            return True
    return False


def send_link(space: str) -> bool:
    return telegram.send(
        "🔔 Alerty cenowe w aplikacji\n"
        "Otwórz ten link raz na każdym urządzeniu, na którym chcesz ustawiać alerty:\n"
        f"{APP}#/alerty/kod/{space}\n\n"
        "Jeśli używasz aplikacji z ikony na ekranie telefonu, wklej w niej kod (Wykresy → Alerty):\n"
        f"{space}\n\n"
        "Nie wysyłaj go nikomu: kto go zna, widzi i zmienia Twoje alerty.")


def ensure_link(space: str, force: bool = False) -> None:
    """Link wysyłamy raz (albo na życzenie: --link)."""
    if _call("GET", space) is not None and not force:
        return
    if send_link(space):
        now = f"{pd.Timestamp.now(tz='UTC'):%Y-%m-%dT%H:%M:%SZ}"
        _call("PATCH", space, [("updateMask.fieldPaths", "name"), ("updateMask.fieldPaths", "createdAt")],
              {"fields": {"name": {"stringValue": "trading-alerty"}, "createdAt": {"stringValue": now}}})
        log.info("Link do alertów wysłany na Telegram.")
    else:
        log.warning("Link do alertów NIE wysłany.")


def run(minutes: int = 350, poll: int = 60, link: bool = False) -> None:
    space = space_id()
    if not space:
        log.warning("Brak TELEGRAM_TOKEN/TELEGRAM_CHAT_ID – alerty wyłączone.")
        return
    try:
        ensure_link(space, link)
    except StoreError as e:
        log.warning("Baza alertów: %s", e)
    start, seen, sent, fails = time.time(), set(), {}, 0
    while market_active(pd.Timestamp.now(tz="UTC")) and time.time() - start < minutes * 60:
        try:
            n = check(space, seen, sent)
            fails = 0
            if n:
                log.info("Wysłane alerty: %d", n)
        except StoreError as e:
            fails += 1
            log.warning("Baza alertów: %s", e)
            if fails >= 30:
                raise SystemExit("Baza alertów nie odpowiada od pół godziny") from None
        time.sleep(poll)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=350)
    ap.add_argument("--link", action="store_true", help="wyślij jeszcze raz link łączący aplikację z alertami")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)      # wypisuje symbole przy błędach pobierania
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    run(a.minutes, link=a.link)


if __name__ == "__main__":
    main()
