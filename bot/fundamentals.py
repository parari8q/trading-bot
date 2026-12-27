"""C/Z, dywidenda i wartość firmy (Yahoo) – do mapy rynku i skanera w aplikacji.

Zapisuje je workflow `wyniki.yml` do state/fundamentals.json, każdą spółkę co ok. tydzień (to się rzadko zmienia,
a C/Z i wartość firmy eksport i tak przelicza na bieżący kurs). Tylko informacja: strategie z tego nie korzystają.

  python -m bot.cli fundamentals
"""
from __future__ import annotations

import json
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from .data import ROOT

log = logging.getLogger(__name__)
FILE = ROOT / "state" / "fundamentals.json"
RECHECK_DAYS = 7
MAX_AGE_DAYS = 45
MAX_YIELD = 0.25        # dywidenda powyżej 25% kursu to prawie zawsze jednorazowa wypłata albo błąd danych
BATCH = 40


def _pos(x) -> float | None:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0 else None


def parse(info: dict) -> dict | None:
    """Odpowiedź Yahoo → {px, pe | loss, div, cap}. Bez kursu nie ma do czego odnieść reszty."""
    px = _pos(info.get("currentPrice")) or _pos(info.get("regularMarketPrice")) or _pos(info.get("previousClose"))
    if not px:
        return None
    out = {"px": round(px, 4)}
    pe = _pos(info.get("trailingPE"))
    if pe and pe < 1000:
        out["pe"] = round(pe, 2)
    elif isinstance(info.get("trailingEps"), (int, float)) and info["trailingEps"] < 0:
        out["loss"] = 1
    div = _pos(info.get("dividendRate")) or _pos(info.get("trailingAnnualDividendRate")) or 0.0
    if div / px <= MAX_YIELD:
        out["div"] = round(div, 4)
    cap = _pos(info.get("marketCap"))
    if cap:
        out["cap"] = round(cap)
    return out


def fetch_one(symbol: str) -> dict | None:
    import yfinance as yf

    return parse(yf.Ticker(symbol).info or {})


def read() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {"symbols": {}}


def update(syms: list[str] | None = None, fetch=fetch_one, today: date | None = None) -> dict:
    from .earnings import symbols

    today = today or datetime.now(timezone.utc).date()
    data = read()
    old = (today - timedelta(days=RECHECK_DAYS)).isoformat()
    todo = [s for s in (syms if syms is not None else symbols()) if data["symbols"].get(s, {}).get("checked", "") <= old]
    ok = 0

    def one(s):
        try:
            return s, fetch(s)
        except Exception as e:  # noqa: BLE001 – brak odpowiedzi: zostają poprzednie dane
            log.info("Dane finansowe %s: %s", s, type(e).__name__)
            return s, None

    with ThreadPoolExecutor(4) as pool:
        for i in range(0, len(todo), BATCH):
            good = {s: d for s, d in pool.map(one, todo[i:i + BATCH]) if d}
            for s, d in good.items():
                data["symbols"][s] = {**d, "checked": today.isoformat()}
            ok += len(good)
            if not good:                 # Yahoo odmawia – nie dobijamy się, spróbuje następny przebieg
                log.warning("Yahoo nie odpowiada na pytania o dane finansowe – przerywam.")
                break
    if ok:
        data["symbols"] = dict(sorted(data["symbols"].items()))
        FILE.write_text("{\"symbols\": {\n" + ",\n".join(f"{json.dumps(s)}: {json.dumps(d)}" for s, d in data["symbols"].items())
                        + "\n}}\n", encoding="utf-8")
    n = data["symbols"].values()
    return {"todo": len(todo), "ok": ok, "pe": sum("pe" in x for x in n), "loss": sum("loss" in x for x in n),
            "div": sum(bool(x.get("div")) for x in n), "cap": sum("cap" in x for x in n)}


def fresh(today: date | None = None) -> dict[str, dict]:
    since = ((today or datetime.now(timezone.utc).date()) - timedelta(days=MAX_AGE_DAYS)).isoformat()
    return {s: x for s, x in read()["symbols"].items() if x.get("checked", "") >= since}
