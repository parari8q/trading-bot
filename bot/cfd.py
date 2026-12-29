"""Laboratorium CFD: Nasdaq 100, Dow Jones i S&P 500 (do 24.12.2026 także WIG20) od otwarcia do zamknięcia sesji (zakładka „Na żywo”). Wszystko na niby.

Symulacja pięciu strategii z badań (research: dokument „Strategie CFD na otwarcie rynku”) na świecach
5-minutowych indeksu Nasdaq 100 (CFD US100 w XTB). Każda strategia ma wirtualne 1000 zł, ryzyko 1%
kapitału na zagranie, dźwignię najwyżej 1:20, koszty jak w XTB: spread + poślizg przy wejściu i wyjściu,
podwójne w pierwszych 15 minutach sesji. Bez swapów – wszystko zamykane w trakcie sesji.

Decyzje zapadają wyłącznie na świecach już zamkniętych: wejście najwcześniej na otwarciu następnej
świecy, stop/cel sprawdzane w kolejnych świecach (gdy w jednej świecy padłby i stop, i cel – liczymy stop).
Test: tests/test_cfd.py (m.in. brak zaglądania w przyszłość).

Dane: Yahoo (^NDX, zapas: NQ=F w godzinach sesji), 5-min z ok. 60 dni. Archiwum świec rośnie w
data/intraday/NDX_5m.csv (dopisuje je codzienny workflow), a dziennik wyników na niby –
state/cfd/ledger.csv (dopisywany tylko o nowe, zakończone sesje; nie przepisujemy historii).
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .data import ROOT

log = logging.getLogger(__name__)

TZ = "America/New_York"          # US100/US30 (dla zgodności; rynki opisuje MARKETS)
BAR_MIN = 5
ARCHIVE = ROOT / "data" / "intraday" / "NDX_5m.csv"
LEDGER = ROOT / "state" / "cfd" / "ledger.csv"
CAPITAL = 1000.0
RISK = 0.01
MAX_LEVERAGE = 20.0
OPEN_COST_MULT = 2.0      # pierwsze 15 minut: szerszy spread
OPEN_COST_MIN = 15
NOISE_DAYS = 14
# ORB 15 dynamiczne: (wejście tyle pkt za zakresem, cel w pkt, stop w pkt) – w punktach US100,
# na US30 przeliczone proporcjonalnie do poziomu indeksu (~1,8×). Na US500 nie gramy: po przeliczeniu stop to 3–4 pkt,
# a spread z poślizgiem (×2 w pierwszych 15 min) zjadałby 25–60% ryzyka (uwaga recenzenta Gemini, 24.12.2026).
ORB15D = {"US100": (5.0, 15.0, 15.0), "US30": (9.0, 27.0, 27.0)}
ORB15D2 = {"US100": (5.0, 40.0, 10.0), "US30": (9.0, 72.0, 18.0)}      # wersja po szlifowaniu (stop 10, cel 40)
DYN = {"orb15d": ORB15D, "orb15d2": ORB15D2}
# ORB 5 z modelem: tylko US100 (tam był sprawdzony). Współczynniki zapisuje research/cfd_learn.py --model; gra na niby od „from”
# – wcześniejsze sesje model już widział przy nauce, więc nie pokazujemy z nich wyniku.
ORB5M_FILE = ROOT / "config" / "cfd_orb5m.json"
ORB5M_DAYS = 100
# Pozycje do 5 minut (29.12.2026): tylko US100 (tam sprawdzone), grają na niby od SCALP_FROM – tydzień wcześniej rusza orb5m,
# a zasada to jedna zmiana strategiczna na tydzień. Test: research/scalp5.py – żadna nie ma potwierdzonej przewagi.
SCALP = ("szum5", "last5")
SCALP_FROM = "2027-01-11"
SCALP_BARS = 6            # stop = średnia wysokość tylu ostatnich zamkniętych świec 5-min
ONLY = {**DYN, "orb5m": {"US100": True}, **{k: {"US100": True} for k in SCALP}}


@dataclass
class Market:
    id: str
    name: str
    xtb: str
    tz: str
    open: tuple[int, int]
    close: tuple[int, int]
    spread: float
    slip: float
    symbols: tuple[str, ...]
    volume_from: str | None
    file: str
    decimals: int = 1


# Spready: typowe w XTB w godzinach sesji (tabela warunków CFD), poślizg – założenie ostrożne.
MARKETS = {
    "US100": Market("US100", "Nasdaq 100", "US100", "America/New_York", (9, 30), (16, 0), 1.0, 0.5,
                    ("^NDX", "NQ=F"), "QQQ", "NDX"),
    "US30": Market("US30", "Dow Jones", "US30", "America/New_York", (9, 30), (16, 0), 2.5, 1.0,
                   ("^DJI", "YM=F"), "DIA", "DJI"),
    # US500 w XTB: 50 $ za punkt przy 1 locie, depozyt 5% (xtb.com/en/indices/us500), spread ok. 0,4 pkt
    # w szczycie (BrokerChooser, 11.2025); poślizg – założenie ostrożne. Od 24.12.2026 zamiast WIG20 (decyzja właściciela).
    "US500": Market("US500", "S&P 500", "US500", "America/New_York", (9, 30), (16, 0), 0.4, 0.25,
                    ("^GSPC", "ES=F"), "SPY", "SPX"),
}
# Rynki już nie grane: archiwum i dziennik zostają w data/intraday i state/cfd (można do nich wrócić),
# ale nie są odświeżane ani pokazywane w aplikacji.
OLD_MARKETS = {
    "W20": Market("W20", "WIG20", "W20", "Europe/Warsaw", (9, 0), (16, 50), 1.5, 0.5,
                  ("WIG20.WA",), None, "WIG20"),
}
ALL_MARKETS = {**MARKETS, **OLD_MARKETS}
M = MARKETS["US100"]          # rynek bieżącej symulacji (ustawiany przez use())

# Skrócone sesje (zamknięcie wcześniej niż zwykle), czas lokalny giełdy. NYSE/Nasdaq: dzień po Święcie
# Dziękczynienia, Wigilia (gdy wypada w dzień roboczy), 3 lipca (gdy wypada w dzień roboczy przed świętem).
_US_EARLY = {"2025-07-03": (13, 0), "2025-11-28": (13, 0), "2025-12-24": (13, 0),
             "2026-11-27": (13, 0), "2026-12-24": (13, 0), "2027-11-26": (13, 0),
             "2028-07-03": (13, 0), "2028-11-24": (13, 0)}   # kalendarz NYSE; dopisywać co rok (24.12.2027 i 2028 – giełda zamknięta / niedziela)
EARLY_CLOSE = {"US100": _US_EARLY, "US30": _US_EARLY, "US500": _US_EARLY}


def close_for(date: str) -> tuple[int, int]:
    """Godzina zamknięcia bieżącego rynku danego dnia (RRRR-MM-DD, czas lokalny giełdy)."""
    return EARLY_CLOSE.get(M.id, {}).get(date, M.close)


def _smin(day: pd.DataFrame) -> int:
    """Długość sesji danego dnia w minutach (skrócone sesje mają mniej)."""
    if day is None or not len(day):
        return SESSION_MIN()
    c = close_for(f"{day.index[0].tz_convert(M.tz):%Y-%m-%d}")
    return (c[0] * 60 + c[1]) - (M.open[0] * 60 + M.open[1])


class use:
    """Kontekst: wszystkie funkcje liczą dla wskazanego rynku."""
    def __init__(self, mid: str):
        self.m = ALL_MARKETS[mid]

    def __enter__(self):
        global M
        self.prev, M = M, self.m
        return self.m

    def __exit__(self, *a):
        global M
        M = self.prev


def _archive_path() -> Path:
    return ARCHIVE if M.id == "US100" else ARCHIVE.parent / f"{M.file}_5m.csv"


def _ledger_path() -> Path:
    return LEDGER if M.id == "US100" else LEDGER.parent / f"{M.id}_ledger.csv"


def _mins(ts) -> int:
    """Minuty od otwarcia sesji bieżącego rynku."""
    t = ts.tz_convert(M.tz)
    return t.hour * 60 + t.minute - (M.open[0] * 60 + M.open[1])


SESSION_MIN = lambda: (M.close[0] * 60 + M.close[1]) - (M.open[0] * 60 + M.open[1])  # noqa: E731


def _clock(offset_min: int) -> str:
    """Godzina polska dla danej minuty sesji bieżącego rynku (dziś)."""
    t = pd.Timestamp.now(tz=M.tz).normalize() + pd.Timedelta(minutes=M.open[0] * 60 + M.open[1] + offset_min)
    return f"{t.tz_convert('Europe/Warsaw'):%H:%M}"


def rule_text(key: str) -> str:
    sm = SESSION_MIN()
    return STRATEGIES[key]["rule"].format(o=_clock(0), o5=_clock(5), o15=_clock(15), o30=_clock(30), o60=_clock(60), lim=_clock(150),
                                          m30=_clock(sm - 30), m35=_clock(sm - 35), m5=_clock(sm - 5), c=_clock(sm))

STRATEGIES = {
    "orb5": {
        "name": "Wybicie z 5 minut", "short": "ORB 5",
        "rule": "Kierunek pierwszej świecy 5-min ({o}–{o5}). Wejście o {o5}, stop na drugim końcu tej świecy, "
                "cel 10× ryzyko, zamknięcie najpóźniej na koniec sesji ({c}).",
        "source": "Zarattini i Aziz (2023), „Can Day Trading Really Be Profitable?”",
        "url": "https://papers.ssrn.com/abstract=4416622",
    },
    "orb5m": {
        "name": "Wybicie z 5 minut – z modelem", "short": "ORB 5 + model",
        "rule": "Sygnał, stop i cel jak w „Wybicie z 5 minut” (wejście o {o5}), ale prosty model nauczony na latach 2016–2026 "
                "ocenia sygnał przed wejściem i gra tylko te, po których spodziewa się zysku (w teście ok. 1 na 3). Patrzy m.in. na "
                "szerokość stopu, zmienność, lukę, trend i wyniki 10 ostatnich zagrań ORB 5. Dni bez zagrania są więc normalne.",
        "source": "Test uczenia 28.12.2026 na latach, których model nie widział (2019–2026): +177 → +206 R przy 36% zagrań, ale po "
                  "poprawce na liczbę prób to wciąż może być przypadek (research/cfd_learn.py). Pretendent od 4.01.2027",
        "url": "https://papers.ssrn.com/abstract=4416622",
    },
    "orb15": {
        "name": "Wybicie z 15 minut", "short": "ORB 15",
        "rule": "Zakres pierwszych 15 minut ({o}–{o15}), zaznaczony na wykresie liniami. Zamknięcie świecy nad zakresem "
                "= kupno, pod zakresem = sprzedaż (do {lim}). Stop po drugiej stronie zakresu, cel 2× ryzyko, "
                "najpóźniej koniec sesji ({c}).",
        "source": "Odmiana ORB T. Crabela (1990); 15-min zakres testowali m.in. Zarattini i Aziz (2023)",
        "url": "https://papers.ssrn.com/abstract=4416622",
    },
    "orb15d": {
        "name": "ORB 15 dynamiczne", "short": "ORB 15 dyn.",
        "rule": "Zakres pierwszych 15 minut ({o}–{o15}). Zlecenie oczekujące 5 pkt nad górną granicą (kupno) "
                "i 5 pkt pod dolną (sprzedaż) – wejście od razu, gdy cena tam dotrze, bez czekania na zamknięcie świecy "
                "(do {lim}). Cel 15 pkt, stop 15 pkt, najpóźniej koniec sesji ({c}). Na US30 te same odległości "
                "przeliczone do poziomu indeksu (9 / 27 / 27 pkt); na US500 nie gra (za mały stop wobec kosztów).",
        "source": "Pomysł właściciela (22.12.2026) – szybsza odmiana ORB 15",
        "url": "https://papers.ssrn.com/abstract=4416622",
    },
    "orb15d2": {
        "name": "ORB 15 dynamiczne – ciasny stop", "short": "ORB 15 dyn. 10/40",
        "rule": "Jak ORB 15 dynamiczne (wejście 5 pkt za zakresem pierwszych 15 minut, bez czekania na zamknięcie świecy, "
                "do {lim}), ale stop 10 pkt i cel 40 pkt, najpóźniej koniec sesji ({c}). Na US30 9 / 18 / 72 pkt; na US500 nie gra (za mały stop wobec kosztów).",
        "source": "Szlifowanie 22.12.2026: 1952 sesje 2019–2026 na świecach 1-min, każdy rok na plusie (research/cfd_polish.py). "
                  "Ostrożnie (23.12.2026): stop 10 pkt jest mniejszy niż typowa minuta wybicia (~33 pkt), więc wynik zależy "
                  "od niesprawdzalnej kolejności ruchów w minucie, a przy kosztach 2 pkt na stronę przewaga znika",
        "url": "https://papers.ssrn.com/abstract=4416622",
    },
    "orb30s": {
        "name": "Wybicie z 30 minut – zlecenie na granicy", "short": "ORB 30 zlec.",
        "rule": "Zakres pierwszych 30 minut ({o}–{o30}). Zlecenia oczekujące dokładnie na górnej (kupno) i dolnej (sprzedaż) "
                "granicy – wejście od razu przy dotknięciu, bez czekania na zamknięcie świecy (do {lim}). Stop po drugiej "
                "stronie zakresu, cel 2× ryzyko, najpóźniej koniec sesji ({c}).",
        "source": "Szlifowanie 22.12.2026: 1904 sesje 2019–2026, odporne na 3× wyższe koszty (research/cfd_polish.py)",
        "url": "https://www.quantinsti.com/articles/opening-range-breakout-strategy/",
    },
    "noise1r": {
        "name": "Wyjście z szumu – ze stopem", "short": "Szum + stop",
        "rule": "Jak „Wyjście z szumu”, ale z twardym stopem: gdy cena cofnie się o odległość od wejścia do linii "
                "szumu/VWAP (1 R), pozycja zamyka się od razu, a nie dopiero przy sprawdzeniu co 30 minut.",
        "source": "Szlifowanie 22.12.2026: 1134 zagrania 2019–2026, lepiej niż bez stopu w obu okresach (research/cfd_polish.py)",
        "url": "https://www.sfi.ch/de/publications/n-24-97-beat-the-market-an-effective-intraday-momentum-strategy-for-s-p500-etf-spy",
    },
    "noise1g": {
        "name": "Wyjście z szumu – ochrona zysku", "short": "Szum + ochrona",
        "rule": "Jak „Szum + stop”, ale gdy zysk dojdzie do 2 R, pozycja zamyka się, jeśli cena odda połowę najlepszego "
                "zysku (np. było +3 R → wyjście przy +1,5 R). Reszta zasad bez zmian.",
        "source": "Test 24.12.2026: 1134 zagrania 2019–2026 na świecach 1-min – ten sam średni wynik co „Szum + stop” "
                  "(+0,25 R) przy mniejszych wahaniach (research/cfd_polish.py etap5). Pretendent.",
        "url": "https://www.sfi.ch/de/publications/n-24-97-beat-the-market-an-effective-intraday-momentum-strategy-for-s-p500-etf-spy",
    },
    "szum5": {
        "name": "Wyjście z szumu – tylko 5 minut", "short": "Szum 5 min",
        "rule": "Sygnał jak w „Wyjście z szumu” (sprawdzenie co 30 minut od {o30}), ale tylko gdy cena dopiero wyszła za granicę, "
                "czyli przy poprzednim sprawdzeniu jeszcze za nią nie była. Wejście od razu, wyjście zawsze po 5 minutach. "
                "Stop = średnia wysokość 6 ostatnich świec 5-min, bez celu. Minuta spóźnienia przy wejściu psuje wynik.",
        "source": "Prośba właściciela (29.12.2026, pozycje do 5 minut). Test US100 2019–2026: +0,01 R na zagranie, czyli ok. zera; "
                  "przy 2× kosztach albo wejściu minutę później na minusie (research/scalp5_app.py). Pretendent od 11.01.2027",
        "url": "https://www.sfi.ch/de/publications/n-24-97-beat-the-market-an-effective-intraday-momentum-strategy-for-s-p500-etf-spy",
    },
    "last5": {
        "name": "Ostatnie 5 minut sesji", "short": "Ostatnie 5 min",
        "rule": "Kierunek ruchu od {m35} do {m5} = kierunek zagrania. Wejście o {m5}, wyjście na zamknięciu sesji o {c}. "
                "Stop = średnia wysokość 6 ostatnich świec 5-min, bez celu. Najwyżej jedno zagranie dziennie, zawsze o tej samej porze.",
        "source": "Prośba właściciela (29.12.2026, pozycje do 5 minut); pomysł z badań o ruchu pod koniec sesji (Baltussen i in. 2021, JFE). "
                  "Test US100 2019–2026: −0,01 R na zagranie, w 2023–2026 −0,04 R (research/scalp5_app.py). Pretendent od 11.01.2027",
        "url": "https://www3.nd.edu/~zda/intramom.pdf",
    },
    "emax": {
        "name": "Przecięcie EMA 14/50 z trendem EMA 200", "short": "EMA 14/50",
        "rule": "Średnie EMA 14, 50 i 200 ze świec 5-min (liczone ciągiem przez sesje). Gdy EMA 14 przetnie EMA 50 w górę, "
                "a cena jest nad EMA 200 = kupno; w dół i cena pod EMA 200 = sprzedaż (od {o15}, ostatnie wejście przed {m30}). "
                "Wejście na otwarciu następnej świecy, stop 1,5 × ATR(14), wyjście przy przecięciu w drugą stronę, "
                "najwyżej 3 zagrania na sesję, najpóźniej koniec sesji ({c}).",
        "source": "Prośba właściciela (27.12.2026, „momentum trader”). Test 2019–2026 na US100: najlepszy z 8 sprawdzonych "
                  "wariantów EMA (+0,12 R na sesję, 7 z 8 lat na plusie), ale po poprawce na liczbę wariantów to może być "
                  "przypadek (research/ema_momentum.py). Pretendent.",
        "url": "https://www.investopedia.com/terms/e/ema.asp",
    },
    "orb30": {
        "name": "Wybicie z 30 minut", "short": "ORB 30",
        "rule": "Zakres pierwszych 30 minut ({o}–{o30}). Zamknięcie świecy nad zakresem = kupno, pod zakresem = "
                "sprzedaż (do {lim}). Stop po drugiej stronie zakresu, cel 2× ryzyko, najpóźniej koniec sesji ({c}).",
        "source": "Klasyczna reguła T. Crabela (1990)",
        "url": "https://www.quantinsti.com/articles/opening-range-breakout-strategy/",
    },
    "gap": {
        "name": "Zamknięcie luki", "short": "Luka",
        "rule": "Gdy otwarcie jest co najmniej 0,3% od wczorajszego zamknięcia: gra w stronę wczorajszego "
                "zamknięcia od {o5}, cel = wczorajsze zamknięcie, stop = tyle samo w drugą stronę, "
                "zamknięcie najpóźniej po pierwszej godzinie ({o60}).",
        "source": "Poradniki; Plastun i in. (2020) – w USA luki częściej idą dalej, niż się zamykają",
        "url": "https://repository.up.ac.za/handle/2263/78336",
    },
    "noise": {
        "name": "Wyjście z szumu", "short": "Szum",
        "rule": "Granice „normalnego” ruchu od otwarcia o danej godzinie (średnia z 14 sesji). Co 30 minut od {o30}: "
                "zamknięcie nad górną granicą = long, pod dolną = short; wyjście, gdy cena wróci za VWAP albo "
                "granicę. Koniec najpóźniej na zamknięciu sesji.",
        "source": "Zarattini, Aziz i Barbon (2024), „Beat the Market”",
        "url": "https://www.sfi.ch/de/publications/n-24-97-beat-the-market-an-effective-intraday-momentum-strategy-for-s-p500-etf-spy",
    },
    "mom": {
        "name": "Momentum dnia (ostatnie 30 min)", "short": "Momentum",
        "rule": "Zmiana od wczorajszego zamknięcia do {o30} wyznacza kierunek. Wejście o {m30}, "
                "wyjście na zamknięciu sesji o {c}. Stop awaryjny 0,4%.",
        "source": "Gao, Han, Li i Zhou (2018), JFE; Baltussen i in. (2021), JFE",
        "url": "https://alphaarchitect.com/2014/08/attention-prop-traders-the-first-half-hour-of-trading-predicts-the-last-half-hour/",
    },
}


# --- dane -----------------------------------------------------------------------------------

def _clean(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=["Open", "High", "Low", "Close"])
    if isinstance(df.columns, pd.MultiIndex):
        df = df.droplevel(1, axis=1) if df.columns.nlevels > 1 else df
    cols = ["Open", "High", "Low", "Close"] + (["Volume"] if "Volume" in df.columns else [])
    df = df[cols].astype(float).dropna(subset=["Open", "High", "Low", "Close"])
    df = df[df["Close"] > 0]
    idx = pd.to_datetime(df.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    df.index = idx
    return df[~df.index.duplicated(keep="last")].sort_index()


def session_only(df: pd.DataFrame) -> pd.DataFrame:
    """Tylko świece z sesji regularnej 9:30–16:00 czasu Nowego Jorku."""
    if df.empty:
        return df
    t = df.index.tz_convert(M.tz)
    hm = t.hour * 60 + t.minute
    m = (hm >= M.open[0] * 60 + M.open[1]) & (hm < M.close[0] * 60 + M.close[1]) & (t.weekday < 5)
    return df[m]


def fetch(period: str = "60d") -> pd.DataFrame:
    """Świece 5-min indeksu bieżącego rynku z Yahoo. Pusty wynik przy braku sieci."""
    try:
        import yfinance as yf
    except ImportError:
        return _clean(None)
    for sym in M.symbols:
        try:
            raw = yf.download(sym, period=period, interval="5m", auto_adjust=False, progress=False, prepost=False)
        except Exception as e:  # noqa: BLE001
            log.warning("Yahoo %s: %s", sym, e)
            continue
        df = session_only(_clean(raw))
        if len(df) > 50:
            # indeks nie ma wolumenu – do VWAP bierzemy obrót ETF-u (QQQ, DIA) z tych samych 5 minut
            if M.volume_from:
                try:
                    q = _clean(yf.download(M.volume_from, period=period, interval="5m", auto_adjust=False, progress=False, prepost=False))
                    df["Volume"] = q["Volume"].reindex(df.index) if "Volume" in q else np.nan
                    df.attrs["scale"] = etf_scale(df["Close"], q["Close"])
                except Exception as e:  # noqa: BLE001
                    log.warning("Yahoo %s: %s", M.volume_from, e)
            return df
    return _clean(None)


MINUTE_DAYS = 5          # tyle ostatnich sesji ma w aplikacji świece 1-min (Yahoo daje je tylko za ok. tydzień)


def _near(price: pd.Series, tol: float = 0.003) -> pd.Series:
    """Mediana z sąsiednich 5 minut – punkt odniesienia dla pojedynczej błędnej ceny."""
    med = price.rolling(5, center=True, min_periods=1).median()
    return (price / med - 1).abs() <= tol


def clean_minutes(df: pd.DataFrame) -> pd.DataFrame:
    """Świece 1-min bez błędnych cen: zamknięcie daleko od sąsiednich minut wyrzuca świecę, a knot daleko od
    własnego otwarcia i zamknięcia jest przycinany (prawdziwy ruch o ponad 0,3% zostawia ślad także w sąsiednich minutach)."""
    if df.empty:
        return df
    day = pd.Series(df.index.date, index=df.index)
    df = df[df.groupby(day)["Close"].transform(_near)].copy()
    body_hi, body_lo = df[["Open", "Close"]].max(axis=1), df[["Open", "Close"]].min(axis=1)
    hi_ref = pd.concat([body_hi, body_hi.shift(1), body_hi.shift(-1)], axis=1).max(axis=1)
    lo_ref = pd.concat([body_lo, body_lo.shift(1), body_lo.shift(-1)], axis=1).min(axis=1)
    bad_hi, bad_lo = df["High"] > hi_ref * 1.003, df["Low"] < lo_ref * 0.997
    df.loc[bad_hi, "High"], df.loc[bad_lo, "Low"] = body_hi[bad_hi], body_lo[bad_lo]
    return df


def minute_gap(index: pd.DataFrame, other: pd.DataFrame) -> dict | None:
    """O ile punktów świece 1-min indeksu różnią się od innego źródła (ETF-u przeliczonego na indeks albo kontraktu,
    za którym idzie CFD w XTB), po odjęciu stałej różnicy poziomu w danym dniu."""
    both = pd.concat([index["Close"], other["Close"]], axis=1, keys=["i", "o"]).dropna()
    both = both[both["o"] > 0]
    if len(both) < 100:
        return None
    k = (both["i"] / both["o"]).groupby(both.index.date).transform("median")
    d = (both["i"] - both["o"] * k).abs()
    return {"typ": round(float(d.median()), 1), "p95": round(float(d.quantile(0.95)), 1), "n": int(len(d))}


def fetch_minutes(get=None) -> dict | None:
    """Prawdziwe świece 1-min indeksu z ostatnich sesji, tylko do pokazania na wykresie Na żywo (prośba właściciela
    29.12.2026). Strategie i dziennik na niby dalej liczą na świecach 5-min."""
    if get is None:
        try:
            import yfinance as yf
        except ImportError:
            return None

        def get(sym):
            return yf.download(sym, period=f"{MINUTE_DAYS}d", interval="1m", auto_adjust=False, progress=False, prepost=False)

    def one(sym):
        try:
            return clean_minutes(session_only(_clean(get(sym))))
        except Exception as e:  # noqa: BLE001
            log.warning("Yahoo 1 min %s: %s", sym, e)
            return _clean(None)

    df = one(M.symbols[0])
    if df.empty:
        return None
    etf = one(M.volume_from) if M.volume_from else _clean(None)
    fut = one(FUTURES[M.id]) if M.id in FUTURES else _clean(None)
    vol = etf["Volume"].reindex(df.index).fillna(0) if "Volume" in etf else pd.Series(0.0, index=df.index)
    # Yahoo wstawia czasem w jedną minutę obrót z wielu minut; bez ograniczenia VWAP robi wtedy skok
    # (pierwsza minuta sesji zostaje: duży obrót na otwarciu jest prawdziwy)
    first = pd.Series(df.index.date, index=df.index).duplicated().eq(False)
    vol = vol.where(first, vol.clip(upper=8 * vol.rolling(11, center=True, min_periods=1).median().clip(lower=1)))
    days: dict[str, list] = {}
    for ts, r, v in zip(df.index, df.itertuples(), vol):
        days.setdefault(ts.tz_convert(M.tz).strftime("%Y-%m-%d"), []).append(
            [int(ts.timestamp() * 1000), round(r.Open, 2), round(r.High, 2), round(r.Low, 2), round(r.Close, 2), int(v)])
    return {"days": days, "gap_etf": minute_gap(df, etf), "gap_fut": minute_gap(df, fut)}


def etf_scale(index: pd.Series, etf: pd.Series) -> dict | None:
    """Przelicznik ETF → indeks (np. QQQ → Nasdaq 100) z ostatnich wspólnych świec 5-min. Przeglądarka skleja
    świece indeksu z transakcji ETF-u; liczenie z zamknięcia podanego przez Finnhub przesuwa wszystko, gdy jest ono nieaktualne."""
    both = pd.concat([index, etf], axis=1, keys=["i", "e"]).dropna()
    both = both[both["e"] > 0].tail(12)
    if len(both) < 3:
        return None
    r = both["i"] / both["e"]
    v = float(r.median())
    if not np.isfinite(v) or v <= 0 or (r / v - 1).abs().median() > 0.001:     # rozjazd = coś nie tak z danymi
        return None
    return {"value": round(v, 6), "at": both.index[-1].strftime("%Y-%m-%dT%H:%M:%SZ"), "from": M.volume_from}


FUTURES = {"US100": "NQ=F", "US30": "YM=F", "US500": "ES=F"}     # XTB wycenia CFD na indeksy USA według kontraktów terminowych


def futures_basis(fut: pd.DataFrame | None = None, idx: pd.DataFrame | None = None) -> dict | None:
    """Różnica „kontrakt terminowy − indeks” (punkty) z ostatnich wspólnych świec 5-min.
    CFD w XTB chodzi jak kontrakt terminowy, a apka liczy na indeksie – tę różnicę apka dodaje do cen,
    żeby wyglądały jak w XTB. Zmienia się powoli (odsetki, dywidendy) i skacze przy zmianie kontraktu."""
    sym = FUTURES.get(M.id)
    if not sym:
        return None
    try:
        if fut is None or idx is None:
            import yfinance as yf
            fut = _clean(yf.download(sym, period="5d", interval="5m", auto_adjust=False, progress=False, prepost=False))
            idx = _clean(yf.download(M.symbols[0], period="5d", interval="5m", auto_adjust=False, progress=False, prepost=False))
        a, b = session_only(fut)["Close"], session_only(idx)["Close"]
        both = pd.concat([a, b], axis=1, keys=["f", "i"]).dropna().tail(12)
        if len(both) < 3:
            return None
        diff = (both["f"] - both["i"]).median()
        if not np.isfinite(diff) or abs(diff) > 0.03 * both["i"].iloc[-1]:     # coś nie tak z danymi
            return None
        return {"value": round(float(diff), 1), "at": both.index[-1].strftime("%Y-%m-%dT%H:%M:%SZ"), "from": sym}
    except Exception as e:  # noqa: BLE001
        log.warning("Różnica kontraktu %s: %s", sym, e)
        return None


def load_archive() -> pd.DataFrame:
    if not _archive_path().exists():
        return _clean(None)
    df = pd.read_csv(_archive_path(), index_col=0)
    return _clean(df)


def merge(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    if a.empty:
        return b
    if b.empty:
        return a
    df = pd.concat([a, b])
    return df[~df.index.duplicated(keep="last")].sort_index()


def split_days(df: pd.DataFrame) -> list[tuple[pd.Timestamp, pd.DataFrame]]:
    if df.empty:
        return []
    local = df.index.tz_convert(M.tz)
    days = local.normalize().tz_localize(None)
    return [(d, df[days == d]) for d in sorted(set(days))]


def _full_session(day: pd.DataFrame) -> bool:
    sm = _smin(day)
    return _mins(day.index[-1]) >= sm - BAR_MIN and len(day) >= 0.9 * sm / BAR_MIN


# --- symulacja ------------------------------------------------------------------------------

@dataclass
class Trade:
    strategy: str
    dir: int
    entry_i: int
    entry: float
    stop: float
    target: float | None
    exit_i: int | None = None
    exit: float | None = None
    reason: str = ""
    r: float | None = None
    pnl: float | None = None
    open: bool = False
    notes: dict = field(default_factory=dict)


def _cost(day: pd.DataFrame, i: int) -> float:
    mins = _mins(day.index[i])
    c = M.spread / 2 + M.slip
    return c * OPEN_COST_MULT if mins < OPEN_COST_MIN else c


def _bar_at(day: pd.DataFrame, off: int) -> int | None:
    """Świeca zaczynająca się `off` minut po otwarciu (ujemne: liczone od zamknięcia)."""
    if off < 0:
        off += _smin(day)
    mins = np.array([_mins(t) for t in day.index])
    hit = np.flatnonzero(mins == off)
    return int(hit[0]) if len(hit) else None


def _run(day: pd.DataFrame, d: int, i: int, stop_dist: float, target_r: float | None, last_i: int,
         complete: bool, entry_px: float | None = None) -> tuple[int | None, float | None, str]:
    """Pozycja od otwarcia świecy i (kierunek d) albo – przy `entry_px` – od tej ceny w trakcie świecy i
    (zlecenie oczekujące; w świecy wejścia stop liczy się przed celem). Zwraca (świeca wyjścia, cena, powód)."""
    o = day["Open"].to_numpy(); h = day["High"].to_numpy(); lo = day["Low"].to_numpy(); c = day["Close"].to_numpy()
    entry = o[i] if entry_px is None else entry_px
    stop = entry - d * stop_dist
    target = entry + d * stop_dist * target_r if target_r else None
    end = min(last_i, len(day) - 1)
    for j in range(i, end + 1):
        if j == i and entry_px is not None:
            # świeca wejścia zlecenia oczekującego: kolejność ruchów w świecy przyjmujemy jak zwykle w testach –
            # świeca rosnąca O→L→H→C, spadająca O→H→L→C. Dla kupna w świecy spadającej dołek był już PO wejściu,
            # więc jeśli sięgnął stopu, to stop (wcześniej liczyło się tylko zamknięcie – zbyt optymistycznie, 23.12.2026).
            against = (d > 0 and c[j] < o[j]) or (d < 0 and c[j] > o[j])
            adverse = (d > 0 and lo[j] <= stop) or (d < 0 and h[j] >= stop)
            if d * (c[j] - stop) <= 0 or (adverse and against):
                return j, stop, "stop"
            if target is not None and d * (c[j] - target) >= 0:     # cel w świecy wejścia tylko po zamknięciu (ostrożnie)
                return j, target, "cel"
            continue
        if (d > 0 and lo[j] <= stop) or (d < 0 and h[j] >= stop):
            px = stop if (d > 0 and o[j] >= stop) or (d < 0 and o[j] <= stop) else o[j]  # luka przez stop
            return j, px, "stop"
        if target is not None and ((d > 0 and h[j] >= target) or (d < 0 and lo[j] <= target)):
            return j, target, "cel"
    if end == last_i and (complete or last_i < len(day) - 1):
        return end, c[end], "czas"
    return None, None, ""


def _excursion(tr: Trade, day: pd.DataFrame) -> dict:
    """Do dziennika zagrań: jak daleko cena poszła na plus (mfe) i na minus (mae) w R między wejściem a wyjściem
    oraz czas trwania w minutach. Na świecach 5-min – szacunkowo (świeca wejścia liczona w całości)."""
    sd = tr.notes.get("stop_dist") or abs(tr.entry - tr.stop) or None
    if not sd or tr.exit_i is None:
        return {"mfe": None, "mae": None, "dur": None}
    hh = day["High"].to_numpy()[tr.entry_i:tr.exit_i + 1]
    ll = day["Low"].to_numpy()[tr.entry_i:tr.exit_i + 1]
    up, dn = float(hh.max() - tr.entry), float(tr.entry - ll.min())
    mfe, mae = (up, dn) if tr.dir > 0 else (dn, up)
    dur = int((day.index[tr.exit_i] - day.index[tr.entry_i]).total_seconds() // 60) + BAR_MIN
    return {"mfe": round(max(mfe, 0) / sd, 2), "mae": round(max(mae, 0) / sd, 2), "dur": dur}


def _finish(tr: Trade, day: pd.DataFrame, equity: float, stop_dist: float) -> Trade:
    price = tr.entry
    per_pt = equity * RISK / stop_dist
    per_pt = min(per_pt, MAX_LEVERAGE * equity / price)          # dźwignia XTB 1:20
    tr.notes["pln_per_pt"] = round(per_pt, 4)
    tr.notes["stop_dist"] = round(stop_dist, 2)
    cost_in = _cost(day, tr.entry_i)
    if tr.exit_i is None:
        cur = float(day["Close"].iloc[-1])
        move = tr.dir * (cur - price) - cost_in - _cost(day, len(day) - 1)
        tr.open = True
        tr.notes["now"] = round(cur, 2)
        tr.notes["unreal_r"] = round(move / stop_dist, 3)
        tr.notes["unreal_pnl"] = round(move * per_pt, 2)
        return tr
    move = tr.dir * (tr.exit - price) - cost_in - _cost(day, tr.exit_i)
    tr.r = round(move / stop_dist, 3)
    tr.pnl = round(move * per_pt, 2)
    return tr


def _sigma(prev_days: list[pd.DataFrame]) -> dict[int, float]:
    """Średni |ruch od otwarcia| o danej godzinie z poprzednich sesji (szerokość „szumu”)."""
    acc: dict[int, list[float]] = {}
    for d in prev_days[-NOISE_DAYS:]:
        o = d["Open"].iloc[0]
        for k, cl in zip([_mins(t) for t in d.index], d["Close"].to_numpy()):
            acc.setdefault(k, []).append(abs(cl / o - 1))
    return {k: float(np.mean(v)) for k, v in acc.items() if len(v) >= max(5, NOISE_DAYS // 2)}


EMA_N = (14, 50, 200)
EMAX_ATR, EMAX_MAX, EMAX_WARM = 1.5, 3, 3     # stop 1,5 × ATR(14), najwyżej 3 zagrania na sesję, 3 sesje rozgrzewki


def _ema_roll(st: dict | None, day: pd.DataFrame) -> dict:
    """Stan EMA 14/50/200 i ATR(14) po świecach dnia (ciągiem przez pełne sesje; jak research/ema_momentum.py)."""
    st = dict(st) if st else None
    for h, lo, c in zip(day["High"].to_numpy(float), day["Low"].to_numpy(float), day["Close"].to_numpy(float)):
        if st is None:
            st = {"e14": c, "e50": c, "e200": c, "atr": h - lo, "pc": c, "nd": 0}
            continue
        tr = max(h - lo, abs(h - st["pc"]), abs(lo - st["pc"]))
        for n in EMA_N:
            st[f"e{n}"] += 2 / (n + 1) * (c - st[f"e{n}"])
        st["atr"] += 2 / 15 * (tr - st["atr"])
        st["pc"] = c
    st["nd"] = st.get("nd", 0) + 1
    return st


def _emax(day: pd.DataFrame, st0: dict, eq: float, complete: bool, eod: int) -> list[Trade]:
    o = day["Open"].to_numpy(float); h = day["High"].to_numpy(float); lo = day["Low"].to_numpy(float); c = day["Close"].to_numpy(float)
    st = dict(st0)
    E = {n: [] for n in EMA_N}; atr = []
    for j in range(len(day)):
        tr = max(h[j] - lo[j], abs(h[j] - st["pc"]), abs(lo[j] - st["pc"]))
        for n in EMA_N:
            st[f"e{n}"] += 2 / (n + 1) * (c[j] - st[f"e{n}"]); E[n].append(st[f"e{n}"])
        st["atr"] += 2 / 15 * (tr - st["atr"]); atr.append(st["atr"]); st["pc"] = c[j]
    offs = [_mins(x) for x in day.index]
    sm, last = _smin(day), len(day) - 1
    out, j = [], 2
    while j < last and len(out) < EMAX_MAX:
        if offs[j] < 10:
            j += 1; continue
        if offs[j] >= sm - 30:
            break
        d = 0
        if E[14][j] > E[50][j] and E[14][j - 1] <= E[50][j - 1] and c[j] > E[200][j]:
            d = 1
        elif E[14][j] < E[50][j] and E[14][j - 1] >= E[50][j - 1] and c[j] < E[200][j]:
            d = -1
        if not d:
            j += 1; continue
        i, sd = j + 1, EMAX_ATR * atr[j]
        q = next((k for k in range(j + 1, last + 1) if d * (E[14][k] - E[50][k]) < 0), None)
        if q is not None and q + 1 <= min(eod, last):
            x = _run(day, d, i, sd, None, q, complete)
            if x[2] == "czas":
                x = (q + 1, float(o[q + 1]), "przecięcie EMA")
        else:
            x = _run(day, d, i, sd, None, eod, complete)
        tr_ = Trade("emax", d, i, float(o[i]), float(o[i] - d * sd), None, *x)
        out.append(_finish(tr_, day, eq, sd))
        if q is None:
            break
        j = q + 1
    return out


def orb5m_model() -> dict | None:
    return json.loads(ORB5M_FILE.read_text(encoding="utf-8")) if M.id in ONLY["orb5m"] and ORB5M_FILE.exists() else None


def _orb5m_hist(days: list[tuple[pd.Timestamp, pd.DataFrame]]) -> list[tuple[str, float, float]]:
    """(data, rozpiętość dnia / otwarcie, zamknięcie): pełne sesje z archiwum, a sprzed archiwum – świece dzienne indeksu."""
    arch = [(f"{d:%Y-%m-%d}", float((x["High"].max() - x["Low"].min()) / x["Open"].iloc[0]), float(x["Close"].iloc[-1]))
            for d, x in days if _full_session(x)]
    p = ROOT / "data" / "indices" / f"{M.file}.csv"
    if not arch or not p.exists():
        return arch
    q = pd.read_csv(p).dropna(subset=["Open", "High", "Low", "Close"])
    q = q[q["Date"] < arch[0][0]].tail(ORB5M_DAYS)
    return [(r.Date, (r.High - r.Low) / r.Open, float(r.Close)) for r in q.itertuples()] + arch


def orb5m_ctx(hist: list[tuple[str, float, float]], r5: list[tuple[str, float]], date: str) -> dict | None:
    """Co model wie przed otwarciem sesji `date`: tylko wcześniejsze sesje i wcześniejsze zagrania ORB 5."""
    past = [x for x in hist if x[0] < date][-ORB5M_DAYS:]
    if len(past) < ORB5M_DAYS:
        return None
    rg, cl = np.array([x[1] for x in past]), np.array([x[2] for x in past])
    form = [r for d, r in r5 if d < date][-10:]
    return {"close": float(cl[-1]), "vol": float(rg[-14:].mean()), "dvol": float(rg[-5:].mean() / rg[-60:].mean()),
            "ret1": float(cl[-1] / cl[-2] - 1), "t20": float(cl[-1] / cl[-20:].mean() - 1),
            "t100": float(cl[-1] / cl.mean() - 1), "form": float(np.mean(form)) if form else 0.0}


def orb5m_score(ctx: dict, d: int, dow: int, op: float, hi: float, lo: float, e: float, sd: float) -> float:
    """Przewidywany wynik zagrania w R (jak `ridge` w research/cfd_learn.py; ten sam wzór jest w app/assist.js)."""
    v, g, m = ctx["vol"], op / ctx["close"] - 1, ctx["model"]
    x = {"kierunek": d, "zmiennosc": v, "zmiana_zm": ctx["dvol"], "zakres": (hi - lo) / op / v, "ruch": d * (e / op - 1) / v,
         "luka": d * g / v, "luka_abs": abs(g) / v, "wczoraj": d * ctx["ret1"] / v, "trend20": d * ctx["t20"] / v,
         "trend100": d * ctx["t100"] / v, "ryzyko": sd / e / v, "forma": ctx["form"], **{f"d{q}": float(dow == q) for q in range(4)}}
    return float(m["b"] + sum(w * (x[k] - mu) / s for k, (w, mu, s) in m["w"].items()))


def _orb5m_for(model: dict | None, hist, r5, date: str) -> dict | None:
    if not model or date < model["from"]:
        return None
    ctx = orb5m_ctx(hist, r5, date)
    if not ctx:
        log.warning("ORB 5 z modelem nie gra %s: %d z %d potrzebnych sesji historii (data/indices/%s.csv)",
                    date, sum(x[0] < date for x in hist), ORB5M_DAYS, M.file)
        return None
    return {**ctx, "model": model}


def simulate_day(day: pd.DataFrame, prev_close: float | None, prev_days: list[pd.DataFrame],
                 equity: dict[str, float], complete: bool, force_dir: int | None = None, ema: dict | None = None,
                 orb5m: dict | None = None) -> list[Trade]:
    """Zagrania jednego dnia. `force_dir` (+1/−1) – ten sam stop i cel, ale z narzuconym kierunkiem
    (do porównania z losowym kierunkiem). Wynik `noise` nie ma wersji z narzuconym kierunkiem."""
    out: list[Trade] = []
    if len(day) < 2:
        return out
    o = day["Open"].to_numpy(); h = day["High"].to_numpy(); lo = day["Low"].to_numpy(); c = day["Close"].to_numpy()
    last = len(day) - 1
    eod = _bar_at(day, -BAR_MIN)
    eod = eod if eod is not None else (last if complete else len(day) + 99)

    def add(key, d, i, stop_dist, target_r, last_i, entry_px=None):
        if i is None or i > last or stop_dist <= 0:
            return
        d = force_dir or d
        e = float(o[i]) if entry_px is None else float(entry_px)
        j, px, why = _run(day, d, i, stop_dist, target_r, last_i, complete, entry_px)
        tr = Trade(key, d, i, e, float(e - d * stop_dist),
                   float(e + d * stop_dist * target_r) if target_r else None, j, px, why)
        out.append(_finish(tr, day, equity.get(key, CAPITAL), stop_dist))

    # 1) ORB 5: kierunek pierwszej świecy
    if c[0] != o[0] and len(day) > 1:
        d = 1 if c[0] > o[0] else -1
        stop_dist = abs(o[1] - (lo[0] if d > 0 else h[0]))
        stop_dist = max(stop_dist, 0.0005 * o[1])
        add("orb5", d, 1, stop_dist, 10, eod)
        # 1b) ten sam sygnał, ale tylko gdy model spodziewa się zysku
        if orb5m and orb5m_score(orb5m, d, day.index[0].tz_convert(M.tz).weekday(), o[0], h[0], lo[0], o[1], stop_dist) > 0:
            add("orb5m", d, 1, stop_dist, 10, eod)
    # 2) ORB 15 i ORB 30: zakres 3 / 6 świec, wybicie zamknięciem do 12:00 NY
    for key, nb in (("orb15", 3), ("orb30", 6)):
        if len(day) <= nb:
            continue
        hi, low = h[:nb].max(), lo[:nb].min()
        lim = _bar_at(day, 150) or last
        for j in range(nb, min(lim, last) + 1):
            if c[j] > hi or c[j] < low:
                d = 1 if c[j] > hi else -1
                if j + 1 <= last:
                    stop_dist = abs(o[j + 1] - (low if d > 0 else hi))
                    add(key, d, j + 1, max(stop_dist, 0.0005 * o[j + 1]), 2, eod)
                break
    # 2b) zlecenia oczekujące za zakresem: ORB 15 dynamiczne (stały stop/cel w pkt) i ORB 30 na granicy
    def pending(key, nb, off, sl, tgt_r):
        if len(day) <= nb:
            return
        hi, low = h[:nb].max(), lo[:nb].min()
        lim = _bar_at(day, 150) or last
        for j in range(nb, min(lim, last) + 1):
            up, dn = h[j] >= hi + off, lo[j] <= low - off
            if up and dn:                                   # oba poziomy w jednej świecy – nie wiadomo, który pierwszy
                return
            if up or dn:
                d = 1 if up else -1
                trig = hi + off if up else low - off
                e = max(o[j], trig) if up else min(o[j], trig)   # luka przez poziom = gorsza cena
                sd = sl if sl is not None else max(abs(e - (low if d > 0 else hi)), 0.0005 * e)
                add(key, d, j, sd, tgt_r, eod, e)
                return
    for key, tab in DYN.items():
        if M.id in tab:
            off, tgt, sl = tab[M.id]
            pending(key, 3, off, sl, tgt / sl)
    pending("orb30s", 6, 0.0, None, 2)
    # 3) luka: od 9:35 NY w stronę wczorajszego zamknięcia, do 10:30 NY
    if prev_close:
        gap = o[0] / prev_close - 1
        if abs(gap) >= 0.003 and len(day) > 1:
            d = -1 if gap > 0 else 1
            dist = abs(o[1] - prev_close)
            t_end = _bar_at(day, 55)
            if dist > 0 and (o[1] - prev_close) * gap > 0:      # luka jeszcze otwarta o 9:35
                add("gap", d, 1, dist, 1.0, t_end if t_end is not None else (last if complete else len(day) + 99))
    # 4) momentum dnia: kierunek od wczorajszego zamknięcia do 10:00 NY, gra 15:30–16:00 NY
    if prev_close:
        i10 = _bar_at(day, 25)
        i1530 = _bar_at(day, -30)
        if i10 is not None and i1530 is not None:
            r1 = c[i10] / prev_close - 1
            if r1 != 0:
                add("mom", 1 if r1 > 0 else -1, i1530, 0.004 * o[i1530], None, eod)
    # 4b) pozycje do 5 minut: wejście na otwarciu świecy i, wyjście na jej zamknięciu
    if M.id in ONLY["szum5"] and f"{day.index[0].tz_convert(M.tz):%Y-%m-%d}" >= SCALP_FROM:
        for key, d, i in _scalp(day, prev_close, prev_days, eod):
            add(key, d, i, float(np.mean(h[i - SCALP_BARS:i] - lo[i - SCALP_BARS:i])), None, i)
    # 5) wyjście z szumu (bez wersji z narzuconym kierunkiem)
    if force_dir is None and prev_close and len(prev_days) >= NOISE_DAYS // 2:
        out.extend(_noise(day, prev_close, prev_days, equity.get("noise", CAPITAL), complete, eod))
        out.extend(_noise(day, prev_close, prev_days, equity.get("noise1r", CAPITAL), complete, eod, key="noise1r", hard=True))
        out.extend(_noise(day, prev_close, prev_days, equity.get("noise1g", CAPITAL), complete, eod, key="noise1g", hard=True,
                          give=True))
    # 6) przecięcie EMA 14/50 z trendem EMA 200 (bez wersji z narzuconym kierunkiem)
    if force_dir is None and ema and ema.get("nd", 0) >= EMAX_WARM:
        out.extend(_emax(day, ema, equity.get("emax", CAPITAL), complete, eod))
    return out


def _scalp(day, prev_close, prev_days, eod) -> list[tuple[str, int, int]]:
    """Sygnały (strategia, kierunek, świeca wejścia) z zamkniętych świec, jak w research/scalp5_app.py."""
    o = day["Open"].to_numpy(); c = day["Close"].to_numpy()
    last, out = len(day) - 1, []
    sig = _sigma(prev_days) if prev_close and len(prev_days) >= NOISE_DAYS // 2 else {}
    if sig:
        up, dn, was = max(o[0], prev_close), min(o[0], prev_close), 0
        for j, k in enumerate(_mins(x) for x in day.index):
            if k < 25 or (k + BAR_MIN) % 30 or k not in sig or j + 1 > last or j >= eod or j + 1 < SCALP_BARS:
                continue
            z = 1 if c[j] > up * (1 + sig[k]) else -1 if c[j] < dn * (1 - sig[k]) else 0
            if z and z != was:
                out.append(("szum5", z, j + 1))
            was = z
    if SCALP_BARS <= eod <= last and c[eod - 1] != o[eod - SCALP_BARS]:
        out.append(("last5", 1 if c[eod - 1] > o[eod - SCALP_BARS] else -1, eod))
    return out


GIVE_AFTER_R, GIVE_FRAC = 2.0, 0.5     # Szum z ochroną zysku: po dojściu do +2R wyjście, gdy oddamy połowę zysku


def _noise(day, prev_close, prev_days, eq, complete, eod, key="noise", hard=False, give=False) -> list[Trade]:
    sig = _sigma(prev_days)
    o = day["Open"].to_numpy(); c = day["Close"].to_numpy(); hh = day["High"].to_numpy(); ll = day["Low"].to_numpy()
    op = o[0]
    up_base, lo_base = max(op, prev_close), min(op, prev_close)
    offs = [_mins(x) for x in day.index]
    tp = (day["High"] + day["Low"] + day["Close"]) / 3
    vwap = tp.expanding().mean().to_numpy()          # brak wolumenu indeksu: VWAP ≈ średnia cena typowa
    trades: list[Trade] = []
    pos: Trade | None = None
    best = None
    for j in range(len(day)):
        if give and pos is not None and j >= pos.entry_i and j <= eod:
            sd0 = pos.notes["_sd"]
            g0 = pos.dir * (best - pos.entry) / sd0
            if g0 >= GIVE_AFTER_R:
                floor = pos.entry + pos.dir * (1 - GIVE_FRAC) * g0 * sd0
                if (pos.dir > 0 and ll[j] <= floor) or (pos.dir < 0 and hh[j] >= floor):
                    gap = (pos.dir > 0 and o[j] < floor) or (pos.dir < 0 and o[j] > floor)
                    pos.exit_i, pos.exit, pos.reason = j, float(o[j] if gap else floor), "ochrona zysku"
                    trades.append(_finish(pos, day, eq, pos.notes.pop("_sd")))
                    pos = None
        if hard and pos is not None and j >= pos.entry_i and j <= eod and (
                (pos.dir > 0 and ll[j] <= pos.stop) or (pos.dir < 0 and hh[j] >= pos.stop)):
            gap = (pos.dir > 0 and o[j] < pos.stop) or (pos.dir < 0 and o[j] > pos.stop)
            pos.exit_i, pos.exit, pos.reason = j, float(o[j] if gap else pos.stop), "stop"
            trades.append(_finish(pos, day, eq, pos.notes.pop("_sd")))
            pos = None
        if pos is not None and j >= pos.entry_i:
            best = max(best, hh[j]) if pos.dir > 0 else min(best, ll[j])
        if offs[j] < 25 or (offs[j] + BAR_MIN) % 30:
            continue                                  # decyzje co 30 min od otwarcia, na zamknięciu świecy
        k = offs[j]
        if k not in sig or j + 1 >= len(day) or j >= eod:
            continue
        upper, lower = up_base * (1 + sig[k]), lo_base * (1 - sig[k])
        if pos is not None:
            stop_line = max(upper, vwap[j]) if pos.dir > 0 else min(lower, vwap[j])
            if (pos.dir > 0 and c[j] < stop_line) or (pos.dir < 0 and c[j] > stop_line):
                pos.exit_i, pos.exit, pos.reason = j + 1, float(o[j + 1]), "powrót do szumu"
                trades.append(_finish(pos, day, eq, pos.notes.pop("_sd")))
                pos = None
        if pos is None and (c[j] > upper or c[j] < lower):
            d = 1 if c[j] > upper else -1
            line = max(upper, vwap[j]) if d > 0 else min(lower, vwap[j])
            sd = max(abs(o[j + 1] - line), 0.002 * o[j + 1])
            pos = Trade(key, d, j + 1, float(o[j + 1]), float(o[j + 1] - d * sd), None)
            pos.notes["_sd"] = sd
            best = pos.entry
            pos.notes["upper"] = round(upper, 2)
            pos.notes["lower"] = round(lower, 2)
    if pos is not None:
        sd = pos.notes.pop("_sd")
        if eod < len(day):
            pos.exit_i, pos.exit, pos.reason = eod, float(c[eod]), "czas"
        trades.append(_finish(pos, day, eq, sd))
    return trades


# --- historia i eksport ---------------------------------------------------------------------

def run_history(df: pd.DataFrame) -> tuple[list[dict], dict | None]:
    """Wszystkie sesje po kolei (kapitał każdej strategii narasta). Zwraca (zakończone zagrania, dzień bieżący)."""
    days = split_days(df)
    equity = {k: CAPITAL for k in STRATEGIES}
    rows: list[dict] = []
    today = None
    prev_close = None
    prev_days: list[pd.DataFrame] = []
    ema = None
    model, r5 = orb5m_model(), []
    hist = _orb5m_hist(days) if model else []
    for n, (d, day) in enumerate(days):
        complete = _full_session(day)
        is_last = n == len(days) - 1
        o5m = _orb5m_for(model, hist, r5, f"{d:%Y-%m-%d}")
        trades = simulate_day(day, prev_close, prev_days, equity, complete, ema=ema, orb5m=o5m)
        r5 += [(f"{d:%Y-%m-%d}", t.r) for t in trades if t.strategy == "orb5" and t.r is not None]
        base = {}
        for fd in (1, -1):   # porównanie: ten sam stop i cel, kierunek narzucony (średnia z obu = losowy kierunek)
            for tr in simulate_day(day, prev_close, prev_days, equity, complete, force_dir=fd, orb5m=o5m):
                if tr.r is not None:
                    base.setdefault(tr.strategy, []).append(tr.r)
        for tr in trades:
            if tr.r is None:
                continue
            equity[tr.strategy] = round(equity[tr.strategy] + tr.pnl, 2)
            rows.append({"date": f"{d:%Y-%m-%d}", "strategy": tr.strategy, "dir": tr.dir,
                         "entry_time": f"{day.index[tr.entry_i].tz_convert('Europe/Warsaw'):%H:%M}",
                         "exit_time": f"{day.index[tr.exit_i].tz_convert('Europe/Warsaw'):%H:%M}",
                         "entry_t": int(day.index[tr.entry_i].timestamp() * 1000),
                         "exit_t": int(day.index[tr.exit_i].timestamp() * 1000),
                         "entry": round(tr.entry, 2), "exit": round(tr.exit, 2), "reason": tr.reason,
                         "stop": round(tr.stop, 2), "target": round(tr.target, 2) if tr.target else None,
                         "r": tr.r, "pnl": tr.pnl, "equity": equity[tr.strategy], "complete": complete,
                         "base_r": round(float(np.mean(base[tr.strategy])), 3) if tr.strategy in base else None,
                         **_excursion(tr, day)})
        if is_last:
            today = {"date": f"{d:%Y-%m-%d}", "complete": complete, "day": day, "trades": trades,
                     "prev_close": prev_close}
        if complete:
            prev_close = float(day["Close"].iloc[-1])
            prev_days.append(day)
            ema = _ema_roll(ema, day)
    return rows, today


def _stats(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    r = np.array([x["r"] for x in rows])
    b = [x["base_r"] for x in rows if x.get("base_r") is not None]
    pnl = sum(x["pnl"] for x in rows)
    t = float(r.mean() / (r.std(ddof=1) / math.sqrt(len(r)))) if len(r) > 2 and r.std(ddof=1) > 0 else None
    return {"n": len(rows), "hit_pct": round(float((r > 0).mean() * 100), 1), "avg_r": round(float(r.mean()), 3),
            "base_avg_r": round(float(np.mean(b)), 3) if b else None, "pnl": round(pnl, 2),
            "t": round(t, 2) if t is not None else None,
            "days": len({x["date"] for x in rows})}


def read_ledger() -> pd.DataFrame:
    return pd.read_csv(_ledger_path()) if _ledger_path().exists() else pd.DataFrame()


def archive_and_ledger(fresh: pd.DataFrame | None = None) -> dict:
    """Codziennie po sesji: dopisz świece do archiwum i zakończone sesje do dziennika na niby."""
    fresh = fetch() if fresh is None else fresh
    df = merge(load_archive(), fresh)
    if df.empty:
        return {"bars": 0, "added": 0}
    _archive_path().parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(_archive_path())
    rows, _ = run_history(df)
    led = read_ledger()
    full = [x for x in rows if x["complete"]]
    if len(led):
        last_done = str(led["date"].max())
        new = [x for x in full if x["date"] > last_done]
    else:
        # dziennik na niby zaczyna się od ostatniej pełnej sesji w chwili uruchomienia (wcześniej = test wstępny)
        first = max((x["date"] for x in full), default=None)
        new = [x for x in full if x["date"] == first]
    new = [{k: v for k, v in x.items() if k not in ("complete", "entry_t", "exit_t", "stop", "target")} for x in new]
    if new:
        _ledger_path().parent.mkdir(parents=True, exist_ok=True)
        out = pd.concat([led, pd.DataFrame(new)]) if len(led) else pd.DataFrame(new)
        out.to_csv(_ledger_path(), index=False)
    return {"bars": len(df), "added": len(new)}


def rhythm(df: pd.DataFrame) -> dict | None:
    """Rytm sesji bieżącego rynku z pełnych sesji w archiwum: średni ruch w każdym półgodzinnym
    odcinku (w % i jako część ruchu całego dnia) oraz jak często kierunek po pierwszej godzinie
    utrzymał się do zamknięcia."""
    days = [d for _, d in split_days(df) if _full_session(d) and _smin(d) == SESSION_MIN()]
    if len(days) < 10:
        return None
    sm = SESSION_MIN()
    blocks = list(range(0, sm, 30))
    acc = {b: [] for b in blocks}
    keep, ranges = [], []
    for d in days:
        offs = np.array([_mins(t) for t in d.index])
        o = d["Open"].to_numpy(); c = d["Close"].to_numpy()
        for b in blocks:
            m = (offs >= b) & (offs < b + 30)
            if m.any():
                i0, i1 = np.flatnonzero(m)[[0, -1]]
                acc[b].append(abs(c[i1] / o[i0] - 1) * 100)
        h1 = np.flatnonzero(offs < 60)
        if len(h1):
            first = c[h1[-1]] - o[0]
            if first != 0:
                keep.append(np.sign(c[-1] - o[0]) == np.sign(first))
        ranges.append((d["High"].max() / d["Low"].min() - 1) * 100)
    avg = {b: float(np.mean(v)) for b, v in acc.items() if v}
    tot = sum(avg.values()) or 1
    f = 60 / sm                                   # błądzenie losowe: P(ten sam znak) = 1/2 + asin(√f)/π
    return {"days": len(days), "first_hour_holds_pct": round(float(np.mean(keep)) * 100, 1) if keep else None,
            "first_hour_random_pct": round((0.5 + math.asin(math.sqrt(f)) / math.pi) * 100, 1),
            "avg_range_pct": round(float(np.mean(ranges)), 2),
            "blocks": [{"from": _clock(b), "to": _clock(min(b + 30, sm)), "move_pct": round(avg[b], 3),
                        "share_pct": round(avg[b] / tot * 100, 1)} for b in blocks if b in avg]}


def session_params(df: pd.DataFrame, rows: list[dict] | None = None) -> tuple[dict[str, dict], dict]:
    """Dane potrzebne do policzenia sygnałów jednej sesji poza Pythonem (asystent w aplikacji):
    wczorajsze zamknięcie i szerokość „szumu” (sigma) dla każdej minuty sesji – dokładnie tak, jak w run_history.
    Zwraca (parametry każdej sesji wg daty, parametry dla sesji bieżącej/następnej)."""
    per, prev_close, prev_days, ema = {}, None, [], None
    days = split_days(df)
    model = orb5m_model()
    hist = _orb5m_hist(days) if model else []
    r5 = [(x["date"], x["r"]) for x in (run_history(df)[0] if rows is None else rows) if x["strategy"] == "orb5"] if model else []

    def pack(date="9999"):
        sig = _sigma(prev_days) if len(prev_days) >= NOISE_DAYS // 2 else {}
        return {"prev_close": round(prev_close, 2) if prev_close else None,
                "sigma": {str(k): round(v, 7) for k, v in sorted(sig.items())},
                "ema": {k: (int(v) if k == "nd" else float(v)) for k, v in ema.items()} if ema else None,
                "orb5m": orb5m_ctx(hist, r5, date) if model else None}      # od kiedy gra – pilnuje „from” w modelu
    for n, (d, day) in enumerate(days):
        per[f"{d:%Y-%m-%d}"] = pack(f"{d:%Y-%m-%d}")
        if _full_session(day):
            prev_close = float(day["Close"].iloc[-1])
            prev_days.append(day)
            ema = _ema_roll(ema, day)
    nxt = pack()
    if days and not _full_session(days[-1][1]):
        nxt = per[f"{days[-1][0]:%Y-%m-%d}"]          # sesja trwa – jej parametry
    return per, nxt


REPLAY_SESSIONS = 60
SESSIONS_FROM = "2026-12-16"      # archiwum „Na żywo” – od dnia uruchomienia (decyzja właściciela)


def sessions_archive(df: pd.DataFrame, rows: list[dict]) -> list[dict]:
    """Zakończone sesje od SESSIONS_FROM: świece i zagrania strategii – do przeglądania w „Na żywo”."""
    out, prev = [], None
    params, _ = session_params(df)
    for d, day in split_days(df):
        full = _full_session(day)
        ds = f"{d:%Y-%m-%d}"
        if full and ds >= SESSIONS_FROM:
            out.append({"date": ds, "complete": True, "prev_close": prev, "sigma": params.get(ds, {}).get("sigma", {}),
                        "ema_seed": ema_seed(df, day.index[0]), "last_bar": day.index[-1].strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "bars": [[int(ts.timestamp() * 1000), round(r.Open, 2), round(r.High, 2), round(r.Low, 2), round(r.Close, 2),
                                  int(getattr(r, "Volume", 0)) if getattr(r, "Volume", 0) == getattr(r, "Volume", 0) else 0]
                                 for ts, r in zip(day.index, day.itertuples())],
                        "trades": [{"strategy": x["strategy"], "dir": x["dir"], "entry_t": x["entry_t"], "entry": x["entry"],
                                    "stop": x.get("stop"), "target": x.get("target"), "exit_t": x["exit_t"], "exit": x["exit"],
                                    "reason": x["reason"], "r": x["r"], "pnl": x["pnl"], "open": False, "notes": {}}
                                   for x in rows if x["date"] == ds]})
        if full:
            prev = round(float(day["Close"].iloc[-1]), 2)
    return out


def replay(df: pd.DataFrame, rows: list[dict]) -> dict:
    """Trening „zagraj sesję”: ostatnie pełne sesje (świece 5-min) + zagrania naszych strategii tego dnia."""
    days = split_days(df)
    params, _ = session_params(df, rows)
    out, prev = [], None
    for d, day in days:
        full = _full_session(day)
        if full and prev is not None:
            out.append({"date": f"{d:%Y-%m-%d}", "prev_close": round(prev, 2),
                        "sigma": params.get(f"{d:%Y-%m-%d}", {}).get("sigma", {}),
                        "ema": params.get(f"{d:%Y-%m-%d}", {}).get("ema"),
                        "orb5m": params.get(f"{d:%Y-%m-%d}", {}).get("orb5m"),
                        "bars": [[int(ts.timestamp() * 1000), round(r.Open, 2), round(r.High, 2), round(r.Low, 2), round(r.Close, 2)]
                                 for ts, r in zip(day.index, day.itertuples())],
                        "bots": [{"strategy": x["strategy"], "dir": x["dir"], "entry_t": x["entry_t"], "exit_t": x["exit_t"],
                                  "entry": x["entry"], "exit": x["exit"], "r": x["r"], "stop": x.get("stop"), "target": x.get("target"),
                                  "reason": x["reason"]}
                                 for x in rows if x["date"] == f"{d:%Y-%m-%d}"]})
        if full:
            prev = float(day["Close"].iloc[-1])
    return {"id": M.id, "name": M.name, "xtb": M.xtb, "spread": M.spread, "slip": M.slip, "open_mult": OPEN_COST_MULT,
            "open_cost_min": OPEN_COST_MIN, "hours": [_clock(0), _clock(SESSION_MIN())],
            "session_bars": SESSION_MIN() // BAR_MIN, "sessions": out[-REPLAY_SESSIONS:]}


def _export_one(fresh: pd.DataFrame | None, now: pd.Timestamp) -> dict:
    """Jeden rynek (bieżący M) do cfd.json."""
    basis = futures_basis() if fresh is None else None
    fresh = fetch() if fresh is None else fresh
    scale = fresh.attrs.get("scale")
    df = merge(load_archive(), fresh)
    rows, today = run_history(df)
    led = read_ledger()
    live_start = led["date"].min() if len(led) else None
    strategies = []
    for k, s in STRATEGIES.items():
        if k in ONLY and M.id not in ONLY[k]:
            continue
        mine = [x for x in rows if x["strategy"] == k]
        test = [x for x in mine if live_start is None or x["date"] < live_start]
        live = led[led["strategy"] == k].to_dict("records") if len(led) else []
        strategies.append({"id": k, **s, "rule": rule_text(k), "test": _stats(test), "live": _stats(live),
                           "equity": [[x["date"], x["equity"]] for x in mine][-250:],
                           "recent": mine[-80:][::-1]})
    t = now.tz_convert(M.tz)
    hm = t.hour * 60 + t.minute
    o, c = M.open[0] * 60 + M.open[1], M.close[0] * 60 + M.close[1]
    state = "zamknięta"
    if t.weekday() < 5 and o <= hm < c:
        state = "trwa"
    elif t.weekday() < 5 and hm < o:
        state = "przed otwarciem"
    out = {"id": M.id, "name": M.name, "xtb": M.xtb, "session": state, "live_start": live_start,
           "hours": [_clock(0), _clock(SESSION_MIN())], "session_bars": SESSION_MIN() // BAR_MIN,
           "has_volume": bool(M.volume_from), "volume_from": M.volume_from,
           "costs": {"spread_pts": M.spread, "slip_pts": M.slip, "open_mult": OPEN_COST_MULT,
                     "capital": CAPITAL, "risk_pct": RISK * 100, "leverage": MAX_LEVERAGE},
           "strategies": strategies, "today": None, "bars": len(df), "rhythm": rhythm(df),
           # asystent: parametry sesji (wczorajsze zamknięcie, szum) i reguły kosztów – sygnały liczy przeglądarka
           "assist": {**session_params(df, rows)[1], "orb5m_model": orb5m_model(), "open": list(M.open), "close": list(M.close), "tz": M.tz, "bar_min": BAR_MIN,
                      "early_close": {k: list(v) for k, v in EARLY_CLOSE.get(M.id, {}).items()},
                      "spread": M.spread, "slip": M.slip, "open_mult": OPEN_COST_MULT, "open_cost_min": OPEN_COST_MIN, "orb15d": ORB15D.get(M.id), "orb15d2": ORB15D2.get(M.id),
                      "noise_days": NOISE_DAYS, "scalp_from": SCALP_FROM if M.id in ONLY["szum5"] else None, "basis": basis, "scale": scale},
           "_replay": replay(df, rows), "_sessions": sessions_archive(df, rows),
           "_journal": {"live_start": live_start, "rows": [
               {k: x.get(k) for k in ("date", "strategy", "dir", "entry_time", "r", "reason", "mfe", "mae", "dur")}
               for x in rows if x.get("complete")]}}
    if today:
        day = today["day"]
        out["today"] = {
            "date": today["date"], "complete": today["complete"], "prev_close": today["prev_close"],
            "sigma": session_params(df)[0].get(today["date"], {}).get("sigma", {}),   # granice szumu na wykresie Na żywo
            "ema_seed": ema_seed(df, day.index[0]),
            "last_bar": day.index[-1].strftime("%Y-%m-%dT%H:%M:%SZ"),
            "open_t": int((day.index[0].tz_convert(M.tz).normalize() + pd.Timedelta(minutes=M.open[0] * 60 + M.open[1])).timestamp() * 1000),
            "bars": [[int(ts.timestamp() * 1000), round(r.Open, 2), round(r.High, 2), round(r.Low, 2), round(r.Close, 2),
                      int(getattr(r, "Volume", 0)) if getattr(r, "Volume", 0) == getattr(r, "Volume", 0) else 0]
                     for ts, r in zip(day.index, day.itertuples())],
            "trades": [{"strategy": t.strategy, "dir": t.dir, "entry_t": int(day.index[t.entry_i].timestamp() * 1000),
                        "entry": round(t.entry, 2), "stop": round(t.stop, 2),
                        "target": round(t.target, 2) if t.target else None,
                        "exit_t": int(day.index[t.exit_i].timestamp() * 1000) if t.exit_i is not None else None,
                        "exit": round(t.exit, 2) if t.exit is not None else None, "reason": t.reason,
                        "r": t.r, "pnl": t.pnl, "open": t.open, "notes": t.notes} for t in today["trades"]],
        }
    return out


def ema_seed(df: pd.DataFrame, first_ts) -> dict | None:
    """EMA 14/50/200 z zamknięć świec 5-min z sesji przed `first_ts` (ciągiem przez dni) – wartości na starcie dnia.
    Przeglądarka liczy je dalej świeca po świecy (wykres Na żywo, prośba właściciela 27.12.2026)."""
    closes = [c for d, day in split_days(df) if len(day) and day.index[0] < first_ts for c in day["Close"].to_numpy(float)]
    if len(closes) < 1000:      # EMA 200 potrzebuje kilku okresów rozgrzewki (archiwum ma ~60 sesji = ~4700 świec)
        return None
    out = {}
    for n in (14, 50, 200):
        a, e = 2 / (n + 1), closes[0]
        for c in closes[1:]:
            e = a * c + (1 - a) * e
        out[f"e{n}"] = round(float(e), 2)
    return out


def export(fresh: pd.DataFrame | None = None, now: pd.Timestamp | None = None, md=None,
           markets: tuple[str, ...] | None = None) -> dict:
    """Plik cfd.json: grane rynki (US100, US30, US500). `fresh` – świeże dane dla każdego rynku
    (None = pobierz z Yahoo; pusty DataFrame = tylko archiwum)."""
    now = now or pd.Timestamp.now(tz="UTC")
    out = {"generated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "markets": []}
    for mid in markets or tuple(MARKETS):
        with use(mid):
            try:
                out["markets"].append(_export_one(fresh, now))
            except Exception as e:  # noqa: BLE001
                log.warning("CFD %s: %s", mid, e)
    return out


def archive_all() -> dict:
    """Codzienny workflow: archiwum świec i dziennik na niby dla każdego rynku."""
    res = {}
    for mid in MARKETS:
        with use(mid):
            try:
                res[mid] = archive_and_ledger()
            except Exception as e:  # noqa: BLE001
                res[mid] = {"error": str(e)}
    return res
