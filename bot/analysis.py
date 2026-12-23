"""Analiza wykresu: skaner pojęć z analizy technicznej (bez portfeli na niby).

Dla każdego pojęcia (np. „fill the gap”, przecięcie EMA 200, dywergencja RSI):
  * statystyka na wszystkich naszych danych – jak często „zadziałało” i ile średnio dało,
    w porównaniu z losowym dniem,
  * „dziś na rynku” – gdzie pojęcie wystąpiło na ostatniej sesji (spółki z wykresów),
  * przykłady z historii (udane i nieudane) z wycinkiem wykresu.

Wykrywanie używa wyłącznie danych do dnia zdarzenia włącznie (tests/test_analysis.py).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators as ind

AFTER_PAD = 10
EXAMPLES_OK = 5
EXAMPLES_BAD = 3
TODAY_WINDOW = 3          # ile ostatnich sesji pokazujemy w „dziś na rynku”

SOURCES = {
    "plastun": "Plastun, Sibande, Gupta i Wohar (2020), „Price gap anomaly in the US stock market: The whole "
               "story”, North American Journal of Economics and Finance",
    "blr": "Brock, Lakonishok i LeBaron (1992), Journal of Finance – reguły średnich i wybicia z zakresu "
           "na indeksie Dow Jones 1897–1986",
    "stw": "Sullivan, Timmermann i White (1999), Journal of Finance – po uwzględnieniu przeszukiwania danych "
           "przewaga takich reguł po 1986 r. w dużej mierze znika",
    "faber": "Faber (2007), „A Quantitative Approach to Tactical Asset Allocation”",
    "chong": "Chong i Ng (2008), Applied Economics Letters; Chong, Ng i Liew (2014), „Revisiting the Performance "
             "of MACD and RSI Oscillators”, Journal of Risk and Financial Management – wyniki mieszane, zależne od rynku",
    "wilder": "J. W. Wilder (1978), „New Concepts in Technical Trading Systems” – RSI",
    "appel": "G. Appel – twórca MACD (lata 70.)",
    "lento": "Lento, Gradojevic i Wright (2007), „Investment information content in Bollinger Bands?”, "
             "Applied Financial Economics Letters – po kosztach brak przewagi",
    "bollinger": "J. Bollinger, „Bollinger on Bollinger Bands” (2001) – „squeeze” jako zapowiedź dużego ruchu",
    "marshall": "Marshall, Young i Rose (2006), „Candlestick technical trading strategies: Can they create value "
                "for investors?”, Journal of Banking & Finance – brak wartości na akcjach z indeksu Dow Jones",
    "nison": "S. Nison, „Japanese Candlestick Charting Techniques” (1991)",
    "murphy": "J. Murphy, „Analiza techniczna rynków finansowych”",
    "turtle": "Zasady „Żółwi” Richarda Dennisa (lata 80.) – kupno na wybiciu ponad szczyt z 20/55 dni",
    "jegadeesh": "Jegadeesh (1990), Journal of Finance – krótkoterminowe odwrócenie",
    "tsmom": "Moskowitz, Ooi i Pedersen (2012), „Time Series Momentum”, Journal of Financial Economics",
}

CONCEPTS: dict[str, dict] = {
    "gap": {
        "name": "Fill the gap (zamykanie luk)", "horizon": 5, "before": 140, "chart": [],
        "what": "Luka to sytuacja, gdy sesja otwiera się wyraźnie wyżej albo niżej niż wczorajsze zamknięcie – na "
                "wykresie powstaje „dziura”. „Fill the gap” to przekonanie, że kurs wraca, by ją zamknąć, czyli "
                "dotknąć wczorajszego zamknięcia. Gra „pod zamknięcie luki” to sprzedaż po luce w górę albo kupno "
                "po luce w dół, z celem na wczorajszym zamknięciu.",
        "rule": "Luka: otwarcie co najmniej 1% (i co najmniej pół typowego dziennego ruchu) od wczorajszego "
                "zamknięcia. Zamknięta, gdy kurs dotknie wczorajszego zamknięcia. Liczymy, jak często dzieje się "
                "to tego samego dnia i w ciągu 5 sesji.",
        "where": "XTB i TradingView: luki widać same na wykresie świecowym (interwał D1). Na TradingView jest też "
                 "gotowy wskaźnik „Gaps”. Linia na wykresie oznacza poziom zamknięcia luki.",
        "guides": "Poradniki dzielą luki na: zwykłe (zwykle się zamykają), wybicia (początek trendu, często się nie "
                  "zamykają), ucieczki (w środku trendu) i wyczerpania (na końcu trendu). Mniejsze luki bez "
                  "wiadomości zamykają się częściej niż duże luki po ważnych informacjach.",
        "research": "Badania na rynku USA wskazują, że w dniu luki kurs częściej idzie dalej w jej kierunku, niż "
                    "ją zamyka, a powiedzenie „każda luka się zamyka” to raczej mit niż reguła. W naszych danych z USA "
                    "tego samego dnia zamyka się ok. 28% luk, a prawie tyle samo (ok. 27%) odjeżdża dalej o tyle, ile "
                    "wynosiła luka. Wyższy odsetek na GPW (ok. 48%) robią głównie mało płynne spółki – wśród "
                    "największych spółek WIG20 jest ok. 31% do 30%, czyli jak rzut monetą.",
        "sources": ["plastun", "murphy"],
    },
    "ema200": {
        "name": "Przecięcie EMA 200", "horizon": 20, "before": 260, "chart": ["ema200"],
        "what": "EMA 200 to wykładnicza średnia z 200 sesji – najpopularniejsza linia długiego trendu. Zamknięcie "
                "nad nią po okresie pod nią traktuje się jako sygnał „trend się odwraca w górę”, a pod nią – w dół.",
        "rule": "Kurs zamyka się nad EMA 200 po co najmniej 20 sesjach pod nią (long) albo odwrotnie (short). "
                "Sprawdzamy, gdzie jest kurs po 20 sesjach.",
        "where": "XTB: Wskaźniki → Średnia krocząca (EMA), okres 200. TradingView: wskaźnik „Moving Average "
                 "Exponential”, długość 200.",
        "guides": "Nad EMA 200 szukaj okazji do kupna, pod nią – ostrożnie. Pojedyncze przecięcie często bywa "
                  "fałszywe, dlatego poradniki każą czekać na potwierdzenie (np. 2–3 zamknięcia po drugiej stronie).",
        "research": "Reguły „bądź w rynku tylko nad średnią długoterminową” historycznie omijały najgorsze "
                    "fragmenty bess (głównie zmniejszały straty, mniej zwiększały zyski). W nowszych danych przewaga "
                    "pojedynczych przecięć jest niewielka.",
        "sources": ["faber", "blr", "stw"],
    },
    "golden": {
        "name": "Złoty i śmiertelny krzyż (średnie 50 i 200)", "horizon": 20, "before": 260, "chart": ["ma50_200"],
        "what": "Złoty krzyż: średnia z 50 sesji przecina od dołu średnią z 200 – sygnał długoterminowego wzrostu. "
                "Śmiertelny krzyż: przecięcie w dół.",
        "rule": "Dzień przecięcia SMA 50 i SMA 200. Sprawdzamy kierunek kursu po 20 sesjach.",
        "where": "XTB i TradingView: dwie średnie kroczące (SMA) o okresach 50 i 200.",
        "guides": "Bardzo popularny w mediach sygnał. Poradniki przyznają, że jest spóźniony – pojawia się, gdy "
                  "dużą część ruchu już widać.",
        "research": "Reguły przecięć średnich działały na starych danych Dow Jones; po uwzględnieniu przeszukiwania "
                    "danych i kosztów ich przewaga w ostatnich dekadach jest mała.",
        "sources": ["blr", "stw", "murphy"],
    },
    "rsi": {
        "name": "RSI wychodzi z wyprzedania / wykupienia", "horizon": 10, "before": 140, "chart": ["rsi"],
        "what": "RSI (0–100) mierzy siłę ostatnich wzrostów wobec spadków. Poniżej 30 – „wyprzedanie”, powyżej "
                "70 – „wykupienie”. Sygnał to powrót RSI z tych stref.",
        "rule": "RSI(14) przecina 30 od dołu (long) albo 70 od góry (short). Kierunek kursu po 10 sesjach.",
        "where": "XTB: Wskaźniki → RSI, okres 14, poziomy 30 i 70. TradingView: „Relative Strength Index”.",
        "guides": "Sama strefa nie jest sygnałem – w silnym trendzie RSI potrafi długo być nad 70. Dlatego czeka "
                  "się na wyjście ze strefy, najlepiej zgodnie z głównym trendem.",
        "research": "Testy RSI na różnych giełdach dają wyniki mieszane – bywa lepszy od „kup i trzymaj” na jednych "
                    "rynkach, gorszy na innych.",
        "sources": ["wilder", "chong"],
    },
    "macd": {
        "name": "MACD przecina linię sygnału", "horizon": 10, "before": 140, "chart": ["macd"],
        "what": "MACD to różnica dwóch średnich wykładniczych (12 i 26). Linia sygnału to jej średnia z 9 sesji. "
                "Przecięcie w górę = przyspieszenie wzrostów, w dół = spadków.",
        "rule": "MACD przecina linię sygnału w górę poniżej zera (long) albo w dół powyżej zera (short). Kierunek "
                "kursu po 10 sesjach.",
        "where": "XTB: Wskaźniki → MACD (12, 26, 9). TradingView: „MACD”.",
        "guides": "Najmocniejsze mają być przecięcia daleko od zera i zgodne z głównym trendem; w trendzie bocznym "
                  "MACD daje dużo fałszywych sygnałów.",
        "research": "Jak przy RSI: wyniki mieszane, mocno zależne od rynku i okresu.",
        "sources": ["appel", "chong"],
    },
    "boll": {
        "name": "Wstęgi Bollingera: powrót do wstęgi", "horizon": 10, "before": 140, "chart": ["boll"],
        "what": "Wstęgi Bollingera to średnia 20 sesji ± 2 odchylenia standardowe. Zamknięcie poza wstęgą to ruch "
                "„przesadny”, a powrót do środka ma zapowiadać odbicie w stronę średniej.",
        "rule": "Wczoraj zamknięcie pod dolną wstęgą, dziś z powrotem w środku (long); lustrzanie przy górnej "
                "(short). Kierunek kursu po 10 sesjach.",
        "where": "XTB: Wskaźniki → Bollinger Bands (20, 2). TradingView: „Bollinger Bands”.",
        "guides": "Wstęgi zwężają się w spokoju i rozszerzają przy dużych ruchach. Powrót do wstęgi poradniki "
                  "traktują jako sygnał powrotu do średniej, ale w silnym trendzie kurs potrafi „iść po wstędze”.",
        "research": "Test na indeksach i spółkach w USA i Kanadzie: po kosztach brak przewagi.",
        "sources": ["bollinger", "lento"],
    },
    "squeeze": {
        "name": "Ściśnięcie Bollingera (squeeze) i wybicie", "horizon": 10, "before": 160, "chart": ["boll"],
        "what": "Gdy wstęgi Bollingera są najwęższe od miesięcy, rynek „zbiera siły”. Wybicie poza wstęgę po takim "
                "okresie ma zapowiadać większy ruch w tę stronę.",
        "rule": "W ostatnich 5 sesjach szerokość wstęg była najmniejsza z 120 sesji, a dziś kurs zamyka się nad "
                "górną (long) albo pod dolną wstęgą (short). Kierunek po 10 sesjach.",
        "where": "XTB i TradingView: Bollinger Bands (20, 2); na TradingView też „Bollinger BandWidth”.",
        "guides": "Klasyczny sygnał Johna Bollingera. Uwaga na „fałszywe wybicie” – pierwszy ruch bywa pułapką.",
        "research": "Mało badań akademickich; sprawdzamy na naszych danych.",
        "sources": ["bollinger"],
    },
    "divergence": {
        "name": "Dywergencja RSI", "horizon": 10, "before": 140, "chart": ["rsi"],
        "what": "Dywergencja byka: kurs robi niższy dołek niż poprzednio, ale RSI robi wyższy – spadki tracą siłę. "
                "Dywergencja niedźwiedzia: kurs robi wyższy szczyt, a RSI niższy.",
        "rule": "Dziś najniższe zamknięcie z 20 sesji, a RSI(14) wyżej niż przy poprzednim takim dołku sprzed "
                "5–30 sesji i poniżej 40 (long); lustrzanie dla szczytów i RSI powyżej 60 (short).",
        "where": "XTB i TradingView: RSI (14) pod wykresem – porównaj dołki kursu i RSI. Na TradingView jest też "
                 "gotowy „RSI Divergence Indicator”.",
        "guides": "Jedno z ulubionych pojęć poradników: „dywergencja zapowiada odwrócenie”. Zwykle radzą czekać na "
                  "potwierdzenie (np. przebicie lokalnego oporu).",
        "research": "Brak solidnych badań akademickich potwierdzających skuteczność. Sprawdzamy na naszych danych.",
        "sources": ["wilder", "murphy"],
    },
    "breakout20": {
        "name": "Wybicie z 20 sesji (kanał Donchiana)", "horizon": 10, "before": 140, "chart": [],
        "what": "Kurs zamyka się powyżej najwyższej ceny z 20 sesji (long) albo poniżej najniższej (short) – "
                "wybicie z konsolidacji. Na tym opierali się słynni „Żółwie”.",
        "rule": "Zamknięcie ponad maksimum (pod minimum) z poprzednich 20 sesji, pierwsze od 10 sesji. Linia na "
                "wykresie to przebity poziom. Kierunek po 10 sesjach.",
        "where": "TradingView: „Donchian Channels” (20). W XTB: narysuj poziomą linię na szczycie konsolidacji.",
        "guides": "Wsparcie i opór: poziom, od którego kurs wcześniej się odbijał. Po wybiciu stary opór często staje "
                  "się wsparciem („zmiana ról”).",
        "research": "Reguły wybicia z zakresu działały w starych danych Dow Jones; trend z ostatnich miesięcy ma "
                    "skłonność do trwania (momentum), ale w akcjach pojedyncze wybicia często są fałszywe.",
        "sources": ["turtle", "blr", "tsmom"],
    },
    "engulfing": {
        "name": "Świeca objęcia (engulfing)", "horizon": 10, "before": 140, "chart": [],
        "what": "Objęcie hossy: po spadkach biała świeca, której korpus w całości „obejmuje” korpus poprzedniej "
                "czarnej. Objęcie bessy: odwrotnie, po wzrostach.",
        "rule": "Objęcie przy najniższym zamknięciu z 10 sesji (long) albo przy najwyższym (short). Kierunek po "
                "10 sesjach.",
        "where": "XTB i TradingView: widać na wykresie świecowym; TradingView ma też gotowe wskaźniki formacji "
                 "świecowych („Candlestick Patterns”).",
        "guides": "Jedna z najpopularniejszych formacji świecowych; poradniki uważają ją za mocniejszą przy dużym "
                  "obrocie i przy ważnym wsparciu/oporze.",
        "research": "Szeroki test formacji świecowych na akcjach z indeksu Dow Jones nie znalazł w nich wartości "
                    "dla inwestora.",
        "sources": ["nison", "marshall"],
    },
}


def _events(df: pd.DataFrame) -> dict[str, tuple[pd.Series, pd.Series, pd.Series | None]]:
    """Dla każdego pojęcia: (long, short, poziom do narysowania albo None). Tylko dane do t włącznie."""
    o, h, l, c = df["Open"], df["High"], df["Low"], df["Close"]
    pc = c.shift(1)
    atr_pct = ind.atr(df, 14) / c * 100
    gap = (o / pc - 1) * 100
    big = gap.abs() >= np.maximum(1.0, 0.5 * atr_pct.shift(1))
    ema = c.ewm(span=200, adjust=False, min_periods=200).mean()
    below20 = (c < ema).astype(float).rolling(20).min().shift(1) == 1
    above20 = (c > ema).astype(float).rolling(20).min().shift(1) == 1
    ma50, ma200 = ind.sma(c, 50), ind.sma(c, 200)
    rsi = ind.rsi(c, 14)
    e12, e26 = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    macd = e12 - e26
    sig = macd.ewm(span=9, adjust=False).mean()
    mid = c.rolling(20).mean()
    sd = c.rolling(20).std(ddof=0)
    up_b, lo_b = mid + 2 * sd, mid - 2 * sd
    width = (up_b - lo_b) / mid
    squeezed = (width <= width.rolling(120).min() * 1.0001).astype(float).rolling(5).max() == 1
    hi20, lo20 = h.rolling(20).max().shift(1), l.rolling(20).min().shift(1)
    brk_up, brk_dn = c > hi20, c < lo20
    # dywergencja: dziś najniższe zamknięcie z 20 sesji; poprzedni taki dołek 5–30 sesji wcześniej
    low20 = c <= c.rolling(20).min()
    high20 = c >= c.rolling(20).max()
    prev_low_rsi = rsi.where(low20).shift(5).ffill(limit=25)
    prev_high_rsi = rsi.where(high20).shift(5).ffill(limit=25)
    body_lo, body_hi = np.minimum(o, c), np.maximum(o, c)
    pbody_lo, pbody_hi = body_lo.shift(1), body_hi.shift(1)
    bull_eng = (c > o) & (c.shift(1) < o.shift(1)) & (body_lo <= pbody_lo) & (body_hi >= pbody_hi)
    bear_eng = (c < o) & (c.shift(1) > o.shift(1)) & (body_lo <= pbody_lo) & (body_hi >= pbody_hi)
    return {
        "gap": (big & (gap < 0), big & (gap > 0), pc),
        "ema200": ((c > ema) & below20, (c < ema) & above20, ema),
        "golden": ((ma50 > ma200) & (ma50.shift(1) <= ma200.shift(1)),
                   (ma50 < ma200) & (ma50.shift(1) >= ma200.shift(1)), None),
        "rsi": ((rsi > 30) & (rsi.shift(1) <= 30), (rsi < 70) & (rsi.shift(1) >= 70), None),
        "macd": ((macd > sig) & (macd.shift(1) <= sig.shift(1)) & (macd < 0),
                 (macd < sig) & (macd.shift(1) >= sig.shift(1)) & (macd > 0), None),
        "boll": ((c.shift(1) < lo_b.shift(1)) & (c > lo_b), (c.shift(1) > up_b.shift(1)) & (c < up_b), None),
        "squeeze": (squeezed & (c > up_b), squeezed & (c < lo_b), None),
        "divergence": (low20 & (rsi < 40) & (rsi > prev_low_rsi + 3),
                       high20 & (rsi > 60) & (rsi < prev_high_rsi - 3), None),
        "breakout20": (brk_up & ~(brk_up.shift(1).rolling(10).max() == 1),
                       brk_dn & ~(brk_dn.shift(1).rolling(10).max() == 1), None),
        "engulfing": (bull_eng & (c.shift(1) <= c.rolling(10).min().shift(1)),
                      bear_eng & (c.shift(1) >= c.rolling(10).max().shift(1)), None),
    }


def _level(k: str, df: pd.DataFrame, i: int, d: int, lvl: pd.Series | None) -> float | None:
    if k == "breakout20":
        w = df.iloc[i - 20:i]
        return float(w["High"].max() if d > 0 else w["Low"].min())
    if lvl is not None and not np.isnan(lvl.iloc[i]):
        return float(lvl.iloc[i])
    return None


def _outcome(k: str, df: pd.DataFrame, i: int, d: int) -> dict | None:
    """Wynik zdarzenia; None, jeśli brak wystarczającej przyszłości."""
    H = CONCEPTS[k]["horizon"]
    if i + H >= len(df):
        return None
    c = df["Close"].to_numpy()
    if k == "gap":
        pc = c[i - 1]
        o = float(df["Open"].iloc[i])
        lows, highs = df["Low"].to_numpy(), df["High"].to_numpy()
        # d = kierunek gry „pod zamknięcie” (luka w dół → long, cel = wczorajsze zamknięcie)
        hit = (lambda j: highs[j] >= pc) if d > 0 else (lambda j: lows[j] <= pc)
        fill_day = next((j - i for j in range(i, i + H + 1) if hit(j)), None)
        ret_day = (abs(pc / o - 1) if fill_day == 0 else d * (c[i] / o - 1)) * 100
        return {"ok": fill_day == 0, "fill_day": fill_day, "ret": ret_day}
    ret = d * (c[i + H] / c[i] - 1) * 100
    return {"ok": ret > 0, "ret": ret}


def _bars(df: pd.DataFrame, a: int, b: int) -> tuple[list, list]:
    seg = df.iloc[a:b]
    bars = [[round(float(r.Open), 4), round(float(r.High), 4), round(float(r.Low), 4), round(float(r.Close), 4),
             int(r.Volume) if r.Volume == r.Volume else 0] for r in seg.itertuples()]
    return bars, [f"{x:%Y-%m-%d}" for x in seg.index]


def _item(k, sym, name, market, df, i, d, lvl, out) -> dict:
    cfg = CONCEPTS[k]
    a = max(0, i - cfg["before"] + 1)
    b = min(len(df), i + cfg["horizon"] + AFTER_PAD + 1)
    bars, dates = _bars(df, a, b)
    it = {"symbol": sym, "name": name, "market": market, "date": f"{df.index[i]:%Y-%m-%d}", "dir": "long" if d > 0 else "short",
          "at": int(i - a), "close": round(float(df["Close"].iloc[i]), 4), "level": _level(k, df, i, d, lvl),
          "bars": bars, "dates": dates}
    if k == "gap" and out is None:   # dzisiejsze luki: czy już się zamknęły (na tylu sesjach, ile mamy)
        pc = float(df["Close"].iloc[i - 1])
        col = df["High"] if d > 0 else df["Low"]
        hit = [j - i for j in range(i, len(df)) if (col.iloc[j] >= pc if d > 0 else col.iloc[j] <= pc)]
        it["fill_day"] = int(hit[0]) if hit else None
        it["sessions"] = int(len(df) - i)
    if k == "gap":
        it["gap_pct"] = round(float((df["Open"].iloc[i] / df["Close"].iloc[i - 1] - 1) * 100), 2)
    if out:
        it.update({"ok": bool(out["ok"]), "ret_pct": round(out["ret"], 2)})
        if "fill_day" in out:
            it["fill_day"] = None if out["fill_day"] is None else int(out["fill_day"])
    return it


def build(prices: dict[str, pd.DataFrame], names: dict[str, str], markets: dict[str, str],
          chart_syms: set[str], years: int = 3) -> dict:
    stats = {k: {"n": 0, "ok": 0, "ret": 0.0, "fill5": 0, "long": 0} for k in CONCEPTS}
    months = {k: {} for k in CONCEPTS}   # miesiąc -> [n, ok, long] (do przedziału ufności liczonego blokami miesięcy)
    split = {k: {} for k in CONCEPTS}   # (grupa) -> [n, ok]
    base = {"n": {}, "up": {}, "ret": {}}
    examples = {k: [] for k in CONCEPTS}
    today = {k: [] for k in CONCEPTS}
    last_day = max(df.index[-1] for df in prices.values())
    cutoff = last_day - pd.DateOffset(years=years)
    for sym, df in sorted(prices.items()):
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
        if len(df) < 260:
            continue
        c = df["Close"]
        for H in {cfg["horizon"] for cfg in CONCEPTS.values()}:
            fwd = (c.shift(-H) / c - 1).dropna()
            base["n"][H] = base["n"].get(H, 0) + len(fwd)
            base["up"][H] = base["up"].get(H, 0) + int((fwd > 0).sum())
            base["ret"][H] = base["ret"].get(H, 0.0) + float(fwd.sum() * 100)
        ev = _events(df)
        mkt = "GPW" if markets.get(sym) == "GPW" else "USA"
        trend_up = (c > ind.sma(c, 200)).to_numpy()
        for k, (lo, sh, lvl) in ev.items():
            for d, mask in ((1, lo), (-1, sh)):
                idx = np.flatnonzero(mask.fillna(False).to_numpy())
                for i in idx:
                    if i < 1:
                        continue
                    out = _outcome(k, df, i, d)
                    if out is not None:
                        s = stats[k]
                        s["n"] += 1; s["ok"] += out["ok"]; s["ret"] += out["ret"]; s["long"] += d > 0
                        mv = months[k].setdefault(f"{df.index[i]:%Y-%m}", [0, 0, 0])
                        mv[0] += 1; mv[1] += int(out["ok"]); mv[2] += int(d > 0)
                        if k == "gap" and out["fill_day"] is not None and out["fill_day"] <= 5:
                            s["fill5"] += 1
                        for g in (f"m:{mkt}", f"d:{'long' if d > 0 else 'short'}",
                                  f"t:{'zgodnie' if (d > 0) == bool(trend_up[i]) else 'pod prąd'}"):
                            v = split[k].setdefault(g, [0, 0])
                            v[0] += 1; v[1] += int(out["ok"])
                    if sym not in chart_syms:
                        continue
                    if out is not None and df.index[i] >= cutoff:
                        examples[k].append((df.index[i], sym, i, d, out))
                    if i >= len(df) - TODAY_WINDOW and df.index[-1] >= last_day - pd.Timedelta(days=5):
                        today[k].append(_item(k, sym, names.get(sym, sym), markets.get(sym, ""), df, i, d, lvl, out))
    out = {"generated_for": f"{last_day:%Y-%m-%d}", "concepts": []}
    files = {}
    for k, cfg in CONCEPTS.items():
        s = stats[k]
        H = cfg["horizon"]
        exs = sorted(examples[k], key=lambda e: e[0], reverse=True)
        good, bad, used_sym, used_day = [], [], set(), set()
        for e in exs:   # różne spółki i różne dni, najnowsze najpierw
            lst, cap = (good, EXAMPLES_OK) if e[4]["ok"] else (bad, EXAMPLES_BAD)
            if len(lst) >= cap or e[1] in used_sym or e[0] in used_day:
                continue
            lst.append(e); used_sym.add(e[1]); used_day.add(e[0])
        items = []
        for _, sym, i, d, o in sorted(good + bad, key=lambda e: e[0], reverse=True):
            df = prices[sym][["Open", "High", "Low", "Close", "Volume"]].dropna()
            lvl = _events(df)[k][2]
            items.append(_item(k, sym, names.get(sym, sym), markets.get(sym, ""), df, i, d, lvl, o))
        base_up = base["up"][H] / base["n"][H] * 100 if base["n"].get(H) else None
        long_share = s["long"] / s["n"] if s["n"] else 0.5
        # losowy dzień w tym samym kierunku (z wagą udziału sygnałów long/short)
        base_hit = None if base_up is None else long_share * base_up + (1 - long_share) * (100 - base_up)
        summary = {"id": k, "name": cfg["name"], "horizon": H, "n": s["n"],
                   "hit_pct": round(float(s["ok"]) / s["n"] * 100, 1) if s["n"] else None,
                   "avg_ret_pct": round(float(s["ret"]) / s["n"], 2) if s["n"] else None,
                   "base_hit_pct": round(base_hit, 1) if base_hit is not None else None,
                   "base_up_pct": round(base_up, 1) if base_up is not None else None,
                   "today": len(today[k])}
        base_ret = base["ret"][H] / base["n"][H] if base["n"].get(H) else None
        if base_ret is not None:   # losowy dzień w tym samym kierunku: long zarabia średni ruch, short go traci
            summary["base_avg_ret_pct"] = round((2 * long_share - 1) * base_ret, 2)
        if base_hit is not None and months[k]:
            arr = np.array(list(months[k].values()), dtype=float)
            rng = np.random.default_rng(11)
            diffs = []
            for _ in range(400):
                b = arr[rng.integers(0, len(arr), len(arr))]
                ls = b[:, 2].sum() / b[:, 0].sum()
                bh = ls * base_up + (1 - ls) * (100 - base_up)
                diffs.append(b[:, 1].sum() / b[:, 0].sum() * 100 - bh)
            lo, hi = np.percentile(diffs, [2.5, 97.5])
            summary["edge_pp"] = round(summary["hit_pct"] - base_hit, 1)
            summary["edge_ci"] = [round(float(lo), 1), round(float(hi), 1)]
        summary["split"] = {g: {"n": v[0], "hit_pct": round(v[1] / v[0] * 100, 1)} for g, v in sorted(split[k].items()) if v[0] >= 30}
        last = max((t["date"] for t in today[k]), default=None)
        summary["today"] = sum(t["date"] == last for t in today[k])
        summary["today_recent"] = len(today[k])
        summary["today_date"] = last
        if k == "gap":
            summary.pop("edge_pp", None); summary.pop("edge_ci", None); summary.pop("base_avg_ret_pct", None)
            summary["fill5_pct"] = round(s["fill5"] / s["n"] * 100, 1) if s["n"] else None
            summary["base_hit_pct"] = None
        out["concepts"].append(summary)
        out["today_window"] = TODAY_WINDOW
        files[k] = {**summary, **{x: cfg[x] for x in ("what", "rule", "where", "guides", "research", "chart")},
                    "sources": [SOURCES[x] for x in cfg["sources"]],
                    "today_items": sorted(today[k], key=lambda t: t["date"], reverse=True), "examples": items}
    return {"index": out, "files": files}
