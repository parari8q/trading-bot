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


def gappy(df: pd.DataFrame, sessions: pd.DatetimeIndex | None, window: int = 20,
          max_missing: int = 2) -> pd.Series:
    """Niepełne notowania – spółce brakuje wielu sesji rynku w ostatnich `window` sesjach.

    Np. PZU 10–12.2026: Yahoo zwrócił tylko pojedyncze dni (11.11, 12.11, 02.12, 03.12,
    09.12…), więc „5 sesji” w sygnale odbicia obejmowało kilka tygodni, a ATR i średnie
    były liczone z przypadkowych dni. `sessions` – sesje rynku (np. daty indeksu).
    Liczone tylko z przeszłości (sesje do danego dnia włącznie).
    """
    if sessions is None or len(sessions) == 0 or df.empty:
        return pd.Series(False, index=df.index)
    ref = sessions[sessions >= df.index[0]]
    if len(ref) == 0:
        return pd.Series(False, index=df.index)
    have = pd.Series(1.0, index=df.index).reindex(ref).fillna(0.0)
    missing = (1.0 - have).rolling(window, min_periods=1).sum()
    # dzień spółki spoza kalendarza rynku – bierzemy stan z ostatniej znanej sesji
    flag = (missing > max_missing).reindex(df.index.union(ref)).ffill().reindex(df.index)
    return flag.fillna(False).astype(bool)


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
