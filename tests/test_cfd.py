"""Laboratorium CFD: symulacja świeca po świecy, bez zaglądania w przyszłość, koszty liczone."""
import numpy as np
import pandas as pd

from bot import cfd as C


def _bars(days=25, seed=5, start="2026-10-01"):
    rng = np.random.default_rng(seed)
    frames, px = [], 20000.0
    for d in pd.bdate_range(start, periods=days):
        t = pd.date_range(d + pd.Timedelta(hours=9, minutes=30), periods=78, freq="5min", tz=C.TZ)
        px *= 1 + rng.normal(0, 0.004)            # luka nocna
        ret = rng.normal(0, 0.0012, 78)
        close = px * np.exp(np.cumsum(ret))
        open_ = np.r_[px, close[:-1]]
        hi = np.maximum(open_, close) * (1 + rng.uniform(0, 0.0008, 78))
        lo = np.minimum(open_, close) * (1 - rng.uniform(0, 0.0008, 78))
        frames.append(pd.DataFrame({"Open": open_, "High": hi, "Low": lo, "Close": close}, index=t.tz_convert("UTC")))
        px = close[-1]
    return pd.concat(frames)


def test_history_runs_and_costs():
    rows, today = C.run_history(_bars())
    assert rows and today["complete"]
    strategies = {r["strategy"] for r in rows}
    assert {"orb5", "orb30", "mom"} <= strategies
    for r in rows:
        gross = r["dir"] * (r["exit"] - r["entry"])
        assert (r["pnl"] > 0) <= (gross > 0)        # koszty: zysk netto tylko przy zysku brutto


def test_no_lookahead_intraday():
    df = _bars(days=22)
    days = C.split_days(df)
    full_rows, _ = C.run_history(df)
    last_date = f"{days[-1][0]:%Y-%m-%d}"
    full_last = [r for r in full_rows if r["date"] == last_date]
    for k in (20, 40, 60):
        cut = pd.concat([d for _, d in days[:-1]] + [days[-1][1].iloc[:k]])
        rows, today = C.run_history(cut)
        assert not today["complete"]
        cut_t = days[-1][1].index[k - 1]
        part = [r for r in rows if r["date"] == last_date]
        # każde zagranie zamknięte przed ucięciem jest identyczne jak na pełnych danych
        for r in part:
            same = [f for f in full_last if f["strategy"] == r["strategy"] and f["entry_time"] == r["entry_time"]]
            assert same and same[0]["exit"] == r["exit"] and same[0]["r"] == r["r"], (k, r)


def test_ledger_only_complete_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "ARCHIVE", tmp_path / "a.csv")
    monkeypatch.setattr(C, "LEDGER", tmp_path / "l.csv")
    df = _bars(days=20)
    C.archive_and_ledger(fresh=df)
    led = pd.read_csv(tmp_path / "l.csv")
    assert led["date"].nunique() == 1                       # start: tylko ostatnia pełna sesja
    more = _bars(days=22)
    C.archive_and_ledger(fresh=more)
    led2 = pd.read_csv(tmp_path / "l.csv")
    assert led2["date"].nunique() == 3 and led2.iloc[: len(led)].reset_index(drop=True).equals(led)
    out = C.export(fresh=more.iloc[:0], now=pd.Timestamp("2026-11-02 15:00", tz="UTC"), markets=("US100",))
    m = out["markets"][0]
    assert m["live_start"] == led["date"].min() and len(m["strategies"]) == len(C.STRATEGIES)
    assert m["session_bars"] == 78 and "{" not in m["strategies"][0]["rule"]
    rep = m["_replay"]
    assert rep["sessions"] and all(len(x["bars"]) == 78 and x["prev_close"] for x in rep["sessions"])
    assert all(b["exit_t"] >= b["entry_t"] for x in rep["sessions"] for b in x["bots"])
    assert m["_sessions"] == [] or all(x["date"] >= C.SESSIONS_FROM for x in m["_sessions"])
    r = m["rhythm"]
    assert r and len(r["blocks"]) == 13 and abs(sum(b["share_pct"] for b in r["blocks"]) - 100) < 1
    assert r["blocks"][0]["from"] in ("15:30", "14:30") and 0 <= r["first_hour_holds_pct"] <= 100


def test_other_markets_use_own_files_and_hours(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "ARCHIVE", tmp_path / "NDX_5m.csv")
    monkeypatch.setattr(C, "LEDGER", tmp_path / "ledger.csv")
    with C.use("W20"):
        assert C._archive_path().name == "WIG20_5m.csv" and C._ledger_path().name == "W20_ledger.csv"
        # sesja GPW 9:00–16:50: 94 świece 5-min
        rng = np.random.default_rng(1)
        frames, px = [], 2500.0
        for d in pd.bdate_range("2026-10-01", periods=20):
            t = pd.date_range(d + pd.Timedelta(hours=9), periods=94, freq="5min", tz="Europe/Warsaw")
            close = px * np.exp(np.cumsum(rng.normal(0, 0.001, 94)))
            open_ = np.r_[px, close[:-1]]
            frames.append(pd.DataFrame({"Open": open_, "High": np.maximum(open_, close) + 0.5,
                                        "Low": np.minimum(open_, close) - 0.5, "Close": close}, index=t.tz_convert("UTC")))
            px = close[-1]
        df = pd.concat(frames)
        rows, today = C.run_history(df)
        assert today["complete"] and {"orb5", "mom"} <= {r["strategy"] for r in rows}
        mom = [r for r in rows if r["strategy"] == "mom"]
        assert all(r["entry_time"] == "16:20" for r in mom)       # 30 min przed końcem notowań ciągłych
        C.archive_and_ledger(fresh=df)
    assert (tmp_path / "W20_ledger.csv").exists() and not (tmp_path / "ledger.csv").exists()


def test_futures_basis_from_common_bars():
    idx_t = pd.date_range("2026-12-21 14:30", periods=20, freq="5min", tz="UTC")
    idx = pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": np.linspace(27000, 27100, 20)}, index=idx_t)
    fut = idx.copy()
    fut["Close"] = fut["Close"] + 85.0
    with C.use("US100"):
        b = C.futures_basis(fut, idx)
    assert b and b["value"] == 85.0 and b["from"] == "NQ=F"
    with C.use("W20"):
        assert C.futures_basis(fut, idx) is None


def test_etf_scale_from_common_bars():
    t = pd.date_range("2026-12-21 14:30", periods=20, freq="5min", tz="UTC")
    idx = pd.Series(np.linspace(27000, 27100, 20), index=t)
    etf = idx / 41.0
    etf.iloc[-3] *= 1.05                                     # jedna błędna cena ETF-u nie psuje przelicznika
    with C.use("US100"):
        s = C.etf_scale(idx, etf)
        assert s and abs(s["value"] - 41.0) < 1e-6 and s["from"] == "QQQ"
        assert C.etf_scale(idx.head(2), etf) is None
        assert C.etf_scale(idx, pd.Series(np.linspace(600, 700, 20), index=t)) is None


def test_early_close_session_is_full_and_closes_on_time():
    # 27.11.2026: Nasdaq zamyka się o 13:00 NY (42 świece 5-min)
    t = pd.date_range("2026-11-27 14:30", periods=42, freq="5min", tz="UTC")
    px = np.linspace(20000, 20200, 42)
    day = pd.DataFrame({"Open": px, "High": px + 5, "Low": px - 5, "Close": px + 2}, index=t)
    with C.use("US100"):
        assert C._full_session(day)
        assert C._bar_at(day, -5) == 41
        trades = C.simulate_day(day, 19900.0, [], {}, True)
        assert trades and all(tr.exit_i is not None for tr in trades)
        assert C.close_for("2026-12-24") == (13, 0) and C.close_for("2026-12-23") == (16, 0)


def test_us500_replaces_w20_but_w20_history_stays():
    # 24.12.2026 (właściciel): w CFD S&P 500 zamiast WIG20; WIG20 nie jest grany ani pokazywany,
    # ale jego archiwum i dziennik zostają, a use("W20") dalej działa
    assert tuple(C.MARKETS) == ("US100", "US30", "US500") and "W20" in C.OLD_MARKETS
    with C.use("US500"):
        assert C._archive_path().name == "SPX_5m.csv" and C._ledger_path().name == "US500_ledger.csv"
        assert C.M.tz == "America/New_York" and C.FUTURES["US500"] == "ES=F" and C.M.volume_from == "SPY"
    with C.use("W20"):
        assert C._archive_path().name == "WIG20_5m.csv"
    assert all(m["id"] != "W20" for m in C.export(fresh=pd.DataFrame(), markets=None)["markets"])


def test_ema_seed_continues_across_sessions():
    # EMA z zamknięć sesji przed pierwszą świecą dnia; za mało świec → None (wykres bez linii, nie zgadujemy)
    idx = pd.date_range("2026-12-01 14:30", periods=1200, freq="5min", tz="UTC")
    df = pd.DataFrame({"Open": 1.0, "High": 1.0, "Low": 1.0, "Close": range(1200)}, index=idx)
    with C.use("US100"):
        assert C.ema_seed(df, idx[10]) is None
        s = C.ema_seed(df, idx[-1] + pd.Timedelta(days=1))
    assert s and s["e14"] > s["e50"] > s["e200"]


def test_emax_cross_with_trend_enters_and_exits_on_cross():
    # sztuczna sesja: spadek, potem wzrost → EMA 14 przecina EMA 50 w górę nad EMA 200 → kupno; potem spadek → wyjście
    with C.use("US100"):
        st = {"e14": 100.0, "e50": 100.0, "e200": 90.0, "atr": 1.0, "pc": 100.0, "nd": 5}
        idx = pd.date_range("2026-12-01 14:30", periods=78, freq="5min", tz="UTC")
        px = np.r_[np.linspace(100, 98, 10), np.linspace(98, 106, 30), np.linspace(106, 95, 38)]
        day = pd.DataFrame({"Open": px, "High": px + 0.2, "Low": px - 0.2, "Close": px}, index=idx)
        tr = C._emax(day, st, 1000.0, True, 77)
        assert tr and tr[0].dir == 1 and tr[0].exit_i is not None
        assert C._ema_roll(None, day)["nd"] == 1


def _orb5m_setup(tmp_path, monkeypatch, start):
    """Model „działa” od `start`, a sesje sprzed archiwum daje sztuczny plik dzienny."""
    import json
    m = json.loads(C.ORB5M_FILE.read_text(encoding="utf-8"))
    m["from"] = start
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "m.json").write_text(json.dumps(m))
    (tmp_path / "data" / "indices").mkdir(parents=True)
    rng = np.random.default_rng(1)
    c = 20000 * np.exp(np.cumsum(rng.normal(0, 0.01, 130)))
    q = pd.DataFrame({"Date": [f"{x:%Y-%m-%d}" for x in pd.bdate_range(end="2026-09-30", periods=130)],
                      "Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c})
    q.to_csv(tmp_path / "data" / "indices" / "NDX.csv", index=False)
    monkeypatch.setattr(C, "ORB5M_FILE", tmp_path / "config" / "m.json")
    monkeypatch.setattr(C, "ROOT", tmp_path)


def test_orb5m_is_filtered_orb5_and_starts_on_date(tmp_path, monkeypatch):
    df = _bars(days=40)
    _orb5m_setup(tmp_path, monkeypatch, "2026-10-07")
    rows, _ = C.run_history(df)
    base = {r["date"]: r for r in rows if r["strategy"] == "orb5"}
    mine = [r for r in rows if r["strategy"] == "orb5m"]
    assert 0 < len(mine) < len([d for d in base if d >= "2026-10-07"])
    for r in mine:
        assert r["date"] >= "2026-10-07"
        assert all(r[k] == base[r["date"]][k] for k in ("dir", "entry", "exit", "r", "base_r"))
    with C.use("US30"):                                      # sprawdzony tylko na US100
        assert not [r for r in C.run_history(df)[0] if r["strategy"] == "orb5m"]


def test_orb5m_context_uses_only_past(tmp_path, monkeypatch):
    _orb5m_setup(tmp_path, monkeypatch, "2026-10-01")
    df = _bars(days=30)
    days = C.split_days(df)
    k = 20
    changed = pd.concat([d for _, d in days[:k]] + [d * 1.3 for _, d in days[k:]])
    date = f"{days[k][0]:%Y-%m-%d}"
    a, b = C.session_params(df)[0][date]["orb5m"], C.session_params(changed)[0][date]["orb5m"]
    assert a is not None and a == b
    assert C.orb5m_ctx(C._orb5m_hist(days)[:50], [], date) is None     # za krótka historia = brak zagrań


def test_orb5m_same_in_browser(tmp_path, monkeypatch):
    """app/assist.js podejmuje te same decyzje co Python."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest
    if not shutil.which("node"):
        pytest.skip("brak node")
    root = Path(C.__file__).resolve().parents[1]
    _orb5m_setup(tmp_path, monkeypatch, "2026-10-01")
    df = _bars(days=40)
    out = C._export_one(df, pd.Timestamp("2026-12-01", tz="UTC"))
    (tmp_path / "out" / "replay").mkdir(parents=True)
    (tmp_path / "out" / "cfd.json").write_text(json.dumps({"markets": [{"id": "US100", "assist": out["assist"]}]}))
    (tmp_path / "out" / "replay" / "US100.json").write_text(json.dumps(out["_replay"]))
    assert any(b["strategy"] == "orb5m" for s in out["_replay"]["sessions"] for b in s["bots"])
    p = subprocess.run(["node", str(root / "tests" / "assist_parity.mjs"), str(tmp_path / "out")], capture_output=True, text=True, cwd=root)
    assert p.returncode == 0, p.stderr


def test_scalp_holds_one_bar_starts_on_date_and_matches_browser(tmp_path, monkeypatch):
    """Pozycje do 5 minut: tylko US100, od SCALP_FROM, wyjście w świecy wejścia, bez zaglądania w przyszłość, te same w przeglądarce."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    df = _bars(days=40)
    assert not [r for r in C.run_history(df)[0] if r["strategy"] in C.SCALP]        # przed startem nie grają
    monkeypatch.setattr(C, "SCALP_FROM", "2026-10-01")
    mine = [r for r in C.run_history(df)[0] if r["strategy"] in C.SCALP]
    assert {r["strategy"] for r in mine} == set(C.SCALP)
    assert all(r["dur"] == 5 and r["entry_t"] == r["exit_t"] and r["reason"] in ("czas", "stop") for r in mine)
    days = [d for _, d in C.split_days(df)]
    day, prev, pc = days[30], days[:30], float(days[29]["Close"].iloc[-1])
    full = C._scalp(day, pc, prev, 77)
    changed = day.copy()
    changed.iloc[50:] *= 1.05                                                        # późniejsze świece nie zmieniają wcześniejszych sygnałów
    assert [x for x in C._scalp(changed, pc, prev, 77) if x[2] < 50] == [x for x in full if x[2] < 50]
    with C.use("US30"):
        assert not [r for r in C.run_history(df)[0] if r["strategy"] in C.SCALP]
    if not shutil.which("node"):
        return
    root = Path(C.__file__).resolve().parents[1]
    out = C._export_one(df, pd.Timestamp("2026-12-01", tz="UTC"))
    (tmp_path / "replay").mkdir()
    (tmp_path / "cfd.json").write_text(json.dumps({"markets": [{"id": "US100", "assist": out["assist"]}]}))
    (tmp_path / "replay" / "US100.json").write_text(json.dumps(out["_replay"]))
    for t in ("assist_parity.mjs", "ahead.mjs", "levels.mjs"):
        p = subprocess.run(["node", str(root / "tests" / t), str(tmp_path)], capture_output=True, text=True, cwd=root)
        assert p.returncode == 0, p.stderr
        assert t != "ahead.mjs" or ("szum5" in p.stdout and "last5" in p.stdout), p.stdout


def _minutes(days=2):
    """Świece 1-min z drobnym ruchem, jak z Yahoo."""
    rng = np.random.default_rng(3)
    frames = []
    for d in pd.bdate_range("2026-12-28", periods=days):
        t = pd.date_range(d + pd.Timedelta(hours=9, minutes=30), periods=390, freq="1min", tz=C.TZ).tz_convert("UTC")
        c = 25000 * np.exp(np.cumsum(rng.normal(0, 0.0002, 390)))
        o = np.r_[25000, c[:-1]]
        frames.append(pd.DataFrame({"Open": o, "High": np.maximum(o, c) + 2, "Low": np.minimum(o, c) - 2, "Close": c, "Volume": 10.0}, index=t))
    return pd.concat(frames)


def test_minute_bars_drop_bad_prices_and_keep_real_jumps():
    df = _minutes(1)
    bad = df.copy()
    bad.iloc[50, bad.columns.get_loc("High")] *= 1.02          # sam knot
    bad.iloc[100, bad.columns.get_loc("Close")] *= 0.97        # błędne zamknięcie
    out = C.clean_minutes(bad)
    assert len(out) == 389 and df.index[100] not in out.index
    assert out["High"].max() <= df["High"].max() * 1.001 and out["Low"].min() >= df["Low"].min() * 0.999
    jump = df.copy()
    jump.iloc[200:, :4] *= 1.01                                # prawdziwy skok, który zostaje (np. dane z gospodarki)
    pd.testing.assert_frame_equal(C.clean_minutes(jump), jump)


def test_fetch_minutes_days_and_gap():
    ndx = _minutes()
    src = {"^NDX": ndx, "QQQ": ndx.assign(**{k: ndx[k] / 41 for k in ("Open", "High", "Low", "Close")}),
           "NQ=F": ndx.assign(**{k: ndx[k] * 1.004 + np.tile([1.0, -1.0], 390) for k in ("Open", "High", "Low", "Close")})}
    m = C.fetch_minutes(lambda s: src[s])
    assert list(m["days"]) == ["2026-12-28", "2026-12-29"] and all(len(b) == 390 for b in m["days"].values())
    b = m["days"]["2026-12-28"]
    assert b[1][0] - b[0][0] == 60_000 and len(b[0]) == 6 and b[0][5] == 10
    assert m["gap_etf"]["typ"] == 0 and 0.8 <= m["gap_fut"]["typ"] <= 1.2
    assert C.fetch_minutes(lambda s: None) is None
    src["QQQ"].iloc[30, src["QQQ"].columns.get_loc("Volume")] = 1e7       # obrót z wielu minut wpisany w jedną
    assert C.fetch_minutes(lambda s: src[s])["days"]["2026-12-28"][30][5] == 80
