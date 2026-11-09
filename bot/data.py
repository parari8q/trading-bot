"""Pobieranie i przechowywanie dziennych notowań.

Źródła: Yahoo Finance (yfinance), zapasowo Stooq. Notowania są zapisywane w
data/prices/*.csv i commitowane do repozytorium, żeby analizy dało się robić
także bez dostępu do internetu.
"""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import yaml

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
PRICES_DIR = ROOT / "data" / "prices"
COLUMNS = ["Open", "High", "Low", "Close", "Volume"]
HISTORY_YEARS = 12


@dataclass
class Instrument:
    key: str            # nazwa pliku / identyfikator, np. "PKN.WA", "INDEX_GPW", "USDPLN"
    market: str         # "GPW", "US" albo "FX"
    yahoo: list[str]
    stooq: str | None
    kind: str           # "stock", "index", "fx"


def load_config(name: str) -> dict:
    with open(ROOT / "config" / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


_NAMES: dict | None = None


def display_name(symbol: str) -> str:
    """Czytelna nazwa do wiadomości, np. 'Alior Bank (ALR)' zamiast 'ALR.WA'."""
    global _NAMES
    if _NAMES is None:
        try:
            _NAMES = load_config("universe.yaml").get("names", {}) or {}
        except Exception:  # noqa: BLE001
            _NAMES = {}
    ticker = symbol.replace(".WA", "")
    name = _NAMES.get(symbol)
    return f"{name} ({ticker})" if name and name.upper() != ticker.upper() else ticker


def stooq_symbol(ticker: str, market: str) -> str:
    if market == "GPW":
        return ticker.replace(".WA", "").lower()
    return ticker.lower() + ".us"


def instruments(universe: dict | None = None) -> list[Instrument]:
    universe = universe or load_config("universe.yaml")
    out: list[Instrument] = []
    for market, m in universe["markets"].items():
        idx = m["index"]
        out.append(Instrument(f"INDEX_{market}", market, list(idx["yahoo"]), idx.get("stooq"), "index"))
        for t in m["stocks"]:
            out.append(Instrument(t, market, [t], stooq_symbol(t, market), "stock"))
    fx = universe["fx"]["USDPLN"]
    out.append(Instrument("USDPLN", "FX", list(fx["yahoo"]), fx.get("stooq"), "fx"))
    if "vix" in universe:
        v = universe["vix"]
        out.append(Instrument("VIX", "FX", list(v["yahoo"]), v.get("stooq"), "vix"))
    return out


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    idx = pd.to_datetime(df.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    df.index = idx.normalize()
    df.index.name = "Date"
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = 0.0 if c == "Volume" else df.get("Close")
    df = df[COLUMNS].astype(float)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    df = df[(df["Close"] > 0) & (df["Open"] > 0)]
    # Yahoo wstawia dla GPW "sztuczne" sesje w dni wolne (zerowy obrót, O=H=L=C).
    # W rzeczywistości nie da się wtedy handlować – usuwamy je.
    flat = (df["Volume"] <= 0) & (df["Open"] == df["High"]) & (df["High"] == df["Low"]) & (df["Low"] == df["Close"])
    df = df[~flat]
    return df


def fetch_yahoo(symbol: str, start: pd.Timestamp | None) -> pd.DataFrame | None:
    try:
        import yfinance as yf
    except ImportError:
        return None
    try:
        t = yf.Ticker(symbol)
        if start is None:
            df = t.history(period=f"{HISTORY_YEARS}y", auto_adjust=True)
        else:
            df = t.history(start=start.strftime("%Y-%m-%d"), auto_adjust=True)
        if df is None or df.empty:
            return None
        return _normalize(df)
    except Exception as e:  # noqa: BLE001
        log.warning("Yahoo %s: %s", symbol, e)
        return None


def fetch_stooq(symbol: str) -> pd.DataFrame | None:
    import requests

    url = f"https://stooq.pl/q/d/l/?s={symbol}&i=d"
    try:
        r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code != 200 or not r.text.startswith("Data"):
            return None
        df = pd.read_csv(io.StringIO(r.text))
        df = df.rename(columns={"Data": "Date", "Otwarcie": "Open", "Najwyzszy": "High",
                                "Najnizszy": "Low", "Zamkniecie": "Close", "Wolumen": "Volume"})
        df = df.set_index("Date")
        return _normalize(df)
    except Exception as e:  # noqa: BLE001
        log.warning("Stooq %s: %s", symbol, e)
        return None


def _path(key: str) -> Path:
    safe = key.replace("^", "").replace("=", "_")
    return PRICES_DIR / f"{safe}.csv"


def read_cached(key: str) -> pd.DataFrame | None:
    p = _path(key)
    if not p.exists():
        return None
    df = pd.read_csv(p, index_col="Date", parse_dates=True)
    return _normalize(df) if not df.empty else None


def save_cached(key: str, df: pd.DataFrame) -> None:
    PRICES_DIR.mkdir(parents=True, exist_ok=True)
    out = df.round(6)
    out.index.name = "Date"
    out.to_csv(_path(key))


MIN_FULL_ROWS = 260


SOURCES_FILE = "_sources.json"


def _sources() -> dict:
    import json
    f = PRICES_DIR / SOURCES_FILE
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _set_source(key: str, source: str) -> None:
    import json
    src = _sources()
    src[key] = source
    PRICES_DIR.mkdir(parents=True, exist_ok=True)
    (PRICES_DIR / SOURCES_FILE).write_text(json.dumps(src, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _best_fetch(inst: Instrument, start: pd.Timestamp | None = None) -> tuple[pd.DataFrame | None, str | None]:
    """Pełne pobranie: próbuje wszystkich źródeł i wybiera najdłuższą historię."""
    best, best_src = None, None
    for sym in inst.yahoo:
        df = fetch_yahoo(sym, start)
        if df is not None and not df.empty and (best is None or len(df) > len(best)):
            best, best_src = df, f"yahoo:{sym}"
        if best is not None and len(best) >= MIN_FULL_ROWS:
            return best, best_src
    if inst.stooq:
        df = fetch_stooq(inst.stooq)
        if df is not None and not df.empty and (best is None or len(df) > len(best)):
            best, best_src = df, f"stooq:{inst.stooq}"
    return best, best_src


def _fetch_from(source: str, start: pd.Timestamp | None) -> pd.DataFrame | None:
    kind, sym = source.split(":", 1)
    return fetch_yahoo(sym, start) if kind == "yahoo" else fetch_stooq(sym)


def update_instrument(inst: Instrument) -> pd.DataFrame | None:
    """Dociąga nowe notowania. Zawsze z TEGO SAMEGO źródła co zapisana historia
    (np. indeks WIG20 i ETF na WIG20 mają zupełnie inne poziomy cen – nie wolno ich mieszać)."""
    cached = read_cached(inst.key)
    source = _sources().get(inst.key)
    if cached is not None and (len(cached) < MIN_FULL_ROWS or source is None):
        cached = None  # za krótka historia albo nieznane źródło – pobierz całość od nowa
    new = None
    if cached is not None:
        new = _fetch_from(source, cached.index[-1] - pd.Timedelta(days=10))
        if new is not None and not new.empty:
            overlap = cached.index.intersection(new.index)
            if len(overlap) > 0 and abs(cached.loc[overlap[0], "Close"] / new.loc[overlap[0], "Close"] - 1) > 0.002:
                # Korekta wsteczna (dywidenda/split) – pobierz całą historię z tego samego źródła.
                full = _fetch_from(source, None)
                if full is not None and len(full) >= MIN_FULL_ROWS:
                    save_cached(inst.key, full)
                    return full
            new = pd.concat([cached[~cached.index.isin(new.index)], new]).sort_index()
            save_cached(inst.key, new)
            return new
        return cached
    full, src = _best_fetch(inst)
    if full is None or full.empty:
        log.warning("Brak danych dla %s", inst.key)
        return None
    save_cached(inst.key, full)
    _set_source(inst.key, src)
    return full


def update_all() -> dict[str, pd.DataFrame]:
    out = {}
    for inst in instruments():
        df = update_instrument(inst)
        if df is not None and not df.empty:
            out[inst.key] = df
    return out


@dataclass
class MarketData:
    prices: dict[str, pd.DataFrame]      # tylko akcje
    market_of: dict[str, str]            # symbol -> "GPW"/"US"
    index: dict[str, pd.DataFrame]       # market -> notowania indeksu
    usdpln: pd.Series                    # kurs USD/PLN (Close)
    vix: pd.Series | None = None         # indeks strachu VIX (Close)

    @property
    def last_date(self) -> pd.Timestamp:
        return max(df.index[-1] for df in self.prices.values())


def synthetic_index(prices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Indeks równoważony zbudowany z akcji – zapas, gdy nie da się pobrać prawdziwego."""
    rets = pd.DataFrame({k: v["Close"].pct_change() for k, v in prices.items()})
    level = (1 + rets.mean(axis=1, skipna=True).fillna(0)).cumprod() * 100
    df = pd.DataFrame({"Open": level, "High": level, "Low": level, "Close": level, "Volume": 0.0})
    return df


def _splice_index(idx: pd.DataFrame, members: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Jeśli prawdziwy indeks ma krótszą historię niż spółki, dokleja wcześniej indeks syntetyczny."""
    if not members:
        return idx
    first_stock = min(df.index[0] for df in members.values())
    if idx.index[0] <= first_stock + pd.Timedelta(days=30):
        return idx
    synth = synthetic_index(members)
    synth = synth[synth.index < idx.index[0]]
    if synth.empty:
        return idx
    scale = float(idx["Close"].iloc[0]) / float(synth["Close"].iloc[-1])
    synth = synth.copy()
    for c in ["Open", "High", "Low", "Close"]:
        synth[c] = synth[c] * scale
    log.info("Indeks: doklejono syntetyczną historię przed %s", idx.index[0].date())
    return pd.concat([synth, idx]).sort_index()


def load_market_data(raw: dict[str, pd.DataFrame] | None = None, min_rows: int = 260) -> MarketData:
    insts = instruments()
    if raw is None:
        raw = {}
        for inst in insts:
            df = read_cached(inst.key)
            if df is not None:
                raw[inst.key] = df
    prices, market_of, index = {}, {}, {}
    for inst in insts:
        df = raw.get(inst.key)
        if inst.kind == "stock" and df is not None and len(df) >= min_rows:
            prices[inst.key] = df
            market_of[inst.key] = inst.market
    for market in {i.market for i in insts if i.kind == "stock"}:
        idx = raw.get(f"INDEX_{market}")
        if idx is None or len(idx) < min_rows:
            members = {k: v for k, v in prices.items() if market_of[k] == market}
            if members:
                log.warning("Indeks %s niedostępny – używam indeksu syntetycznego", market)
                idx = synthetic_index(members)
        if idx is not None:
            idx = _splice_index(idx, {k: v for k, v in prices.items() if market_of[k] == market})
            index[market] = idx
    fx = raw.get("USDPLN")
    if fx is None or fx.empty:
        log.warning("Brak kursu USD/PLN – używam stałej 4.0")
        all_dates = sorted(set().union(*[set(df.index) for df in prices.values()])) if prices else []
        usdpln = pd.Series(4.0, index=pd.DatetimeIndex(all_dates))
    else:
        usdpln = fx["Close"]
    vix_df = raw.get("VIX")
    vix = vix_df["Close"] if vix_df is not None and len(vix_df) >= min_rows else None
    if vix is None:
        log.warning("Brak danych VIX – filtr nerwowości rynku będzie przepuszczał wszystkie sygnały")
    return MarketData(prices, market_of, index, usdpln, vix)


def health(md: MarketData, lookback: int = 5, jump: float = 0.25) -> list[str]:
    """Kontrola jakości danych przed wysłaniem sygnałów."""
    issues = []
    for market in sorted(set(md.market_of.values())):
        syms = [s for s, m in md.market_of.items() if m == market]
        last = max(md.prices[s].index[-1] for s in syms)
        stale = [s for s in syms if md.prices[s].index[-1] < last]
        if stale:
            issues.append(f"{market}: brak świeżych notowań dla {', '.join(display_name(x) for x in sorted(stale))} (pomijane dziś)")
        for s in syms:
            r = md.prices[s]["Close"].pct_change().iloc[-lookback:]
            big = r[r.abs() > jump]
            for d, x in big.items():
                issues.append(f"{display_name(s)}: ruch {x:+.0%} w dniu {d:%d.%m} – sprawdź, czy to nie błąd danych")
    if md.vix is None:
        issues.append("brak danych VIX – filtr nerwowości nieaktywny")
    return issues
