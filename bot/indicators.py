"""Wskaźniki techniczne (wektorowo, pandas)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - prev).abs(), (df["Low"] - prev).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def rsi(s: pd.Series, n: int = 2) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    down = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / down.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


def mad_ratio(close: pd.Series, short: int = 21, long: int = 200) -> pd.Series:
    """Relacja średniej krótkiej do długiej (Avramov, Kaplanski, Subrahmanyam)."""
    return sma(close, short) / sma(close, long)


def relative_return_z(close: pd.Series, index_close: pd.Series, n: int, vol_window: int = 60) -> pd.Series:
    """Zwrot akcji względem indeksu z n dni, wystandaryzowany zmiennością akcji.

    Ujemne wartości = akcja spadła mocniej niż rynek (kandydat do odbicia).
    """
    idx = index_close.reindex(close.index).ffill()
    rel = close.pct_change(n) - idx.pct_change(n)
    vol = close.pct_change().rolling(vol_window, min_periods=vol_window // 2).std()
    return rel / (vol * np.sqrt(n))


def pinned(df: pd.DataFrame, short: int = 20, long: int = 250, ratio: float = 0.3,
           release: float = 0.5) -> pd.Series:
    """Kurs „zamrożony” – zmienność nienaturalnie niska względem historii spółki.

    Typowo: trwa wezwanie/przejęcie po stałej cenie (np. Żabka 2026 – wezwanie po 32 zł)
    albo obrót jest zawieszony. Takie spółki nie zachowują się jak normalny rynek – pomijamy je.

    Histereza: spółka staje się „zamrożona”, gdy średni dzienny zakres z `short` sesji spada
    poniżej `ratio` × typowego, a przestaje nią być dopiero, gdy wróci do `release` × typowego.
    Bez tego jedna sesja z większym ruchem (Żabka 03.12.2026: +2,2% po wezwaniu, przed
    przymusowym wykupem) zdejmowała filtr i dawała fikcyjny sygnał. Liczone tylko z przeszłości.
    """
    rng = (df["High"] - df["Low"]) / df["Close"]
    now = rng.rolling(short, min_periods=short).mean()
    usual = rng.rolling(long, min_periods=short * 3).median()
    q = now / usual
    state = pd.Series(np.where(q < ratio, 1.0, np.where((q >= release) | q.isna(), 0.0, np.nan)),
                      index=df.index)
    return state.ffill().fillna(0.0).astype(bool)
