"""Najnowsze nagłówki o spółce – tylko informacyjnie, przy sygnałach kupna.

Nie wpływają na decyzje bota (nie da się ich rzetelnie sprawdzić na historii).
Źródła: Google News RSS (po nazwie spółki, po polsku dla GPW, po angielsku dla USA),
zapasowo wiadomości z Yahoo Finance. Każdy błąd = brak nagłówków, nigdy awaria raportu.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote

log = logging.getLogger(__name__)


def _google(query: str, lang: str) -> list[tuple[datetime, str, str]]:
    import requests

    hl, gl, ceid = ("pl", "PL", "PL:pl") if lang == "pl" else ("en-US", "US", "US:en")
    url = f"https://news.google.com/rss/search?q={quote(query)}&hl={hl}&gl={gl}&ceid={ceid}"
    r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    out = []
    for item in ET.fromstring(r.content).iter("item"):
        title = (item.findtext("title") or "").strip()
        source = (item.findtext("source") or "").strip()
        if source and title.endswith(" - " + source):
            title = title[: -len(source) - 3]
        try:
            when = parsedate_to_datetime(item.findtext("pubDate"))
        except Exception:  # noqa: BLE001
            continue
        out.append((when, title, source))
    return out


def _yahoo(symbol: str) -> list[tuple[datetime, str, str]]:
    import yfinance as yf

    out = []
    for n in yf.Ticker(symbol).news or []:
        c = n.get("content", n)
        title = c.get("title")
        if not title:
            continue
        if c.get("pubDate"):
            when = datetime.fromisoformat(c["pubDate"].replace("Z", "+00:00"))
        elif n.get("providerPublishTime"):
            when = datetime.fromtimestamp(n["providerPublishTime"], tz=timezone.utc)
        else:
            continue
        prov = c.get("provider")
        source = prov.get("displayName", "") if isinstance(prov, dict) else n.get("publisher", "")
        out.append((when, title, source))
    return out


def headlines(symbol: str, market: str, name: str | None = None, max_items: int = 3, days: int = 4) -> list[str]:
    items: list[tuple[datetime, str, str]] = []
    try:
        if market == "GPW":
            items = _google(f'"{name or symbol.replace(".WA", "")}" akcje', "pl")
        else:
            items = _google(f"{symbol} stock", "en")
    except Exception as e:  # noqa: BLE001
        log.info("Google News %s: %s", symbol, e)
    if not items:
        try:
            items = _yahoo(symbol)
        except Exception as e:  # noqa: BLE001
            log.info("Yahoo news %s: %s", symbol, e)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    items = sorted((i for i in items if i[0] >= cutoff), key=lambda x: x[0], reverse=True)
    out, seen = [], set()
    for when, title, source in items:
        key = title.lower()[:60]
        if key in seen:
            continue
        seen.add(key)
        t = title if len(title) <= 110 else title[:107] + "…"
        out.append(f"{when.astimezone(timezone(timedelta(hours=1))):%d.%m} {t}" + (f" ({source})" if source else ""))
        if len(out) >= max_items:
            break
    return out


def earnings_warning(symbol: str, market: str, days: int = 10) -> str | None:
    """Ostrzeżenie o zbliżającej się publikacji wyników (tylko USA – dla GPW brak darmowych danych)."""
    if market != "US":
        return None
    try:
        import yfinance as yf

        cal = yf.Ticker(symbol).calendar
        dates = cal.get("Earnings Date") if isinstance(cal, dict) else None
        if not dates:
            return None
        today = datetime.now(timezone.utc).date()
        nxt = min((d if not isinstance(d, datetime) else d.date()) for d in dates)
        delta = (nxt - today).days
        if 0 <= delta <= days:
            return f"⚠️ Wyniki kwartalne za {delta} dni ({nxt:%d.%m}) – ryzyko luki cenowej"
    except Exception as e:  # noqa: BLE001
        log.info("Earnings %s: %s", symbol, e)
    return None
