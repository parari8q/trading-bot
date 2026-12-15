"""Dane z trwającej sesji (etap 2 aplikacji): świece 5-minutowe z Yahoo i podgląd „na żywo”.

Uruchamiane co ok. 15 minut w trakcie sesji przez workflow aplikacji (eksport z `--live`).
Tylko do podglądu w aplikacji – NIE zmienia zamrożonych portfeli ani dzienników na niby.
Portfele na niby nadal liczą się wyłącznie na zamkniętych sesjach (bot.cli daily).

Opóźnienia: Yahoo podaje notowania GPW z ok. 15-minutowym opóźnieniem, USA praktycznie na żywo.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

from .strategies import STRATEGIES

log = logging.getLogger(__name__)

SESSION = {"GPW": ("Europe/Warsaw", (9, 0), (17, 5)), "US": ("America/New_York", (9, 30), (16, 0))}
DELAY_MIN = {"GPW": 15, "US": 0}


@dataclass
class LiveQuote:
    symbol: str
    market: str
    bars: pd.DataFrame          # świece 5-min (indeks w UTC), kilka ostatnich dni
    today: pd.Series | None     # dzisiejsza (niepełna) świeca dzienna z 5-min: Open/High/Low/Close/Volume
    session_date: pd.Timestamp | None  # data sesji dzisiejszej świecy (czas rynku)
    last_time: pd.Timestamp | None     # czas ostatniej świecy 5-min (UTC)


def fetch_intraday(symbols: list[str], period: str = "5d", interval: str = "5m") -> dict[str, pd.DataFrame]:
    """Świece intraday z Yahoo dla wielu spółek naraz. Błędy pobierania = pusty wynik (aplikacja pokaże dane dzienne)."""
    try:
        import yfinance as yf
    except ImportError:
        return {}
    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(symbols), 40):
        chunk = symbols[i:i + 40]
        try:
            raw = yf.download(chunk, period=period, interval=interval, group_by="ticker", auto_adjust=False,
                              progress=False, threads=True, prepost=False)
        except Exception as e:  # noqa: BLE001
            log.warning("Yahoo intraday: %s", e)
            continue
        if raw is None or raw.empty:
            continue
        for sym in chunk:
            try:
                df = raw[sym] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            df = clean_intraday(df)
            if df is not None and len(df):
                out[sym] = df
    return out


def clean_intraday(df: pd.DataFrame) -> pd.DataFrame | None:
    if df is None or df.empty:
        return None
    df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float).dropna(subset=["Open", "High", "Low", "Close"])
    df = df[(df["Close"] > 0)]
    idx = pd.to_datetime(df.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    df.index = idx
    return df[~df.index.duplicated(keep="last")].sort_index()


def session_open(market: str, now: pd.Timestamp) -> bool:
    tz, start, end = SESSION[market]
    t = now.tz_convert(tz)
    return t.weekday() < 5 and start <= (t.hour, t.minute) < end


def build_quote(symbol: str, market: str, bars: pd.DataFrame) -> LiveQuote:
    tz = SESSION[market][0]
    local_days = bars.index.tz_convert(tz).normalize().tz_localize(None)
    last_day = local_days[-1]
    day = bars[local_days == last_day]
    today = pd.Series({"Open": day["Open"].iloc[0], "High": day["High"].max(), "Low": day["Low"].min(),
                       "Close": day["Close"].iloc[-1], "Volume": day["Volume"].sum()})
    return LiveQuote(symbol, market, bars, today, last_day, bars.index[-1])


def with_today(daily: pd.DataFrame, q: LiveQuote) -> pd.DataFrame:
    """Dzienne notowania + dzisiejsza niepełna świeca (jeśli jest nowsza niż ostatnia zamknięta sesja)."""
    if q.today is None or q.session_date is None or (len(daily) and q.session_date <= daily.index[-1]):
        return daily
    row = pd.DataFrame([q.today.values], columns=q.today.index, index=pd.DatetimeIndex([q.session_date], name=daily.index.name))
    return pd.concat([daily, row[daily.columns]])


def provisional_signals(md, variants: list[dict], quotes: dict[str, LiveQuote], full_params, in_universe) -> list[dict]:
    """Sygnały, które powstałyby, gdyby sesja zamknęła się po obecnej cenie (wstępne – do potwierdzenia po zamknięciu)."""
    out: dict[tuple, dict] = {}
    for v in variants:
        p = full_params(v)
        for sym, q in quotes.items():
            if sym not in md.prices or not in_universe(md, sym, p):
                continue
            market = md.market_of[sym]
            idx = md.index.get(market)
            daily = md.prices[sym]
            df = with_today(daily, q)
            if idx is None or len(df) == len(daily):
                continue
            idx_today = idx if len(idx) and idx.index[-1] >= df.index[-1] else pd.concat(
                [idx, idx.iloc[[-1]].set_axis(pd.DatetimeIndex([df.index[-1]], name=idx.index.name))])
            try:
                prep = STRATEGIES[v["strategy"]].prepare(df, idx_today, p)
            except Exception:  # noqa: BLE001
                continue
            if not bool(prep["entry"].iloc[-1]):
                continue
            key = (sym, v["strategy"])
            if key in out:
                out[key]["variants"].append(v["id"])
                continue
            atr = float(prep["atr"].iloc[-1])
            close = float(df["Close"].iloc[-1])
            out[key] = {"symbol": sym, "market": market, "strategy": v["strategy"], "variants": [v["id"]],
                        "price": round(close, 4), "stop": round(close - float(p["stop_atr"]) * atr, 4),
                        "time": q.last_time.strftime("%Y-%m-%dT%H:%M:%SZ"), "i": len(df) - 1, "df": df,
                        "index_df": idx_today, "params": p}
    return list(out.values())
