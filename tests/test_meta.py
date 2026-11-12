import pandas as pd

from bot import meta
from bot.data import MarketData, load_market_data
from bot.engine import Simulator
from bot.strategies import STRATEGIES


def test_model_roundtrip_and_mask(md, costs, tmp_path, monkeypatch):
    monkeypatch.setattr(meta, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(meta, "MIN_TRAIN", 20)
    p = STRATEGIES["A_reversal"].params({"markets": ["GPW", "US"], "z_entry": 1.0})
    m = meta.retrain(md, "A_reversal", p, costs)
    assert m is not None and meta.load_model("A_reversal")["n_train"] == m["n_train"]
    mask = meta.entry_mask(md, "A_reversal", p, costs)
    assert mask and all(s.dtype == bool for s in mask.values())


def test_meta_filter_only_removes_signals(md, risk, costs, tmp_path, monkeypatch):
    monkeypatch.setattr(meta, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(meta, "MIN_TRAIN", 20)
    s = STRATEGIES["A_reversal"]
    base = s.params({"markets": ["GPW", "US"], "z_entry": 1.0})
    a = Simulator(md, s, base, risk, costs)
    b = Simulator(md, s, dict(base, meta_filter=True), risk, costs)
    for sym in a.features:
        assert not (b.features[sym]["entry"] & ~a.features[sym]["entry"]).any()


def test_walk_forward_uses_only_past(md, costs, monkeypatch):
    """Model dla roku Y nie może widzieć sygnałów z roku Y ani z 45 dni przed nim."""
    seen = []
    orig = meta._fit

    def spy(train, cols):
        seen.append(train["date"].max())
        return orig(train, cols)

    monkeypatch.setattr(meta, "_fit", spy)
    monkeypatch.setattr(meta, "MIN_TRAIN", 20)
    monkeypatch.setattr(meta, "load_model", lambda s: None)
    p = STRATEGIES["A_reversal"].params({"markets": ["GPW", "US"], "z_entry": 1.0})
    meta.entry_mask(md, "A_reversal", p, costs)
    assert seen
    for mx in seen:
        # najpóźniejszy sygnał uczący jest co najmniej 45 dni przed początkiem ocenianego roku
        assert (pd.Timestamp(mx.year + 1, 1, 1) - mx).days >= meta.GAP_DAYS
