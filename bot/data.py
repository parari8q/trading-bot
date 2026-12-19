"""Pobieranie i przechowywanie dziennych notowań.

Źródła: Yahoo Finance (yfinance), zapasowo Stooq. Notowania są zapisywane w
data/prices/*.csv i commitowane do repozytorium, żeby analizy dało się robić
także bez dostępu do internetu.
"""
from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
PRICES_DIR = ROOT / "data" / "prices"
EXTRA_SEGMENTS = {"mWIG40", "SP500"}   # poszerzona baza – nie liczy się do „rdzenia” (kontrola opóźnień, indeks zastępczy)
COLUMNS = ["Open", "High", "Low", "Close", "Volume"]
HISTORY_YEARS = 12


@dataclass
class Instrument:
    key: str            # nazwa pliku / identyfikator, np. "PKN.WA", "INDEX_GPW", "USDPLN"
    market: str         # "GPW", "US" albo "FX"
    yahoo: list[str]
    stooq: str | None
    kind: str           # "stock", "index", "fx"
    segment: str | None = None   # "WIG20", "mWIG40", "US"

    def __post_init__(self):
        # Pojedynczy symbol podany jako tekst zamiast listy byłby iterowany po literach
        # ("ABBV" -> "A", "B", ...) i pobrałby notowania zupełnie innej spółki.
        if isinstance(self.yahoo, str):
            self.yahoo = [self.yahoo]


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
        main_seg = "WIG20" if market == "GPW" else market
        for t in m["stocks"]:
            out.append(Instrument(t, market, [t], stooq_symbol(t, market), "stock", main_seg))
        for t in m.get("stocks_mwig40", []) or []:
            out.append(Instrument(t, market, [t], stooq_symbol(t, market), "stock", "mWIG40"))
        for t in m.get("stocks_sp500", []) or []:
            out.append(Instrument(t, market, [t], stooq_symbol(t, market), "stock", "SP500"))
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


# Godziny zamknięcia (lokalnie) + zapas na aukcję zamknięcia i publikację danych.
CLOSE_TIMES = {"GPW": ("Europe/Warsaw", 17, 30), "US": ("America/New_York", 16, 45), "FX": ("Europe/Warsaw", 23, 30)}


def drop_unfinished(df: pd.DataFrame, market: str, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Usuwa dzisiejszą świecę, jeśli sesja jeszcze się nie skończyła.

    Yahoo w trakcie sesji zwraca niepełną dzienną świecę – jej „zamknięcie” to tylko
    bieżąca cena. Sygnał liczony na takiej świecy byłby fikcją.
    """
    tz, hh, mm = CLOSE_TIMES.get(market, CLOSE_TIMES["FX"])
    now = (now or pd.Timestamp.now(tz="UTC")).tz_convert(tz)
    today = pd.Timestamp(now.date())
    finished = (now.hour, now.minute) >= (hh, mm)
    cutoff = today if not finished else today + pd.Timedelta(days=1)
    return df[df.index < cutoff]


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


def _source_ok(inst: Instrument, source: str | None) -> bool:
    """Czy zapisane źródło na pewno należy do tego instrumentu (np. „yahoo:A” dla ABBV – nie)."""
    if not source or ":" not in source:
        return False
    kind, sym = source.split(":", 1)
    if kind == "yahoo":
        return sym in inst.yahoo
    if kind == "stooq":
        return inst.stooq is not None and sym == inst.stooq
    return False


def _fetch_from(source: str, start: pd.Timestamp | None) -> pd.DataFrame | None:
    kind, sym = source.split(":", 1)
    return fetch_yahoo(sym, start) if kind == "yahoo" else fetch_stooq(sym)


def update_instrument(inst: Instrument) -> pd.DataFrame | None:
    df = _update_instrument(inst)
    if df is None:
        return None
    market = "US" if inst.kind == "vix" else inst.market
    clean = drop_unfinished(df, market)
    if len(clean) != len(df):
        save_cached(inst.key, clean)
    return clean


GAP_LOOKBACK_DAYS = 180     # jak daleko wstecz szukamy brakujących sesji (Yahoo daje świece 1h do ~730 dni)
GAP_STALE_DAYS = 30         # spółka bez notowań dłużej niż tyle dni (zawieszona/wycofana) – nie próbujemy
HOURLY_MIN_BARS = 5         # dzień ze świec godzinowych musi być pełny (sesja GPW/USA to 7–9 świec)


def fetch_yahoo_hourly(symbol: str, start: pd.Timestamp) -> pd.DataFrame | None:
    """Świece 1h z Yahoo (czas lokalny giełdy, bez strefy). None, gdy brak danych."""
    try:
        import yfinance as yf
    except ImportError:
        return None
    try:
        df = yf.Ticker(symbol).history(start=start.strftime("%Y-%m-%d"), interval="1h", auto_adjust=True)
    except Exception as e:  # noqa: BLE001
        log.warning("Yahoo 1h %s: %s", symbol, e)
        return None
    if df is None or df.empty:
        return None
    if getattr(df.index, "tz", None) is not None:
        df.index = df.index.tz_localize(None)
    return df


def daily_from_hourly(h: pd.DataFrame, min_bars: int = HOURLY_MIN_BARS) -> pd.DataFrame:
    """Skleja świece godzinowe w dzienne (O pierwsza, H max, L min, C ostatnia, V suma); tylko pełne dni z obrotem."""
    h = h.dropna(subset=["Open", "High", "Low", "Close"])
    if h.empty:
        return pd.DataFrame(columns=COLUMNS)
    g = h.groupby(pd.DatetimeIndex(h.index).normalize())
    d = pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(),
                      "Close": g["Close"].last(), "Volume": g["Volume"].sum()})
    d = d[(g.size() >= min_bars) & (d["Volume"] > 0)]
    d.index.name = "Date"
    return d


def fill_gaps_from_hourly(df: pd.DataFrame, symbol: str, market: str,
                          now: pd.Timestamp | None = None) -> tuple[pd.DataFrame, list[pd.Timestamp]]:
    """Uzupełnia brakujące sesje ze świec godzinowych Yahoo.

    19.12.2026: dzienna historia Yahoo dla PZU od 14.10 to sztuczne świece O=H=L=C=73,68 z zerowym obrotem
    (usuwane jako „dni wolne”), więc w pliku brakowało 40 z ~50 sesji, a od 12.12 nie było żadnej – choć
    świece 1h z tego samego źródła są prawdziwe. Wszystkie spółki GPW nie miały też sesji 05–06.10.2026.
    Wypełniane są tylko brakujące dni będące sesjami rynku (wg kalendarza), w pełni zakończone, z obrotem.
    Ceny dzienne Yahoo są korygowane o dywidendy, godzinowe nie – dlatego dzień uzupełniany jest skalowany
    współczynnikiem z najbliższej późniejszej sesji obecnej w obu źródłach, a obrót – medianą proporcji obrotów
    (świece 1h nie obejmują aukcji zamknięcia). Gdy źródła wyraźnie się rozjeżdżają, nic nie jest uzupełniane.
    """
    if df is None or df.empty or market not in ("GPW", "US"):
        return df, []
    now = now or pd.Timestamp.now(tz="UTC")
    today = pd.Timestamp(now.tz_convert("UTC").date())
    if df.index[-1] < today - pd.Timedelta(days=GAP_STALE_DAYS):
        return df, []
    last = last_completed_session(market, now)
    start = max(df.index[0], today - pd.Timedelta(days=GAP_LOOKBACK_DAYS))
    expected = [d for d in pd.bdate_range(start, last) if is_session(d, market)]
    missing = [d for d in expected if d not in df.index]
    if not missing:
        return df, []
    h = fetch_yahoo_hourly(symbol, missing[0] - pd.Timedelta(days=7))
    if h is None:
        return df, []
    hd = daily_from_hourly(h)
    hd = hd[hd.index <= last]
    common = df.index.intersection(hd.index)
    if len(common) == 0:
        return df, []
    ratio = df.loc[common, "Close"] / hd.loc[common, "Close"]
    # Korekta dywidendowa daje współczynnik schodkowy, rosnący do 1 (np. Murapol 0,924 przed dywidendą 7,6%).
    # Spadek współczynnika w czasie, bardzo duża korekta albo rozjazd na ostatniej sesji = inny instrument / błąd.
    if (ratio.diff() < -0.003).any() or ratio.min() < 0.75 or ratio.max() > 1.01 or abs(ratio.iloc[-1] - 1) > 0.01:
        log.warning("%s: świece 1h nie zgadzają się z dziennymi – nie uzupełniam luk", symbol)
        return df, []
    vr = (df.loc[common, "Volume"] / hd.loc[common, "Volume"].where(hd.loc[common, "Volume"] > 0)).median()
    vr = float(vr) if pd.notna(vr) and vr > 0 else 1.0
    rows, filled = [], []
    for d in missing:
        if d not in hd.index:
            continue
        later = ratio[ratio.index > d]
        f = float(later.iloc[0]) if len(later) else float(ratio.iloc[-1])
        r = hd.loc[d].copy()
        r[["Open", "High", "Low", "Close"]] *= f
        r["Volume"] *= vr
        rows.append(r.rename(d))
        filled.append(d)
    if not rows:
        return df, []
    out = pd.concat([df, pd.DataFrame(rows)[COLUMNS]]).sort_index()
    out.index.name = "Date"
    return out, filled


def _repair_gaps(inst: Instrument, df: pd.DataFrame | None, source: str | None) -> pd.DataFrame | None:
    if df is None or inst.kind != "stock" or not source or not source.startswith("yahoo:"):
        return df
    out, filled = fill_gaps_from_hourly(df, source.split(":", 1)[1], inst.market)
    if filled:
        log.info("%s: uzupełnione ze świec 1h: %s", inst.key, ", ".join(str(d.date()) for d in filled))
        save_cached(inst.key, out)
    return out


def _update_instrument(inst: Instrument) -> pd.DataFrame | None:
    df = _update_instrument_raw(inst)
    return _repair_gaps(inst, df, _sources().get(inst.key))


def _update_instrument_raw(inst: Instrument) -> pd.DataFrame | None:
    """Dociąga nowe notowania. Zawsze z TEGO SAMEGO źródła co zapisana historia
    (np. indeks WIG20 i ETF na WIG20 mają zupełnie inne poziomy cen – nie wolno ich mieszać)."""
    cached = read_cached(inst.key)
    source = _sources().get(inst.key)
    if source is not None and not _source_ok(inst, source):
        log.warning("%s: zapisane źródło %s nie pasuje do instrumentu – pobieram całą historię od nowa", inst.key, source)
        source = None
    if cached is not None and (len(cached) < MIN_FULL_ROWS or source is None):
        cached = None  # za krótka historia albo nieznane/błędne źródło – pobierz całość od nowa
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
    segment_of: dict[str, str] = field(default_factory=dict)  # symbol -> "WIG20"/"mWIG40"/"US"
    # Rynki, których najnowsza sesja nie jest jeszcze w danych (np. Yahoo publikuje świece GPW
    # z kilkugodzinnym opóźnieniem): rynek -> ostatnia dostępna sesja.
    lagging: dict[str, pd.Timestamp] = field(default_factory=dict)

    @property
    def last_date(self) -> pd.Timestamp:
        return max(df.index[-1] for df in self.prices.values())

    def market_last(self, market: str) -> pd.Timestamp | None:
        """Najnowsza sesja danego rynku (wg spółek z „rdzenia”, bez poszerzonej bazy)."""
        syms = [k for k, m in self.market_of.items() if m == market]
        core = [k for k in syms if self.segment_of.get(k) not in EXTRA_SEGMENTS] or syms
        return max(self.prices[k].index[-1] for k in core) if core else None

    def paper_end(self, markets) -> pd.Timestamp | None:
        """Do której sesji wolno przesunąć portfel na niby grający na `markets`.

        Jeśli któryś z jego rynków nie ma jeszcze najnowszej sesji, portfel czeka – inaczej
        przetworzyłby dzień tylko z jednym rynkiem, a brakująca sesja drugiego rynku zostałaby
        w zamrożonym dzienniku pominięta na zawsze (tak było 13.11.2026 z GPW).
        """
        lag = [self.lagging[m] for m in markets if m in self.lagging]
        return min(lag) if lag else None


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


def load_market_data(raw: dict[str, pd.DataFrame] | None = None, min_rows: int = 260,
                     now: pd.Timestamp | None = None) -> MarketData:
    """`now` (czas UTC) włącza wykrywanie rynków bez najnowszej sesji (`MarketData.lagging`)."""
    insts = instruments()
    if raw is None:
        raw = {}
        for inst in insts:
            df = read_cached(inst.key)
            if df is not None:
                raw[inst.key] = df
    prices, market_of, index, segment_of = {}, {}, {}, {}
    for inst in insts:
        df = raw.get(inst.key)
        if inst.kind == "stock" and df is not None and len(df) >= min_rows:
            prices[inst.key] = df
            market_of[inst.key] = inst.market
            segment_of[inst.key] = inst.segment or inst.market
    # Yahoo publikuje notowania części spółek z opóźnieniem. Jeśli najnowszy dzień ma mniej
    # niż połowa spółek danego rynku, traktujemy go jako niekompletny i czekamy (inaczej ten dzień
    # zostałby w zamrożonym portfelu pominięty na zawsze).
    for market in {i.market for i in insts if i.kind == "stock"}:
        syms = [k for k in prices if market_of[k] == market]
        core = [k for k in syms if segment_of.get(k) not in EXTRA_SEGMENTS] or syms
        if not syms:
            continue
        newest = max(prices[k].index[-1] for k in core)
        have = sum(1 for k in core if prices[k].index[-1] == newest)
        if have < 0.5 * len(core):
            log.warning("%s: dzień %s niekompletny (%d/%d spółek) – pomijam do następnego uruchomienia",
                        market, newest.date(), have, len(core))
            for k in syms:
                prices[k] = prices[k][prices[k].index < newest]
            if raw.get(f"INDEX_{market}") is not None:
                raw[f"INDEX_{market}"] = raw[f"INDEX_{market}"][raw[f"INDEX_{market}"].index < newest]
    for market in {i.market for i in insts if i.kind == "stock"}:
        idx = raw.get(f"INDEX_{market}")
        if idx is None or len(idx) < min_rows:
            members = {k: v for k, v in prices.items() if market_of[k] == market and segment_of.get(k) not in EXTRA_SEGMENTS}
            if members:
                log.warning("Indeks %s niedostępny – używam indeksu syntetycznego", market)
                idx = synthetic_index(members)
        if idx is not None:
            idx = _splice_index(idx, {k: v for k, v in prices.items()
                                      if market_of[k] == market and segment_of.get(k) not in EXTRA_SEGMENTS})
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
    md = MarketData(prices, market_of, index, usdpln, vix, segment_of)
    if now is not None:
        for market in sorted(set(market_of.values())):
            newest = md.market_last(market)
            expected = last_completed_session(market, now)
            if newest is not None and newest < expected:
                log.warning("%s: brak sesji z %s (ostatnia w danych: %s) – portfele z tym rynkiem poczekają",
                            market, expected.date(), newest.date())
                md.lagging[market] = newest
    return md


def health(md: MarketData, lookback: int = 5, jump: float = 0.25) -> list[str]:
    """Kontrola jakości danych przed wysłaniem sygnałów."""
    issues = []
    names = {"GPW": "GPW", "US": "USA"}
    for market, last in sorted(md.lagging.items()):
        issues.append(f"{names.get(market, market)}: brak notowań z ostatniej sesji (Yahoo się spóźnia) – dane z {last:%d.%m}, "
                      f"portfele z tym rynkiem czekają")
    dups = duplicated_series(md.prices)
    if dups:
        shown = "; ".join(" = ".join(display_name(x) for x in g[:3]) for g in dups[:3])
        issues.append(f"identyczne notowania różnych spółek (błąd pobierania): {sum(len(g) for g in dups)} plików, np. {shown}")
    last_by_market = {}
    for market in sorted(set(md.market_of.values())):
        syms = [s for s, m in md.market_of.items() if m == market]
        last = max(md.prices[s].index[-1] for s in syms)
        last_by_market[market] = last
        stale = sorted(s for s in syms if md.prices[s].index[-1] < last)
        if stale:
            shown = ", ".join(display_name(x) for x in stale[:8]) + (f" i {len(stale) - 8} innych" if len(stale) > 8 else "")
            issues.append(f"{names.get(market, market)}: brak świeżych notowań, pomijane: {shown}")
        for s in syms:
            r = md.prices[s]["Close"].pct_change().iloc[-lookback:]
            big = r[r.abs() > jump]
            for d, x in big.items():
                issues.append(f"{display_name(s)}: ruch {x:+.0%} {d:%d.%m} – możliwy błąd danych")
    from .indicators import pinned
    frozen = sorted(s for s, df in md.prices.items() if len(df) > 60 and bool(pinned(df).iloc[-1]))
    if frozen:
        issues.append("kurs zamrożony (wezwanie/przejęcie/zawieszenie?), pomijane: "
                      + ", ".join(display_name(x) for x in frozen[:8])
                      + (f" i {len(frozen) - 8} innych" if len(frozen) > 8 else ""))
    from .indicators import gappy
    holes = sorted(s for s, df in md.prices.items()
                   if md.market_of[s] in md.index and df.index[-1] >= last_by_market[md.market_of[s]]
                   and bool(gappy(df, md.index[md.market_of[s]].index).iloc[-1]))
    if holes:
        issues.append("niepełne notowania (brak >2 z 20 ostatnich sesji), pomijane: "
                      + ", ".join(display_name(x) for x in holes[:8])
                      + (f" i {len(holes) - 8} innych" if len(holes) > 8 else ""))
    if md.vix is None:
        issues.append("brak VIX – filtr nerwowości nieaktywny")
    return issues


def duplicated_series(prices: dict[str, pd.DataFrame], n: int = 20) -> list[list[str]]:
    """Grupy spółek o identycznych ostatnich `n` zamknięciach – znak, że pobrano dane innej spółki."""
    groups: dict[tuple, list[str]] = {}
    for k, df in prices.items():
        if len(df) < n:
            continue
        tail = df["Close"].iloc[-n:]
        if tail.nunique() <= 1:
            continue  # zamrożony kurs (wezwanie, zawieszenie) wykrywa osobna kontrola
        groups.setdefault((tail.index[-1], tuple(tail.round(4))), []).append(k)
    return sorted(sorted(g) for g in groups.values() if len(g) > 1)


def _easter(year: int) -> pd.Timestamp:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return pd.Timestamp(year, month, day)


def gpw_holidays(year: int) -> set[pd.Timestamp]:
    fixed = [(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 24), (12, 25), (12, 26), (12, 31)]
    e = _easter(year)
    days = {pd.Timestamp(year, m, d) for m, d in fixed}
    days |= {e - pd.Timedelta(days=2), e + pd.Timedelta(days=1), e + pd.Timedelta(days=60)}
    return days


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> pd.Timestamp:
    """n-ty (od 1) dzień tygodnia w miesiącu; n=-1 – ostatni."""
    days = pd.date_range(pd.Timestamp(year, month, 1), pd.Timestamp(year, month, 1) + pd.offsets.MonthEnd(0))
    days = [d for d in days if d.weekday() == weekday]
    return days[n - 1] if n > 0 else days[n]


def _observed(d: pd.Timestamp) -> pd.Timestamp:
    return d - pd.Timedelta(days=1) if d.weekday() == 5 else d + pd.Timedelta(days=1) if d.weekday() == 6 else d


def us_holidays(year: int) -> set[pd.Timestamp]:
    """Dni bez sesji na NYSE (bez skróconych sesji)."""
    days = {
        _observed(pd.Timestamp(year, 1, 1)), _nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3),
        _easter(year) - pd.Timedelta(days=2), _nth_weekday(year, 5, 0, -1), _nth_weekday(year, 9, 0, 1),
        _nth_weekday(year, 11, 3, 4), _observed(pd.Timestamp(year, 7, 4)), _observed(pd.Timestamp(year, 12, 25)),
    }
    if year >= 2022:
        days.add(_observed(pd.Timestamp(year, 6, 19)))
    return days


def is_session(d: pd.Timestamp, market: str) -> bool:
    d = pd.Timestamp(d).normalize()
    if d.weekday() >= 5:
        return False
    if market == "GPW":
        return d not in gpw_holidays(d.year)
    if market == "US":
        return d not in us_holidays(d.year)
    return True


def last_completed_session(market: str, now: pd.Timestamp) -> pd.Timestamp:
    """Ostatnia sesja rynku, która na pewno się zakończyła w chwili `now` (UTC)."""
    tz, hh, mm = CLOSE_TIMES.get(market, CLOSE_TIMES["FX"])
    local = pd.Timestamp(now).tz_convert(tz)
    d = pd.Timestamp(local.date())
    if (local.hour, local.minute) < (hh, mm):
        d -= pd.Timedelta(days=1)
    while not is_session(d, market):
        d -= pd.Timedelta(days=1)
    return d


def next_gpw_session(d: pd.Timestamp) -> pd.Timestamp:
    n = pd.Timestamp(d).normalize() + pd.offsets.BDay(1)
    while n in gpw_holidays(n.year):
        n += pd.offsets.BDay(1)
    return n
