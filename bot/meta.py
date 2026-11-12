"""Model jakości sygnałów (meta-labeling, López de Prado).

Strategia daje sygnał, a model ocenia, czy ten sygnał wygląda jak te, które w przeszłości
częściej kończyły się zyskiem. Wersje z `meta_filter: true` biorą tylko sygnały z lepszej połowy.

Zasady uczciwości:
- model uczy się WYŁĄCZNIE na zakończonych transakcjach z przeszłości (walk-forward),
- w historii: dla każdego roku osobny model uczony na sygnałach sprzed tego roku (z 45-dniowym odstępem),
- na żywo: model douczany co tydzień i zapisywany w state/models/ (decyzje na niby są zamrożone w dzienniku),
- prosty model (regresja logistyczna, kilka cech, silna regularyzacja), żeby nie uczył się szumu.

Test z 12.11.2026 (2019–2026, portfel 1000 zł, walk-forward): A1 +0,4% → +4,6%, B1 +22,5% → +66,7%,
bootstrap ok. 82–84% – obiecujące, ale nierozstrzygające; dlatego tylko jako pretendenci.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from . import indicators as ind
from .data import ROOT, MarketData

log = logging.getLogger(__name__)
MODELS_DIR = ROOT / "state" / "models"
GAP_DAYS = 45          # odstęp między końcem danych uczących a okresem oceny
MIN_TRAIN = 80         # minimalna liczba zakończonych sygnałów do nauki
C_REG = 0.3            # siła regularyzacji (mniejsza = prostszy model)
FIRST_YEAR = 2016


def feature_frame(md: MarketData, strategy: str, p: dict, feats: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for sym, f in feats.items():
        df = md.prices[sym]
        m = md.market_of[sym]
        c = df["Close"]
        idx = md.index[m]["Close"].reindex(df.index).ffill()
        X = pd.DataFrame(index=df.index)
        X["mad"] = ind.mad_ratio(c) - 1
        X["dist200"] = c / ind.sma(c, 200) - 1
        X["mkt200"] = idx / ind.sma(idx, 200) - 1
        X["atrpct"] = ind.atr(df) / c
        X["vix"] = md.vix.reindex(df.index).ffill() if md.vix is not None else 20.0
        X["ret20"] = c.pct_change(20)
        if strategy == "A_reversal":
            X["z"] = f["z"]
        else:
            X["volr"] = df["Volume"] / ind.sma(df["Volume"], 20).replace(0, np.nan)
            X["brk"] = c / df["High"].rolling(int(p["lookback"])).max().shift(1) - 1
        X["symbol"], X["market"] = sym, m
        X.index.name = "date"
        rows.append(X.reset_index())
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def feature_cols(strategy: str) -> list[str]:
    base = ["mad", "dist200", "mkt200", "atrpct", "vix", "ret20"]
    return base + (["z"] if strategy == "A_reversal" else ["volr", "brk"])


def _fit(train: pd.DataFrame, cols: list[str]) -> dict:
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    sc = StandardScaler().fit(train[cols])
    lr = LogisticRegression(C=C_REG, max_iter=1000).fit(sc.transform(train[cols]), train["win"])
    model = {"cols": cols, "mean": sc.mean_.tolist(), "scale": sc.scale_.tolist(),
             "coef": lr.coef_[0].tolist(), "intercept": float(lr.intercept_[0]), "n_train": int(len(train))}
    model["threshold"] = float(np.median(predict(model, train)))
    return model


def predict(model: dict, X: pd.DataFrame) -> np.ndarray:
    x = (X[model["cols"]].to_numpy(float) - np.array(model["mean"])) / np.array(model["scale"])
    return 1 / (1 + np.exp(-(x @ np.array(model["coef"]) + model["intercept"])))


def training_set(md: MarketData, strategy: str, p: dict, costs: dict):
    from .scenarios import _features, signal_outcomes

    feats = _features(md, strategy, p)
    out = signal_outcomes(md, strategy, p, costs, feats)
    X = feature_frame(md, strategy, p, feats)
    cols = feature_cols(strategy)
    if out.empty or X.empty:
        return pd.DataFrame(), X, cols
    d = out.drop(columns=["vix"], errors="ignore").merge(X, on=["symbol", "market", "date"], how="left")
    d = d.dropna(subset=cols)
    d["win"] = (d["pnl_pct"] > 0).astype(int)
    return d, X.dropna(subset=cols), cols


def _path(strategy: str) -> Path:
    return MODELS_DIR / f"{strategy}.json"


def load_model(strategy: str) -> dict | None:
    p = _path(strategy)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def retrain(md: MarketData, strategy: str, p: dict, costs: dict) -> dict | None:
    """Douczenie na wszystkich zakończonych sygnałach (raz w tygodniu)."""
    d, _, cols = training_set(md, strategy, p, costs)
    if len(d) < MIN_TRAIN:
        return None
    model = _fit(d, cols)
    model["trained_until"] = str(md.last_date.date())
    model["win_rate_train"] = round(float(d["win"].mean()), 4)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    _path(strategy).write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    return model


def entry_mask(md: MarketData, strategy: str, p: dict, costs: dict) -> dict[str, pd.Series]:
    """Dla każdej spółki: True w dniach, w których model przepuściłby sygnał.

    Dni do daty ostatniego douczenia – modele roczne walk-forward; później – zapisany model tygodniowy.
    Brak modelu (za mało danych) = sygnał odrzucony (ostrożnie).
    """
    d, X, cols = training_set(md, strategy, p, costs)
    keep = pd.Series(False, index=pd.MultiIndex.from_frame(X[["symbol", "date"]])) if len(X) else pd.Series(dtype=bool)
    saved = load_model(strategy)
    live_from = pd.Timestamp(saved["trained_until"]) if saved else None
    years = sorted(X["date"].dt.year.unique()) if len(X) else []
    for y in years:
        if y < FIRST_YEAR:
            continue
        xs = X[X["date"].dt.year == y]
        if live_from is not None:
            xs = xs[xs["date"] <= live_from]
        if xs.empty:
            continue
        train = d[d["date"] < pd.Timestamp(y, 1, 1) - pd.Timedelta(days=GAP_DAYS)]
        if len(train) < MIN_TRAIN:
            continue
        model = _fit(train, cols)
        keep.loc[list(zip(xs["symbol"], xs["date"]))] = predict(model, xs) >= model["threshold"]
    if saved is not None:
        xs = X[X["date"] > live_from]
        if len(xs):
            keep.loc[list(zip(xs["symbol"], xs["date"]))] = predict(saved, xs) >= saved["threshold"]
    out = {}
    for sym in md.prices:
        if len(keep) and sym in keep.index.get_level_values(0):
            out[sym] = keep.xs(sym, level=0)
    return out


def score_signal(md: MarketData, strategy: str, p: dict, costs: dict, symbol: str) -> tuple[float, float] | None:
    """Ocena jednego bieżącego sygnału zapisanym modelem: (prawdopodobieństwo, próg)."""
    model = load_model(strategy)
    if model is None:
        return None
    from .scenarios import _features

    feats = _features(md, strategy, p)
    if symbol not in feats:
        return None
    X = feature_frame(md, strategy, p, {symbol: feats[symbol]}).dropna(subset=model["cols"])
    if X.empty:
        return None
    return float(predict(model, X.tail(1))[0]), float(model["threshold"])
