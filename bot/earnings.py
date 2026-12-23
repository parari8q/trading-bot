"""Daty raportów kwartalnych spółek z USA, GPW i DAX (Yahoo) – do ostrzeżeń w aplikacji.

Zapisuje je workflow `wyniki.yml` do state/earnings.json, a eksport przekazuje stronie jako earnings.json.
To tylko informacja: nie wpływa na sygnały, portfele na niby ani zasady. Dla GPW terminy są przybliżone: 23.12.2026
Orlen i PKO zgadzały się z kalendarzem spółek, PGE różniło się o dzień, a przy Pepco Yahoo pominęło raport roczny.

  python -m bot.cli earnings
"""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from .data import ROOT

log = logging.getLogger(__name__)
FILE = ROOT / "state" / "earnings.json"
RECHECK_DAYS = 3        # daleki termin sprawdzamy co kilka dni…
NEAR_DAYS = 14          # …a bliski codziennie, bo spółki potrafią go przesunąć
MAX_AGE_DAYS = 21       # dawno niesprawdzony termin jest niepewny – nie pokazujemy go
BATCH = 40


def upcoming(raw, today: date) -> list[str]:
    """Najbliższy termin z odpowiedzi Yahoo: [dzień] albo [od, do], gdy Yahoo podaje przedział (termin niepotwierdzony)."""
    raw = raw if isinstance(raw, (list, tuple)) else [raw] if raw else []
    days = sorted({d.date() if isinstance(d, datetime) else d for d in raw if isinstance(d, date)})
    if not days or days[-1] < today:
        return []
    if len(days) > 1 and (days[-1] - days[0]).days <= 14:      # przedział
        return [days[0].isoformat(), days[-1].isoformat()]
    return [next(d for d in days if d >= today).isoformat()]


def fetch_one(symbol: str, today: date) -> list[str]:
    import yfinance as yf

    cal = yf.Ticker(symbol).calendar
    return upcoming(cal.get("Earnings Date") if isinstance(cal, dict) else None, today)


def read() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {"symbols": {}}


def due(entry: dict | None, today: date) -> bool:
    if not entry:
        return True
    checked = date.fromisoformat(entry["checked"])
    if checked >= today:
        return False
    if entry["dates"] and date.fromisoformat(entry["dates"][0]) <= today + timedelta(days=NEAR_DAYS):
        return True
    return (today - checked).days >= RECHECK_DAYS


def symbols() -> list[str]:
    """Wszystkie spółki, które mają wykres w aplikacji (GPW, S&P 500, Nasdaq 100, DAX, debiuty); bez indeksów."""
    from . import indices as IX
    from .data import load_market_data

    md = load_market_data()
    return sorted({s for s, seg in md.segment_of.items() if seg in ("WIG20", "mWIG40", "US", "SP500") and s in md.prices}
                  | set(IX.SEGMENT))


def update(syms: list[str] | None = None, fetch=fetch_one, today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    data = read()
    todo = [s for s in (syms if syms is not None else symbols()) if due(data["symbols"].get(s), today)]
    ok = failed = 0

    def one(s):
        try:
            return s, fetch(s, today)
        except Exception as e:  # noqa: BLE001 – brak odpowiedzi: zostaje poprzedni termin
            log.info("Termin wyników %s: %s", s, type(e).__name__)
            return s, None

    with ThreadPoolExecutor(4) as pool:
        for i in range(0, len(todo), BATCH):
            res = list(pool.map(one, todo[i:i + BATCH]))
            good = {s: d for s, d in res if d is not None}
            for s, d in good.items():
                data["symbols"][s] = {"dates": d, "checked": today.isoformat()}
            ok += len(good)
            failed += len(res) - len(good)
            if not good:                 # Yahoo odmawia – nie dobijamy się, spróbuje następny przebieg
                log.warning("Yahoo nie odpowiada na pytania o terminy wyników – przerywam.")
                break
    if ok:
        data["symbols"] = dict(sorted(data["symbols"].items()))
        FILE.write_text(json.dumps(data, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    return {"todo": len(todo), "ok": ok, "failed": failed, "with_date": sum(bool(x["dates"]) for x in data["symbols"].values())}


def export(today: date | None = None) -> dict:
    """{symbol: [dzień]} albo {symbol: [od, do]} – tylko przyszłe i niedawno sprawdzone terminy."""
    today = today or datetime.now(timezone.utc).date()
    fresh = (today - timedelta(days=MAX_AGE_DAYS)).isoformat()
    # dzień zapasu: w USA może być jeszcze „wczoraj”, dokładnie filtruje przeglądarka
    since = (today - timedelta(days=1)).isoformat()
    return {s: x["dates"] for s, x in read()["symbols"].items()
            if x["dates"] and x["dates"][-1] >= since and x["checked"] >= fresh}
