import pandas as pd

from bot import data
from conftest import make_series


def test_short_cached_history_triggers_full_refetch(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "PRICES_DIR", tmp_path)
    inst = data.Instrument("INDEX_GPW", "GPW", ["BAD", "GOOD"], "wig20", "index")
    one_row = make_series(1, 1)
    data.save_cached(inst.key, one_row)
    full = make_series(600, 2)
    calls = []

    def fake_yahoo(sym, start):
        calls.append((sym, start))
        return one_row if sym == "BAD" else full

    monkeypatch.setattr(data, "fetch_yahoo", fake_yahoo)
    monkeypatch.setattr(data, "fetch_stooq", lambda s: None)
    out = data.update_instrument(inst)
    assert len(out) == 600
    assert all(start is None for _, start in calls)  # pełne pobranie, nie dociąganie
    assert len(data.read_cached(inst.key)) == 600


def test_holiday_flat_bars_removed():
    df = make_series(10, 3)
    d = df.index[4]
    df.loc[d, ["Open", "High", "Low", "Close"]] = 50.0
    df.loc[d, "Volume"] = 0.0
    out = data._normalize(df)
    assert d not in out.index and len(out) == 9
