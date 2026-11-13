"""Definicje strategii.

Każda strategia ma:
- domyślne parametry (DEFAULTS),
- dozwolone zakresy parametrów (SPACE) – optymalizator nie może z nich wyjść,
- funkcję prepare(), która dla jednej spółki zwraca kolumny:
    entry  – sygnał wejścia na zamknięciu dnia (wejście na otwarciu następnego),
    exit   – sygnał wyjścia na zamknięciu dnia (wyjście na otwarciu następnego),
    score  – ranking, gdy sygnałów jest więcej niż wolnych miejsc,
    atr    – zmienność do wyznaczenia stopu.

Podstawy z badań (szczegóły w README):
A) Odbicie względne – krótkoterminowe odbicia są najsilniejsze, gdy spadek mierzy się
   względem rynku (Blitz i in. 2013) i dotyczą dużych, płynnych spółek (de Groot i in.).
   Przy odbiciach ciasne stopy szkodzą (Kaminski i Lo 2014) – szeroki stop + limit czasu.
C) Powrót nad średnią 20 (pomysł ze skanera repo day-trader-skill, test 12.11.2026): tylko z filtrami
   trendu i rynku; na GPW 8 lat +156% (t=3,2), na USA strata, wrażliwa na długość średniej – eksperymentalna.
B) Wybicie – bliskość 52-tygodniowego szczytu (George i Hwang 2004) i relacja średnich
   21/200 (Avramov i in. 2021) przewidują dalsze wzrosty; przy momentum stopy kroczące
   mają sens (Kaminski i Lo 2014), a filtr rynku chroni przed krachami momentum
   (Daniel i Moskowitz 2016).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from . import indicators as ind


@dataclass
class Param:
    default: float | int | bool | list
    low: float | int | None = None
    high: float | int | None = None
    step: float | int | None = None
    choices: list | None = None
    tunable: bool = True


@dataclass
class Strategy:
    name: str
    description: str
    space: dict[str, Param]
    stop_type: str  # "fixed" albo "trailing"
    defaults: dict = field(init=False)

    def __post_init__(self):
        self.defaults = {k: p.default for k, p in self.space.items()}

    def params(self, overrides: dict | None = None) -> dict:
        p = dict(self.defaults)
        p.update(overrides or {})
        return p

    def prepare(self, df: pd.DataFrame, index_df: pd.DataFrame, p: dict) -> pd.DataFrame:  # pragma: no cover
        raise NotImplementedError


def in_universe(md, symbol: str, p: dict) -> bool:
    """Czy spółka należy do zestawu danej wersji strategii (rynek + ewentualnie mWIG40 / reszta S&P 500)."""
    if md.market_of.get(symbol) not in set(p.get("markets", ["GPW", "US"])):
        return False
    seg = getattr(md, "segment_of", {}).get(symbol)
    if seg == "mWIG40":
        return bool(p.get("include_mwig40"))
    if seg == "SP500":
        return bool(p.get("include_sp500"))
    return True


def vix_ok(vix: pd.Series | None, dates: pd.Index, p: dict) -> pd.Series:
    """Filtr nerwowości rynku na podstawie VIX z dnia sygnału.

    calm_only   – wejścia tylko, gdy VIX < vix_level (spokojny rynek),
    stress_only – wejścia tylko, gdy VIX >= vix_level (nerwowy rynek; Nagel 2012:
                  odbicia są wtedy najsilniejsze).
    Brak danych VIX = filtr przepuszcza sygnały.
    """
    mode = p.get("vix_mode", "off")
    if mode == "off" or vix is None:
        return pd.Series(True, index=dates)
    v = vix.reindex(vix.index.union(dates)).ffill().reindex(dates)
    level = float(p.get("vix_level", 25))
    ok = v < level if mode == "calm_only" else v >= level
    return ok.where(v.notna(), True).astype(bool)


def _market_ok(index_df: pd.DataFrame, dates: pd.Index, length: int = 200) -> pd.Series:
    c = index_df["Close"]
    ok = (c > ind.sma(c, length)).reindex(dates).ffill()
    return ok.fillna(False).astype(bool)


class RelativeReversal(Strategy):
    def prepare(self, df, index_df, p):
        c = df["Close"]
        out = pd.DataFrame(index=df.index)
        z = ind.relative_return_z(c, index_df["Close"], int(p["lookback"]))
        trend = c > ind.sma(c, int(p["trend_len"]))
        entry = trend & (z <= -float(p["z_entry"]))
        if p["market_filter"]:
            entry &= _market_ok(index_df, df.index)
        out["entry"] = entry.fillna(False)
        out["exit"] = (c > ind.sma(c, int(p["exit_sma"]))).fillna(False)
        out["score"] = ind.mad_ratio(c)
        out["atr"] = ind.atr(df)
        out["z"] = z
        return out


class Breakout52w(Strategy):
    def prepare(self, df, index_df, p):
        c, v = df["Close"], df["Volume"]
        out = pd.DataFrame(index=df.index)
        n = int(p["lookback"])
        prior_high = df["High"].rolling(n, min_periods=n).max().shift(1)
        mad = ind.mad_ratio(c)
        vol_ok = v >= float(p["vol_mult"]) * ind.sma(v, 20)
        # Gdy brak danych o obrocie (np. 0), nie blokujemy sygnału.
        vol_ok |= ind.sma(v, 20).fillna(0) <= 0
        entry = (c > prior_high) & (mad >= float(p["mad_min"])) & vol_ok & (c > ind.sma(c, 200))
        if p["market_filter"]:
            entry &= _market_ok(index_df, df.index)
        out["entry"] = entry.fillna(False)
        out["exit"] = False
        out["score"] = mad
        out["atr"] = ind.atr(df)
        return out


class ReclaimMA(Strategy):
    def prepare(self, df, index_df, p):
        c = df["Close"]
        out = pd.DataFrame(index=df.index)
        n = int(p["ma_len"])
        ma = ind.sma(c, n)
        entry = (c.shift(1) < ma.shift(1)) & (c > ma) & (c > ind.sma(c, 200))
        if p["market_filter"]:
            entry &= _market_ok(index_df, df.index)
        out["entry"] = entry.fillna(False)
        out["exit"] = False
        out["score"] = ind.mad_ratio(c)
        out["atr"] = ind.atr(df)
        return out


STRATEGIES: dict[str, Strategy] = {
    "A_reversal": RelativeReversal(
        name="A_reversal",
        description="Odbicie w silnej spółce po spadku mocniejszym niż rynek",
        stop_type="fixed",
        space={
            "markets": Param(["GPW"], choices=[["GPW"], ["GPW", "US"]]),
            "trend_len": Param(200, 100, 250, 50),
            "lookback": Param(5, 3, 10, 1),
            "z_entry": Param(1.5, 1.0, 2.5, 0.25),
            "exit_sma": Param(5, 3, 10, 1),
            "max_days": Param(10, 5, 15, 1),
            "stop_atr": Param(3.0, 2.0, 4.0, 0.5),
            "market_filter": Param(False, choices=[False, True]),
            "vix_mode": Param("off", choices=["off", "calm_only", "stress_only"]),
            "vix_level": Param(25, 15, 35, 5),
            "meta_filter": Param(False, choices=[False, True], tunable=False),
            "include_mwig40": Param(False, choices=[False, True], tunable=False),
            "include_sp500": Param(False, choices=[False, True], tunable=False),
        },
    ),
    "B_breakout": Breakout52w(
        name="B_breakout",
        description="Wybicie do 52-tygodniowego szczytu w silnym trendzie",
        stop_type="trailing",
        space={
            "markets": Param(["GPW", "US"], choices=[["GPW", "US"], ["GPW"], ["US"]]),
            "lookback": Param(252, 126, 252, 21),
            "vol_mult": Param(1.5, 1.0, 2.5, 0.25),
            "mad_min": Param(1.05, 1.0, 1.15, 0.025),
            "stop_atr": Param(2.5, 1.5, 4.0, 0.5),
            "trail_atr": Param(3.0, 2.0, 5.0, 0.5),
            "max_days": Param(20, 10, 30, 5),
            "market_filter": Param(True, choices=[True, False]),
            "vix_mode": Param("off", choices=["off", "calm_only", "stress_only"]),
            "vix_level": Param(25, 15, 35, 5),
            "meta_filter": Param(False, choices=[False, True], tunable=False),
            "include_mwig40": Param(False, choices=[False, True], tunable=False),
            "include_sp500": Param(False, choices=[False, True], tunable=False),
        },
    ),
    "C_reclaim": ReclaimMA(
        name="C_reclaim",
        description="Powrót kursu nad średnią 20-dniową w trendzie wzrostowym (eksperymentalna)",
        stop_type="trailing",
        space={
            "markets": Param(["GPW"], choices=[["GPW"], ["GPW", "US"]]),
            "ma_len": Param(20, 10, 50, 5),
            "stop_atr": Param(2.5, 1.5, 4.0, 0.5),
            "trail_atr": Param(3.0, 2.0, 5.0, 0.5),
            "max_days": Param(20, 10, 30, 5),
            "market_filter": Param(True, choices=[True, False]),
            "vix_mode": Param("off", choices=["off", "calm_only", "stress_only"]),
            "vix_level": Param(25, 15, 35, 5),
            "meta_filter": Param(False, choices=[False], tunable=False),
            "include_mwig40": Param(False, choices=[False, True], tunable=False),
            "include_sp500": Param(False, choices=[False, True], tunable=False),
        },
    ),
}
