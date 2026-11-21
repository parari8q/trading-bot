"""Czy wejścia na niby były osiągalne dla człowieka, który dostał raport?

Symulacja zakłada, że zlecenie z limitem (= zamknięcie z dnia sygnału) leży w XTB od otwarcia
sesji. Tymczasem Yahoo publikuje dzienne notowania GPW z opóźnieniem, a GitHub uruchamia bota
z kilkugodzinnym poślizgiem – raport z sygnałem GPW przychodzi zwykle ok. 14:30, w trakcie sesji.

Ten moduł:
  * zapisuje godzinę każdego wysłanego raportu (`state/report_log.csv`),
  * co tydzień sprawdza na notowaniach 15-minutowych z Yahoo, czy po godzinie raportu kurs
    jeszcze zszedł do limitu (z tym samym buforem realizacji co w symulacji).

Tylko pomiar – nie zmienia zamrożonych dzienników ani zasad symulacji.
"""
from __future__ import annotations

import logging
from datetime import time

import pandas as pd

from . import portfolio
from . import variants as V
from .data import ROOT, MarketData, display_name

REPORT_LOG = ROOT / "state" / "report_log.csv"
LOG_COLS = ["sent_utc", "gpw_data", "us_data"]
SESSION_HOURS = {"GPW": ("Europe/Warsaw", time(9, 0), time(17, 0)),
                 "US": ("America/New_York", time(9, 30), time(16, 0))}

log = logging.getLogger(__name__)


def log_report(md: MarketData, now: pd.Timestamp) -> None:
    """Dopisuje godzinę wysłania raportu i daty danych, na których był policzony."""
    g, u = md.market_last("GPW"), md.market_last("US")
    row = pd.DataFrame([[now.tz_convert("UTC").strftime("%Y-%m-%d %H:%M"),
                         g.strftime("%Y-%m-%d") if g is not None else "",
                         u.strftime("%Y-%m-%d") if u is not None else ""]], columns=LOG_COLS)
    REPORT_LOG.parent.mkdir(parents=True, exist_ok=True)
    row.to_csv(REPORT_LOG, mode="a", header=not REPORT_LOG.exists(), index=False)


def read_log() -> pd.DataFrame:
    if not REPORT_LOG.exists():
        return pd.DataFrame(columns=LOG_COLS)
    df = pd.read_csv(REPORT_LOG, dtype=str).fillna("")
    df["sent_utc"] = pd.to_datetime(df["sent_utc"], utc=True)
    return df.sort_values("sent_utc")


def first_report(signal_date: pd.Timestamp, market: str, rlog: pd.DataFrame) -> pd.Timestamp | None:
    """Pierwszy wysłany raport policzony na danych z dnia sygnału (lub późniejszych)."""
    col = "gpw_data" if market == "GPW" else "us_data"
    ok = rlog[(rlog[col] != "") & (pd.to_datetime(rlog[col].where(rlog[col] != ""), errors="coerce") >= signal_date)]
    return None if ok.empty else ok["sent_utc"].iloc[0]


def session_bounds(day: pd.Timestamp, market: str) -> tuple[pd.Timestamp, pd.Timestamp]:
    tz, o, c = SESSION_HOURS[market]
    d = pd.Timestamp(day).date()
    return (pd.Timestamp.combine(d, o).tz_localize(tz).tz_convert("UTC"),
            pd.Timestamp.combine(d, c).tz_localize(tz).tz_convert("UTC"))


def fetch_intraday(symbol: str, day: pd.Timestamp) -> pd.DataFrame | None:
    """Notowania 15-minutowe z Yahoo (dostępne ok. 60 dni wstecz), indeks w UTC."""
    try:
        import yfinance as yf

        d = pd.Timestamp(day)
        df = yf.Ticker(symbol).history(start=d.strftime("%Y-%m-%d"),
                                       end=(d + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                                       interval="15m", auto_adjust=False)
        if df is None or df.empty:
            return None
        df.index = df.index.tz_convert("UTC")
        return df
    except Exception as e:  # noqa: BLE001
        log.warning("Notowania 15-min %s: %s", symbol, e)
        return None


def recent_entries(reg: dict, since: pd.Timestamp) -> dict[tuple[str, str], list[str]]:
    """(symbol, data wejścia) -> lista wersji, które kupiły (zamknięte i otwarte pozycje)."""
    out: dict[tuple[str, str], list[str]] = {}
    for v in V.active(reg):
        rows = []
        tr = portfolio.ledger(v["id"])
        if tr is not None and len(tr):
            rows += [(r.symbol, str(pd.Timestamp(r.entry_date).date())) for r in tr.itertuples()]
        st = portfolio.load_state(v["id"]) or {}
        rows += [(p.symbol, str(pd.Timestamp(p.entry_date).date())) for p in st.get("positions", [])]
        for key in rows:
            if pd.Timestamp(key[1]) >= since and v["id"] not in out.setdefault(key, []):
                out[key].append(v["id"])
    return out


def check(md: MarketData, reg: dict, costs: dict, days: int = 7, fetch=fetch_intraday,
          rlog: pd.DataFrame | None = None) -> list[str]:
    """Linie do raportu tygodniowego: które wejścia z ostatnich `days` dni były osiągalne po raporcie."""
    rlog = read_log() if rlog is None else rlog
    since = md.last_date - pd.Timedelta(days=days)
    entries = recent_entries(reg, since)
    if not entries:
        return []
    buf = costs.get("limit_fill_buffer", 0.0)
    lines, ok_n, known_n = [], 0, 0
    for (sym, ed), vids in sorted(entries.items(), key=lambda kv: kv[0][1]):
        market = md.market_of.get(sym, "US")
        px = md.prices.get(sym)
        entry_day = pd.Timestamp(ed)
        name = f"{display_name(sym)} {entry_day:%d.%m} ({', '.join(vids)})"
        if px is None or entry_day not in px.index or px.index.get_loc(entry_day) == 0:
            lines.append(f"  • {name}: brak danych do sprawdzenia")
            continue
        signal_day = px.index[px.index.get_loc(entry_day) - 1]
        limit = float(px.loc[signal_day, "Close"])
        sent = first_report(signal_day, market, rlog)
        opens, closes = session_bounds(entry_day, market)
        if sent is None:
            lines.append(f"  • {name}: brak zapisu godziny raportu")
            continue
        t = sent.tz_convert("Europe/Warsaw").strftime("%d.%m %H:%M")  # czas polski
        if sent <= opens:
            ok_n += 1
            known_n += 1
            lines.append(f"  • {name}: ✅ raport przed otwarciem ({t})")
            continue
        if sent >= closes:
            known_n += 1
            lines.append(f"  • {name}: ❌ raport dopiero po sesji ({t}) – wejście nieosiągalne")
            continue
        bars = fetch(sym, entry_day)
        after = None if bars is None else bars[bars.index >= sent.floor("15min")]
        if after is None or after.empty:
            lines.append(f"  • {name}: raport {t}, brak notowań 15-min do sprawdzenia")
            continue
        known_n += 1
        low = float(after["Low"].min())
        unit = "zł" if market == "GPW" else "$"
        if low <= limit * (1 - buf):
            ok_n += 1
            lines.append(f"  • {name}: ✅ raport {t}, potem kurs zszedł do {low:.2f} {unit} (limit {limit:.2f})")
        else:
            lines.append(f"  • {name}: ❌ raport {t}, potem minimum {low:.2f} {unit} – powyżej limitu {limit:.2f}")
    head = (f"Czy wejścia na niby były osiągalne po godzinie raportu (ostatnie {days} dni): "
            f"{ok_n} z {known_n} sprawdzonych" if known_n else
            f"Czy wejścia na niby były osiągalne po godzinie raportu (ostatnie {days} dni): nie dało się sprawdzić")
    return [head + ":"] + lines + [
        "  (Symulacja zakłada zlecenie od otwarcia; ❌ oznacza, że człowiek z raportem by tego nie kupił.)"]


def timing_note(md: MarketData, now: pd.Timestamp | None, next_gpw: pd.Timestamp) -> str | None:
    """Ostrzeżenie w raporcie dziennym, gdy sesja GPW z planu już trwa albo się skończyła."""
    if now is None:
        return None
    opens, closes = session_bounds(next_gpw, "GPW")
    hhmm = now.tz_convert("Europe/Warsaw").strftime("%H:%M")
    if now >= closes:
        return (f"⏰ Sesja GPW {next_gpw:%d.%m} już się zakończyła (raport z {hhmm}) – sygnały GPW są nieaktualne, "
                f"Yahoo nie opublikował jeszcze notowań z tej sesji.")
    if now > opens:
        return (f"⏰ Sesja GPW {next_gpw:%d.%m} już trwa (raport z {hhmm}; Yahoo publikuje notowania GPW z opóźnieniem). "
                f"Kupuj tylko, jeśli kurs jest nadal na limicie lub niżej – wyniki na niby zakładają zlecenie od otwarcia "
                f"(raport tygodniowy sprawdza, czy wejścia były osiągalne).")
    return None
