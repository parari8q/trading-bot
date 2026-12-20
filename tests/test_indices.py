import pandas as pd

from bot import indices as IX


def _s(n, start="2024-01-01", jump=None):
    idx = pd.bdate_range(start, periods=n)
    c = pd.Series(100.0, index=idx)
    if jump is not None:
        c.iloc[jump:] *= 500
    return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 0.0})


def test_valid_rejects_bad_series():
    good = _s(300)
    now = good.index[-1] + pd.Timedelta(days=1)
    assert IX.valid(good, now)
    assert not IX.valid(_s(1), now)                      # jedna sesja (jak WIG.WA z Yahoo)
    assert not IX.valid(_s(300, jump=200), now)          # sklejone różne serie
    assert not IX.valid(good, now + pd.Timedelta(days=30))  # nieaktualne


def test_polish_indices_from_stooq():
    for k in ("WIG20", "MWIG40", "WIG"):
        assert IX.INDICES[k][1] is None and IX.INDICES[k][3]
    assert IX.INTRADAY["WIG20"] == "WIG20.WA" and "WIG" not in IX.INTRADAY


def test_export_writes_no_nan(tmp_path):
    from bot.export import _write
    import json, numpy as np
    _write(tmp_path / "x.json", {"a": float("nan"), "b": [1.0, np.float64("inf")], "c": {"d": 2.5}})
    assert json.loads((tmp_path / "x.json").read_text()) == {"a": None, "b": [1.0, None], "c": {"d": 2.5}}


def test_proxy_named_and_used(monkeypatch):
    good = _s(300, start="2025-01-01")
    monkeypatch.setattr(IX, "read", lambda iid: None)
    monkeypatch.setattr(IX, "fetch_stooq", lambda s: None)
    monkeypatch.setattr(IX, "fetch_yahoo", lambda s, start: good if s in ("ETFBW20TR.WA", "^NDX") else None)
    monkeypatch.setattr(IX, "valid", lambda df, now=None, iid=None: df is not None and len(df) >= 250)
    out = IX.update(save=False)
    assert set(out) == {"NDX", "WIG20"}
    assert IX.name_of("WIG20", out["WIG20"]).startswith("WIG20 · ETF") and IX.name_of("NDX", out["NDX"]) == "Nasdaq 100"


def test_ipo_short_history_ok():
    assert {"ANT", "SPCX"} <= set(IX.IPO) and IX.INTRADAY["ANT"] == "ANT"
    df = _s(20)
    now = df.index[-1] + pd.Timedelta(days=1)
    assert IX.valid(df, now, "ANT") and not IX.valid(df, now, "NDX")


def test_extra_stocks_listed():
    assert IX.segment("SAP.DE") == "DAX" and IX.segment("ASML") == "NDX" and IX.segment("NDX") == "INDEX"
    assert len([k for k in IX.SEGMENT if IX.SEGMENT[k] == "DAX"]) == 40
    assert "MRK.DE" in IX.INDICES and "MRK" not in IX.INDICES      # Merck KGaA ≠ Merck & Co
    df = _s(300, jump=200)                                            # skok ×500 nadal odrzucony także dla spółek
    assert not IX.valid(df, df.index[-1], "ASML")
