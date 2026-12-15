"""Eksport dla aplikacji: pliki JSON powstają, nie zmieniają stanu bota, a wyjaśnienia sygnałów mają sens."""
import json

import numpy as np
import pandas as pd

from bot import export
from bot.strategies import STRATEGIES


def _df(n=400, seed=1):
    rng = np.random.default_rng(seed)
    close = 100 * np.cumprod(1 + rng.normal(0.001, 0.015, n))
    idx = pd.bdate_range("2023-01-02", periods=n)
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close,
                         "Volume": rng.integers(1000, 5000, n).astype(float)}, index=idx)


def test_explain_every_strategy_gives_text_for_each_entry():
    df, index_df = _df(), _df(seed=2)
    for name, st in STRATEGIES.items():
        p = st.params()
        prep = st.prepare(df, index_df, p)
        hits = np.flatnonzero(prep["entry"].to_numpy())
        for i in hits[:5]:
            txt = export.explain(name, p, df, index_df, int(i), "zł")
            assert len(txt) > 30 and "nan" not in txt.lower()


def test_export_writes_files_without_touching_state(tmp_path):
    state_before = {p: p.read_bytes() for p in (export.STATE).rglob("*") if p.is_file()}
    res = export.export(tmp_path)
    assert res["variants"] > 0
    for name in ("meta.json", "variants.json", "signals.json", "symbols.json", "history.json"):
        json.loads((tmp_path / name).read_text(encoding="utf-8"))
    syms = json.loads((tmp_path / "symbols.json").read_text(encoding="utf-8"))
    if syms:
        f = json.loads((tmp_path / "symbols" / f"{syms[0]['symbol']}.json").read_text(encoding="utf-8"))
        assert f["bars"] and len(f["bars"][0]) == 6
    state_after = {p: p.read_bytes() for p in (export.STATE).rglob("*") if p.is_file()}
    assert state_before == state_after
