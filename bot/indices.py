"""Same indeksy na wykresach (Nasdaq 100, S&P 500, Dow Jones, WIG20, mWIG40, WIG, DAX) – tylko do oglądania.

Notowania dzienne z Yahoo (polskie indeksy: Stooq, bo Yahoo ich nie ma), zapisywane w data/indices/<ID>.csv (dopisuje je codzienny workflow, poleceniem
`python -m bot.cli indices`). Strategie A/B/C ich nie używają – mają własne dane w data/prices.
"""
from __future__ import annotations

import logging

import pandas as pd

from .data import ROOT, _normalize, fetch_stooq, fetch_yahoo

log = logging.getLogger(__name__)

DIR = ROOT / "data" / "indices"
# id: (nazwa, symbol Yahoo albo None, rynek dla strefy czasowej, symbol Stooq albo None)
# 17.12.2026: Yahoo pod „WIG.WA” zwraca jedną sesję z 2019 r. innego instrumentu (na wykresie +52 925%),
# a WIG20.WA / MWIG40.WA nie mają historii – polskie indeksy bierzemy ze Stooq.
INDICES = {
    "NDX": ("Nasdaq 100", "^NDX", "US", "^ndx"),
    "GSPC": ("S&P 500", "^GSPC", "US", "^spx"),
    "DJI": ("Dow Jones", "^DJI", "US", "^dji"),
    # Stooq z GitHub Actions też nic nie zwraca (17.12.2026), więc gdy nie ma notowań indeksu, pokazujemy
    # fundusz ETF, który go odwzorowuje (w złotych, z dywidendami) – z wyraźnym dopiskiem w nazwie.
    "WIG20": ("WIG20", None, "GPW", "wig20"),
    "MWIG40": ("mWIG40", None, "GPW", "mwig40"),
    "WIG": ("WIG", None, "GPW", "wig"),
    "GDAXI": ("DAX", "^GDAXI", "DE", "^dax"),
}
# Duże debiuty giełdowe – tylko do oglądania na wykresach (nie trafiają do strategii A/B/C, które mają stały skład).
# Tickery sprawdzone 20.12.2026: SpaceX (SPCX, Nasdaq, debiut 12.06.2026), Anthropic (ANT, Nasdaq, debiut 19.11.2026).
IPO = {
    "SPCX": ("SpaceX", "SPCX", "US", None),
    "ANT": ("Anthropic", "ANT", "US", None),
}
# Pozostałe spółki z indeksów na wykresach (prośba właściciela 20.12.2026: „wszystkie firmy z tych indeksów”).
# S&P 500 i Dow Jones są już w data/prices; tu Nasdaq 100 spoza S&P 500 (skład z Wikipedii, czerwiec 2026)
# i DAX 40 (skład z Wikipedii, wrzesień 2025). id = symbol Yahoo (DAX z .DE, bo np. MRK to też Merck z USA).
NDX_ALL = set("""ADBE AMD ABNB ALNY GOOGL GOOG AMZN AEP AMGN ADI AAPL AMAT APP ARM ASML ALAB ADSK ADP AXON BKR BKNG AVGO CDNS
CTAS CSCO CCEP CMCSA CEG CPRT CRWV COST CRWD CSX DDOG DXCM FANG DASH EA EXC FAST FER FTNT GEHC GILD HON IDXX INTC INTU ISRG KDP
KLAC KHC LRCX LIN LITE MAR MRVL MELI META MCHP MU MSFT MSTR MDLZ MPWR MNST NBIS NFLX NVDA NXPI ORLY ODFL PCAR PLTR PANW PAYX PYPL
PDD PEP QCOM REGN RKLB ROP ROST SNDK STX SHOP SBUX SNPS TMUS TTWO TER TSLA TXN TRI VRTX WMT WBD WDC WDAY XEL""".split())
NDX_EXTRA = {
    "ALNY": "Alnylam", "ARM": "Arm Holdings", "ASML": "ASML", "ALAB": "Astera Labs", "CCEP": "Coca-Cola Europacific",
    "CRWV": "CoreWeave", "EA": "Electronic Arts", "FER": "Ferrovial", "MELI": "MercadoLibre", "MSTR": "Strategy (MicroStrategy)",
    "NBIS": "Nebius", "PDD": "PDD Holdings", "RKLB": "Rocket Lab", "SHOP": "Shopify", "TRI": "Thomson Reuters",
    "WBD": "Warner Bros. Discovery",
}
DAX40 = {
    "ADS": "Adidas", "AIR": "Airbus", "ALV": "Allianz", "BAS": "BASF", "BAYN": "Bayer", "BEI": "Beiersdorf", "BMW": "BMW",
    "BNR": "Brenntag", "CBK": "Commerzbank", "CON": "Continental", "DTG": "Daimler Truck", "DBK": "Deutsche Bank",
    "DB1": "Deutsche Börse", "DHL": "DHL Group", "DTE": "Deutsche Telekom", "EOAN": "E.ON", "FRE": "Fresenius",
    "FME": "Fresenius Medical Care", "G1A": "GEA Group", "HNR1": "Hannover Re", "HEI": "Heidelberg Materials",
    "HEN3": "Henkel", "IFX": "Infineon", "MBG": "Mercedes-Benz", "MRK": "Merck KGaA", "MTX": "MTU Aero Engines",
    "MUV2": "Munich Re", "PAH3": "Porsche SE", "QIA": "Qiagen", "RHM": "Rheinmetall", "RWE": "RWE", "SAP": "SAP",
    "G24": "Scout24", "SIE": "Siemens", "ENR": "Siemens Energy", "SHL": "Siemens Healthineers", "SY1": "Symrise",
    "VOW3": "Volkswagen", "VNA": "Vonovia", "ZAL": "Zalando",
}
SEGMENT = {k: "IPO" for k in IPO}
for t, n in NDX_EXTRA.items():
    INDICES[t] = (n, t, "US", None); SEGMENT[t] = "NDX"
for t, n in DAX40.items():
    INDICES[f"{t}.DE"] = (n, f"{t}.DE", "DE", None); SEGMENT[f"{t}.DE"] = "DAX"
INDICES.update(IPO)
MIN_BARS_IPO = 5        # świeże spółki mają krótką historię
MAX_DAY_MOVE_STOCK = 0.9  # pojedyncza spółka potrafi skoczyć o 40% – odrzucamy dopiero sklejone różne serie


def segment(iid: str) -> str:
    return SEGMENT.get(iid, "INDEX")
# zastępstwo, gdy indeksu nie da się pobrać: (symbol Yahoo, nazwa na liście)
PROXY = {"WIG20": ("ETFBW20TR.WA", "WIG20 · ETF Beta (WIG20TR)"), "MWIG40": ("ETFBM40TR.WA", "mWIG40 · ETF Beta (mWIG40TR)")}
# symbole do notowań śródsesyjnych (Yahoo ma 5-min WIG20 – z niego korzysta też CFD – ale nie ma jego historii dziennej)
INTRADAY = {k: v[1] for k, v in INDICES.items() if v[1]} | {"WIG20": "WIG20.WA"}
MIN_BARS = 250          # krótsza historia = podejrzane źródło
MAX_AGE_DAYS = 10       # ostatnia sesja starsza = nieaktualne
MAX_DAY_MOVE = 0.25     # indeks nie zmienia się o >25% w jedną sesję – to sklejone różne serie


def name_of(iid: str, df: pd.DataFrame) -> str:
    return PROXY[iid][1] if "_proxy" in df.columns else INDICES[iid][0]


def valid(df: pd.DataFrame | None, now: pd.Timestamp | None = None, iid: str | None = None) -> bool:
    """Czy seria wygląda na prawdziwy indeks: dość długa, aktualna i bez skoków między sesjami."""
    stock = iid in SEGMENT
    if df is None or len(df) < (MIN_BARS_IPO if stock else MIN_BARS):
        return False
    now = now or pd.Timestamp.now(tz=None)
    last = pd.Timestamp(df.index[-1]).tz_localize(None) if pd.Timestamp(df.index[-1]).tzinfo else pd.Timestamp(df.index[-1])
    if (now - last).days > MAX_AGE_DAYS:
        return False
    r = df["Close"].pct_change().abs().dropna()
    return not len(r) or float(r.max()) <= (MAX_DAY_MOVE_STOCK if stock else MAX_DAY_MOVE)


def path(iid: str):
    return DIR / f"{iid}.csv"


def read(iid: str) -> pd.DataFrame | None:
    p = path(iid)
    if not p.exists():
        return None
    df = pd.read_csv(p, index_col=0, parse_dates=True)
    return df if len(df) else None


def update(save: bool = True) -> dict[str, pd.DataFrame]:
    """Dociąga brakujące sesje (albo 10 lat przy pierwszym razie). Błąd pobierania = zostają dane z pliku."""
    out = {}
    for iid, (_, ysym, _, ssym) in INDICES.items():
        old = read(iid)
        if old is not None and not valid(old, pd.Timestamp(old.index[-1]), iid):
            old = None                                   # zepsuty plik z wcześniejszego źródła – pobierz od nowa
        if old is not None and "_proxy" in old.columns:
            old = None                                   # zastępczy ETF – co dzień od nowa (może wróci prawdziwy indeks)
        start = None if old is None else old.index[-1] - pd.Timedelta(days=7)
        new = fetch_yahoo(ysym, start) if ysym else None
        if (new is None or not len(new)) and ssym:
            new = fetch_stooq(ssym)                      # Stooq daje zawsze całą historię
        df = old
        if new is not None and len(new):
            df = new if old is None else pd.concat([old, _normalize(new)])
            df = df[~df.index.duplicated(keep="last")].sort_index()
        if not valid(df, iid=iid) and iid in PROXY:
            px = fetch_yahoo(PROXY[iid][0], None)
            if valid(px):
                df = px.assign(_proxy=1)
        if not valid(df, iid=iid):
            log.warning("Indeks %s: brak wiarygodnych notowań – pomijam", iid)
            continue
        out[iid] = df
        if save:
            DIR.mkdir(parents=True, exist_ok=True)
            df.to_csv(path(iid))
    return out


def load_all(fetch: bool) -> dict[str, pd.DataFrame]:
    if fetch:
        return update(save=False)
    return {k: d for k in INDICES if (d := read(k)) is not None and valid(d, d.index[-1], k)}
