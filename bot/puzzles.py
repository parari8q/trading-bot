"""Zadania z wykresów („jak szachowe”): wykres do momentu decyzji, użytkownik wybiera long albo short.

Zadania powstają z historycznych notowań (`data/prices`). Szukamy dni, w których wystąpił jeden
z opisanych w literaturze układów (np. wybicie na roczny szczyt z dużym obrotem). Zasada odpowiedzi:
od zamknięcia w dniu decyzji wyznaczamy dwie linie w tej samej odległości (`CLEAR_MOVE_ATR` × ATR) –
górną i dolną. Long wygrywa, jeśli w ciągu `HORIZON` sesji cena najpierw dotknie górnej, short – jeśli
najpierw dolnej (jak cel i stop loss). Dni, w których jedna świeca dotknęła obu linii, oraz przypadki
bez dotknięcia pomijamy – wtedy nie da się uczciwie powiedzieć, kto miał rację. Większość zadań to przypadki, w których układ
zadziałał wyraźnie, ale celowo dokładamy też „pułapki” (układ zawiódł) – żeby nie uczyć, że wykres
daje pewność. Dla każdego układu liczymy też, jak często działał we wszystkich naszych danych.

Do wykrycia układu używamy wyłącznie danych do dnia decyzji włącznie (test w tests/test_puzzles.py).
"""
from __future__ import annotations

import random

import numpy as np
import pandas as pd

from . import indicators as ind

HORIZON = 10           # ile sesji po decyzji liczy się do odpowiedzi
BEFORE = 330           # ile świec przed decyzją trafia do zadania (200 na średnią + ~130 widocznych)
AFTER = 20             # ile świec pokazujemy po odpowiedzi
CLEAR_MOVE_ATR = 2.0   # odległość linii celu/stopu od zamknięcia w dniu decyzji (× ATR)
PER_SETUP = 22         # zadań na układ (w tym pułapki)
TRAP_SHARE = 0.25

SOURCES = {
    "george_hwang": "George i Hwang (2004), „The 52-Week High and Momentum Investing”, Journal of Finance",
    "gkm": "Gervais, Kaniel i Mingelgrin (2001), „The High-Volume Return Premium”, Journal of Finance",
    "blr": "Brock, Lakonishok i LeBaron (1992), „Simple Technical Trading Rules and the Stochastic Properties "
           "of Stock Returns”, Journal of Finance",
    "stw": "Sullivan, Timmermann i White (1999), Journal of Finance – po uwzględnieniu „przeszukiwania danych” "
           "przewaga prostych reguł z średnimi po 1986 r. w dużej mierze znika",
    "tsmom": "Moskowitz, Ooi i Pedersen (2012), „Time Series Momentum”, Journal of Financial Economics",
    "jegadeesh": "Jegadeesh (1990), Journal of Finance; Lehmann (1990), Quarterly Journal of Economics – "
                 "krótkoterminowe odwrócenie (przegrani tygodnia/miesiąca odbijają)",
    "nagel": "Nagel (2012), „Evaporating Liquidity”, Review of Financial Studies – odbicia są silniejsze, "
             "gdy rynek jest nerwowy",
    "faber": "Faber (2007), „A Quantitative Approach to Tactical Asset Allocation” – cena pod średnią "
             "długoterminową to sygnał do ograniczania ryzyka",
    "chan": "Chan (2003), „Stock Price Reaction to News and No-News”, Journal of Financial Economics – "
            "po złych wiadomościach spadki często trwają dalej",
    "pead": "Bernard i Thomas (1989), Journal of Accounting Research – dryf po zaskakujących wynikach",
    "lmw": "Lo, Mamaysky i Wang (2000), „Foundations of Technical Analysis”, Journal of Finance – część "
           "formacji wykresowych niesie dodatkową informację, ale efekty są niewielkie",
    "murphy": "J. Murphy, „Analiza techniczna rynków finansowych” – klasyczny podręcznik (trend, średnie, wolumen)",
    "bulkowski": "T. Bulkowski, „Encyclopedia of Chart Patterns” – statystyki formacji na tysiącach wykresów",
    "wilder": "J. W. Wilder (1978) – twórca RSI; poziomy 30/70 jako wyprzedanie/wykupienie",
}

# Opis układów: co widać, co mówią poradniki, co mówią badania.
SETUPS = {
    "breakout_52w": {
        "name": "Wybicie na roczny szczyt z dużym obrotem", "dir": "long",
        "look": "Kurs zamyka się powyżej najwyższej ceny z ostatniego roku, a obrót jest wyraźnie większy niż zwykle.",
        "guides": "Poradniki (Murphy, Bulkowski) uczą, że wybicie z dużym wolumenem jest „potwierdzone”: kupujących "
                  "jest więcej niż sprzedających na poziomie, który wcześniej był sufitem. Stary szczyt często staje "
                  "się potem wsparciem.",
        "research": "Spółki blisko rocznego szczytu statystycznie radzą sobie lepiej niż reszta – inwestorzy "
                    "„kotwiczą” się na starym szczycie i boją kupować drożej, więc dobre wiadomości wchodzą w cenę "
                    "z opóźnieniem. Nietypowo duży obrót też zapowiada wzrosty w kolejnych tygodniach "
                    "(spółka zyskuje uwagę inwestorów).",
        "sources": ["george_hwang", "gkm", "bulkowski"],
    },
    "pullback_uptrend": {
        "name": "Korekta w trendzie wzrostowym do średniej 50", "dir": "long",
        "look": "Długi trend jest wzrostowy (kurs i średnia 50 nad średnią 200), a kurs właśnie cofnął się do "
                "okolic średniej 50 i RSI spadło, czyli krótko było słabiej.",
        "guides": "Klasyczna zasada „kupuj korekty w trendzie”: średnia 50 dni często działa jak wsparcie, "
                  "a wejście przy niej daje blisko położony punkt na stop loss.",
        "research": "Trend z ostatnich miesięcy ma skłonność do trwania (momentum szeregów czasowych), a krótkie, "
                    "kilkudniowe spadki częściej się odrabiają, niż pogłębiają (krótkoterminowe odwrócenie). "
                    "Ten układ łączy oba zjawiska. Proste reguły ze średnimi działały w starych danych, ale ich "
                    "przewaga po kosztach jest dziś niewielka – dlatego potrzebny jest stop loss.",
        "sources": ["tsmom", "jegadeesh", "blr", "stw", "murphy"],
    },
    "oversold_bounce": {
        "name": "Wyprzedanie silnej spółki", "dir": "long",
        "look": "Spółka jest w długim trendzie wzrostowym (nad średnią 200), ale w kilka dni mocno spadła: "
                "RSI(14) poniżej 30.",
        "guides": "RSI poniżej 30 poradniki nazywają „wyprzedaniem”. Samo w sobie nie jest sygnałem kupna, ale "
                  "w spółce w trendzie wzrostowym często oznacza przesadną, krótką panikę.",
        "research": "Krótkoterminowe odwrócenie to jedno z lepiej udokumentowanych zjawisk: akcje, które mocno "
                    "spadły w ostatnim tygodniu, częściej odbijają w kolejnym. Efekt jest silniejszy, gdy rynek "
                    "jest nerwowy, bo wtedy sprzedający płacą „premię” za szybkie wyjście.",
        "sources": ["jegadeesh", "nagel", "wilder"],
    },
    "breakdown_ma200": {
        "name": "Przebicie średniej 200 w dół", "dir": "short",
        "look": "Kurs przez długi czas był nad średnią 200, a teraz zamyka się pod nią, średnia 50 opada i obrót "
                "jest większy niż zwykle.",
        "guides": "Średnia 200 dni to najczęściej obserwowana linia trendu. Jej przebicie z dużym wolumenem "
                  "poradniki traktują jako możliwy koniec trendu wzrostowego – wielu inwestorów ma tam stop lossy.",
        "research": "Strategie „bądź w akcjach tylko nad średnią długoterminową” historycznie omijały najgorsze "
                    "fragmenty bess. Uwaga: pojedyncze przebicie często okazuje się fałszywe, a przewaga takich "
                    "reguł w nowszych danych jest mniejsza.",
        "sources": ["faber", "blr", "stw", "murphy"],
    },
    "downtrend_rally_fail": {
        "name": "Odbicie w trendzie spadkowym gaśnie pod średnią 50", "dir": "short",
        "look": "Długi trend jest spadkowy (kurs i średnia 50 pod średnią 200). Kurs podszedł pod średnią 50 "
                "i dziś zawraca w dół.",
        "guides": "Lustrzane odbicie „kupuj korekty”: w trendzie spadkowym średnia 50 bywa oporem, a odbicia "
                  "do niej są okazją do sprzedaży.",
        "research": "Momentum działa w obie strony – słabe spółki z ostatnich miesięcy częściej dalej tracą. "
                    "Uwaga: w okresach gwałtownego odbicia całego rynku (np. po krachu) gra na spadki słabych "
                    "spółek potrafi boleśnie zawieść.",
        "sources": ["tsmom", "lmw", "murphy"],
    },
    "gap_down_volume": {
        "name": "Luka spadkowa z ogromnym obrotem", "dir": "short",
        "look": "Sesja otwiera się wyraźnie niżej niż wczoraj (luka), kurs nie odrabia spadku i zamyka się blisko "
                "dna dnia, a obrót jest kilka razy większy niż zwykle.",
        "guides": "Taką lukę poradniki nazywają „luką ucieczki” albo „wybicia”: duża grupa inwestorów zmienia "
                  "zdanie o spółce jednocześnie, zwykle po ważnej informacji. Zamknięcie przy dnie dnia znaczy, "
                  "że kupujący się nie pojawili.",
        "research": "Po złych wiadomościach (np. wynikach poniżej oczekiwań) kurs często spada dalej przez kolejne "
                    "dni i tygodnie – rynek nie przetrawia ich od razu. Za to duże spadki bez wiadomości częściej "
                    "się odwracają, więc liczy się, czy za luką stoi konkretna informacja.",
        "sources": ["chan", "pead", "bulkowski"],
    },
}


def _features(df: pd.DataFrame) -> pd.DataFrame:
    c, v = df["Close"], df["Volume"]
    f = pd.DataFrame(index=df.index)
    f["close"] = c
    f["ma50"] = ind.sma(c, 50)
    f["ma200"] = ind.sma(c, 200)
    f["atr"] = ind.atr(df, 14)
    f["rsi"] = ind.rsi(c, 14)
    f["vol_ratio"] = v / v.rolling(20, min_periods=20).mean().shift(1)
    f["hi250"] = df["High"].rolling(250, min_periods=250).max().shift(1)
    f["gap_pct"] = (df["Open"] / c.shift(1) - 1) * 100
    rng = (df["High"] - df["Low"]).replace(0, np.nan)
    f["close_pos"] = (c - df["Low"]) / rng
    f["ret5"] = c.pct_change(5) * 100
    f["max20_dist"] = (c.rolling(20).max() / f["ma50"] - 1) * 100
    f["above200_40"] = (c > f["ma200"]).astype(float).rolling(40).mean().shift(1)
    f["ma50_slope"] = f["ma50"] / f["ma50"].shift(10) - 1
    return f


def detect(df: pd.DataFrame) -> dict[str, pd.Series]:
    """Dla każdego układu – seria bool (czy układ wystąpił w dniu t). Używa tylko danych do t włącznie."""
    f = _features(df)
    c = f["close"]
    up = (c > f["ma200"]) & (f["ma50"] > f["ma200"])
    down = (c < f["ma200"]) & (f["ma50"] < f["ma200"])
    return {
        "breakout_52w": (c > f["hi250"]) & (f["vol_ratio"] > 1.5),
        "pullback_uptrend": up & (f["ma50_slope"] > 0) & ((c / f["ma50"] - 1).abs() < 0.02)
                            & (f["max20_dist"] > 5) & (f["rsi"] < 45),
        "oversold_bounce": (c > f["ma200"]) & (f["rsi"] < 30),
        "breakdown_ma200": (c < f["ma200"]) & (f["above200_40"] > 0.95) & (f["ma50_slope"] < 0)
                           & (f["vol_ratio"] > 1.3),
        "downtrend_rally_fail": down & (f["ma50_slope"] < 0) & ((c / f["ma50"] - 1).abs() < 0.02)
                                & (f["rsi"].between(45, 62)) & (c < c.shift(1)) & (c.shift(1) >= c.shift(2)),
        "gap_down_volume": (f["gap_pct"] < -4) & (f["close_pos"] < 0.3) & (f["vol_ratio"] > 2.5)
                           & (c < c.shift(1)),
    }


def _fmt(x: float, nd: int = 2) -> str:
    return f"{x:,.{nd}f}".replace(",", " ").replace(".", ",")


def _facts(setup: str, f: pd.Series) -> list[str]:
    """Konkretne liczby z dnia decyzji – „co można było wyczytać z wykresu”."""
    out = []
    c = f["close"]
    if setup == "breakout_52w":
        out.append(f"Zamknięcie {_fmt(c)} wobec rocznego szczytu {_fmt(f['hi250'])} – nowy szczyt roku.")
        out.append(f"Obrót {_fmt(f['vol_ratio'], 1)}× większy niż średnio w ostatnich 20 sesjach.")
    if setup in ("pullback_uptrend", "downtrend_rally_fail"):
        out.append(f"Kurs {_fmt((c / f['ma50'] - 1) * 100, 1)}% od średniej 50 ({_fmt(f['ma50'])}).")
    if setup in ("pullback_uptrend", "oversold_bounce", "downtrend_rally_fail"):
        out.append(f"RSI(14) = {_fmt(f['rsi'], 0)}.")
    if setup in ("pullback_uptrend", "oversold_bounce", "breakdown_ma200", "downtrend_rally_fail"):
        rel = (c / f["ma200"] - 1) * 100
        out.append(f"Kurs {'nad' if rel >= 0 else 'pod'} średnią 200 ({_fmt(abs(rel), 1)}%), średnia 50 "
                   f"{'rośnie' if f['ma50_slope'] > 0 else 'opada'}.")
    if setup == "oversold_bounce":
        out.append(f"Zmiana w 5 sesji: {_fmt(f['ret5'], 1)}%.")
    if setup == "breakdown_ma200":
        out.append(f"Przez poprzednie 40 sesji kurs był nad średnią 200 w {_fmt(f['above200_40'] * 100, 0)}% dni; "
                   f"obrót {_fmt(f['vol_ratio'], 1)}× średniej.")
    if setup == "gap_down_volume":
        out.append(f"Luka na otwarciu {_fmt(f['gap_pct'], 1)}%, zamknięcie w dolnych {_fmt(f['close_pos'] * 100, 0)}% "
                   f"zakresu dnia, obrót {_fmt(f['vol_ratio'], 1)}× średniej.")
    out.append(f"Typowy dzienny ruch (ATR) to {_fmt(f['atr'] / c * 100, 1)}% ceny.")
    return out


def first_touch(df: pd.DataFrame, atr: pd.Series, mult: float = CLEAR_MOVE_ATR,
                horizon: int = HORIZON) -> tuple[np.ndarray, np.ndarray]:
    """Dla każdego dnia: która linia (zamknięcie ± mult×ATR) zostanie dotknięta pierwsza w ciągu `horizon` sesji.

    Zwraca (wynik, dzień): wynik +1 = najpierw górna, −1 = najpierw dolna, 2 = obie tego samego dnia
    (nie wiadomo, która pierwsza), 0 = żadna; dzień = numer sesji po decyzji (1…horizon) albo 0.
    """
    c = df["Close"].to_numpy(float)
    lvl = (atr.to_numpy(float) * mult)
    up, dn = c + lvl, c - lvl
    hi, lo = df["High"].to_numpy(float), df["Low"].to_numpy(float)
    n = len(c)
    res = np.zeros(n, dtype=int)
    day = np.zeros(n, dtype=int)
    for k in range(1, horizon + 1):
        hk = np.full(n, np.nan); lk = np.full(n, np.nan)
        hk[: n - k] = hi[k:]; lk[: n - k] = lo[k:]
        open_ = (res == 0) & np.isfinite(hk) & np.isfinite(lvl)
        hu = open_ & (hk >= up)
        hd = open_ & (lk <= dn)
        res[hu & hd] = 2
        res[hu & ~hd] = 1
        res[hd & ~hu] = -1
        day[(hu | hd)] = k
    return res, day


def build(prices: dict[str, pd.DataFrame], names: dict[str, str], markets: dict[str, str],
          seed: int = 7) -> tuple[list[dict], dict]:
    """Zwraca (zadania, statystyki układów). Deterministycznie dla danego `seed` i danych."""
    rng = random.Random(seed)
    stats = {k: {"n": 0, "hit": 0, "ret_sum": 0.0} for k in SETUPS}
    base = {"n": 0, "up": 0, "ret_sum": 0.0}
    cands = {k: {"clear": [], "trap": []} for k in SETUPS}
    for sym, df in sorted(prices.items()):
        if len(df) < BEFORE + AFTER + 10:
            continue
        df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
        f = _features(df)
        fwd = (df["Close"].shift(-HORIZON) / df["Close"] - 1) * 100
        touch, _ = first_touch(df, f["atr"])
        decided = pd.Series(np.isin(touch, (1, -1)), index=df.index)
        valid = fwd.notna() & f["ma200"].notna()
        vd = valid & decided
        base["n"] += int(vd.sum())
        base["up"] += int((touch[vd.to_numpy()] == 1).sum())
        base["ret_sum"] += float(fwd[valid].sum())
        base["n_ret"] = base.get("n_ret", 0) + int(valid.sum())
        for k, mask in detect(df).items():
            m = mask.fillna(False) & valid
            sign = 1 if SETUPS[k]["dir"] == "long" else -1
            md = (m & decided).to_numpy()
            stats[k]["n"] += int(m.sum())
            stats[k]["n_dec"] = stats[k].get("n_dec", 0) + int(md.sum())
            stats[k]["hit"] += int((touch[md] == sign).sum())
            stats[k]["ret_sum"] += float((fwd[m] * sign).sum())
            for i in np.flatnonzero(md):
                if i < BEFORE or i + AFTER >= len(df):
                    continue
                cands[k]["clear" if touch[i] == sign else "trap"].append((sym, i))
    puzzles = []
    for k in SETUPS:
        n_trap = round(PER_SETUP * TRAP_SHARE)
        chosen = []
        for kind, n in (("clear", PER_SETUP - n_trap), ("trap", n_trap)):
            pool = cands[k][kind][:]
            rng.shuffle(pool)
            taken = 0
            for sym, i in pool:
                if taken >= n:
                    break
                d = prices[sym].index[i]
                if any(s == sym and abs((prices[s].index[j] - d).days) < 60 for s, j, _ in chosen):
                    continue
                chosen.append((sym, i, kind))
                taken += 1
        for sym, i, kind in chosen:
            puzzles.append(_puzzle(k, sym, i, kind, prices[sym], names.get(sym, sym), markets.get(sym, "")))
    rng.shuffle(puzzles)
    for n, p in enumerate(puzzles, 1):
        p["id"] = n
    out_stats = {}
    for k, s in stats.items():
        nd = s.get("n_dec", 0)
        out_stats[k] = {"n": s["n"], "n_decided": nd, "hit_pct": round(s["hit"] / nd * 100, 1) if nd else None,
                        "avg_ret_pct": round(s["ret_sum"] / s["n"], 2) if s["n"] else None}
    base_up = round(base["up"] / base["n"] * 100, 1) if base["n"] else None
    base_ret = round(base["ret_sum"] / base["n_ret"], 2) if base.get("n_ret") else None
    return puzzles, {"setups": out_stats, "base_up_pct": base_up, "base_ret_pct": base_ret, "horizon": HORIZON,
                     "atr_mult": CLEAR_MOVE_ATR}


def _puzzle(setup: str, sym: str, i: int, kind: str, df: pd.DataFrame, name: str, market: str) -> dict:
    df = df[["Open", "High", "Low", "Close", "Volume"]]
    f = _features(df).iloc[i]
    seg = df.iloc[i - BEFORE + 1: i + AFTER + 1]
    bars = [[round(float(r.Open), 4), round(float(r.High), 4), round(float(r.Low), 4), round(float(r.Close), 4),
             int(r.Volume) if r.Volume == r.Volume else 0] for r in seg.itertuples()]
    c0 = float(df["Close"].iloc[i])
    c1 = float(df["Close"].iloc[i + HORIZON])
    ret = (c1 / c0 - 1) * 100
    path = df["Close"].iloc[i + 1: i + HORIZON + 1] / c0 - 1
    atr = float(f["atr"])
    lvl = atr * CLEAR_MOVE_ATR
    touch, day = first_touch(df.iloc[i: i + HORIZON + 1], pd.Series(atr, index=df.index[i: i + HORIZON + 1]))
    res, k = int(touch[0]), int(day[0])
    answer = "long" if res == 1 else "short"
    # jak daleko cena poszła w drugą stronę, zanim padło rozstrzygnięcie (sesje 1…k)
    win = df.iloc[i + 1: i + k + 1]
    if answer == "long":
        j = int(np.argmin(win["Low"].to_numpy())); against = float(win["Low"].iloc[j])
    else:
        j = int(np.argmax(win["High"].to_numpy())); against = float(win["High"].iloc[j])
    return {
        "setup": setup, "kind": kind, "symbol": sym, "name": name, "market": market,
        "date": f"{df.index[i]:%Y-%m-%d}", "end": f"{df.index[i + HORIZON]:%Y-%m-%d}",
        "dates": [f"{d:%Y-%m-%d}" for d in seg.index],
        "decision": BEFORE - 1, "bars": bars,
        "answer": answer,
        "rule": {"up": round(c0 + lvl, 4), "down": round(c0 - lvl, 4), "close": round(c0, 4),
                 "level_pct": round(lvl / c0 * 100, 2), "atr_mult": CLEAR_MOVE_ATR},
        "hit_day": k, "hit_date": f"{df.index[i + k]:%Y-%m-%d}",
        "against_pct": round((against / c0 - 1) * 100, 2), "against_date": f"{win.index[j]:%Y-%m-%d}",
        "against_share": round(abs(against - c0) / lvl, 2),
        "ret_pct": round(ret, 2), "best_pct": round(float(path.max()) * 100, 2),
        "worst_pct": round(float(path.min()) * 100, 2),
        "facts": _facts(setup, f),
    }


def export_files(prices, names, markets) -> tuple[dict, list[dict]]:
    puzzles, stats = build(prices, names, markets)
    index = {"horizon": HORIZON, "atr_mult": CLEAR_MOVE_ATR, "base_up_pct": stats["base_up_pct"], "base_ret_pct": stats["base_ret_pct"],
             "trap_share": TRAP_SHARE, "sources": SOURCES,
             "setups": {k: {**{kk: v for kk, v in s.items() if kk != "sources"},
                            "sources": [SOURCES[x] for x in s["sources"]], **stats["setups"][k]}
                        for k, s in SETUPS.items()},
             "puzzles": [{"id": p["id"], "key": f"{p['symbol']}@{p['date']}", "setup": p["setup"]} for p in puzzles]}
    return index, puzzles
