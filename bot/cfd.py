"""Laboratorium CFD na otwarcie Nasdaqa (zakładka „Na żywo” w aplikacji). Wszystko na niby.

Symulacja pięciu strategii z badań (research: dokument „Strategie CFD na otwarcie rynku”) na świecach
5-minutowych indeksu Nasdaq 100 (CFD US100 w XTB). Każda strategia ma wirtualne 1000 zł, ryzyko 1%
kapitału na zagranie, dźwignię najwyżej 1:20, koszty jak w XTB: spread + poślizg przy wejściu i wyjściu,
podwójne w pierwszych 15 minutach sesji. Bez swapów – wszystko zamykane w trakcie sesji.

Decyzje zapadają wyłącznie na świecach już zamkniętych: wejście najwcześniej na otwarciu następnej
świecy, stop/cel sprawdzane w kolejnych świecach (gdy w jednej świecy padłby i stop, i cel – liczymy stop).
Test: tests/test_cfd.py (m.in. brak zaglądania w przyszłość).

Dane: Yahoo (^NDX, zapas: NQ=F w godzinach sesji), 5-min z ok. 60 dni. Archiwum świec rośnie w
data/intraday/NDX_5m.csv (dopisuje je codzienny workflow), a dziennik wyników na niby –
state/cfd/ledger.csv (dopisywany tylko o nowe, zakończone sesje; nie przepisujemy historii).
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .data import ROOT

log = logging.getLogger(__name__)

TZ = "America/New_York"
OPEN, CLOSE = (9, 30), (16, 0)
BAR_MIN = 5
ARCHIVE = ROOT / "data" / "intraday" / "NDX_5m.csv"
LEDGER = ROOT / "state" / "cfd" / "ledger.csv"
CAPITAL = 1000.0
RISK = 0.01
MAX_LEVERAGE = 20.0
SPREAD_PTS = 1.0          # XTB US100 ok. 0,9 pkt
SLIP_PTS = 0.5
OPEN_COST_MULT = 2.0      # pierwsze 15 minut: szerszy spread
OPEN_COST_MIN = 15
NOISE_DAYS = 14

STRATEGIES = {
    "orb5": {
        "name": "Wybicie z 5 minut", "short": "ORB 5",
        "rule": "Kierunek pierwszej świecy 5-min (15:30–15:35). Wejście o 15:35, stop na drugim końcu tej świecy, "
                "cel 10× ryzyko, zamknięcie najpóźniej na koniec sesji (22:00).",
        "source": "Zarattini i Aziz (2023), „Can Day Trading Really Be Profitable?”",
        "url": "https://papers.ssrn.com/abstract=4416622",
    },
    "orb30": {
        "name": "Wybicie z 30 minut", "short": "ORB 30",
        "rule": "Zakres pierwszych 30 minut (15:30–16:00). Zamknięcie świecy nad zakresem = kupno, pod zakresem = "
                "sprzedaż (do 18:00). Stop po drugiej stronie zakresu, cel 2× ryzyko, najpóźniej koniec sesji.",
        "source": "Klasyczna reguła T. Crabela (1990)",
        "url": "https://www.quantinsti.com/articles/opening-range-breakout-strategy/",
    },
    "gap": {
        "name": "Zamknięcie luki", "short": "Luka",
        "rule": "Gdy otwarcie jest co najmniej 0,3% od wczorajszego zamknięcia: gra w stronę wczorajszego "
                "zamknięcia od 15:35, cel = wczorajsze zamknięcie, stop = tyle samo w drugą stronę, "
                "zamknięcie najpóźniej po pierwszej godzinie (16:30).",
        "source": "Poradniki; Plastun i in. (2020) – w USA luki częściej idą dalej, niż się zamykają",
        "url": "https://repository.up.ac.za/handle/2263/78336",
    },
    "noise": {
        "name": "Wyjście z szumu", "short": "Szum",
        "rule": "Granice „normalnego” ruchu od otwarcia o danej godzinie (średnia z 14 sesji). Co 30 minut od 16:00: "
                "zamknięcie nad górną granicą = long, pod dolną = short; wyjście, gdy cena wróci za VWAP albo "
                "granicę. Koniec najpóźniej na zamknięciu sesji.",
        "source": "Zarattini, Aziz i Barbon (2024), „Beat the Market”",
        "url": "https://www.sfi.ch/de/publications/n-24-97-beat-the-market-an-effective-intraday-momentum-strategy-for-s-p500-etf-spy",
    },
    "mom": {
        "name": "Momentum dnia (ostatnie 30 min)", "short": "Momentum",
        "rule": "Zmiana od wczorajszego zamknięcia do 16:00 naszego czasu wyznacza kierunek. Wejście o 21:30, "
                "wyjście na zamknięciu sesji o 22:00. Stop awaryjny 0,4%.",
        "source": "Gao, Han, Li i Zhou (2018), JFE; Baltussen i in. (2021), JFE",
        "url": "https://alphaarchitect.com/2014/08/attention-prop-traders-the-first-half-hour-of-trading-predicts-the-last-half-hour/",
    },
}


# --- dane -----------------------------------------------------------------------------------

def _clean(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=["Open", "High", "Low", "Close"])
    if isinstance(df.columns, pd.MultiIndex):
        df = df.droplevel(1, axis=1) if df.columns.nlevels > 1 else df
    cols = ["Open", "High", "Low", "Close"] + (["Volume"] if "Volume" in df.columns else [])
    df = df[cols].astype(float).dropna(subset=["Open", "High", "Low", "Close"])
    df = df[df["Close"] > 0]
    idx = pd.to_datetime(df.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    df.index = idx
    return df[~df.index.duplicated(keep="last")].sort_index()


def session_only(df: pd.DataFrame) -> pd.DataFrame:
    """Tylko świece z sesji regularnej 9:30–16:00 czasu Nowego Jorku."""
    if df.empty:
        return df
    t = df.index.tz_convert(TZ)
    hm = t.hour * 60 + t.minute
    m = (hm >= OPEN[0] * 60 + OPEN[1]) & (hm < CLOSE[0] * 60 + CLOSE[1]) & (t.weekday < 5)
    return df[m]


def fetch(period: str = "60d") -> pd.DataFrame:
    """Świece 5-min Nasdaq 100 z Yahoo. Pusty wynik przy braku sieci."""
    try:
        import yfinance as yf
    except ImportError:
        return _clean(None)
    for sym in ("^NDX", "NQ=F"):
        try:
            raw = yf.download(sym, period=period, interval="5m", auto_adjust=False, progress=False, prepost=False)
        except Exception as e:  # noqa: BLE001
            log.warning("Yahoo %s: %s", sym, e)
            continue
        df = session_only(_clean(raw))
        if len(df) > 50:
            # indeks nie ma wolumenu – do VWAP bierzemy obrót ETF-u QQQ z tych samych 5 minut
            try:
                q = _clean(yf.download("QQQ", period=period, interval="5m", auto_adjust=False, progress=False, prepost=False))
                df["Volume"] = q["Volume"].reindex(df.index) if "Volume" in q else np.nan
            except Exception as e:  # noqa: BLE001
                log.warning("Yahoo QQQ: %s", e)
            return df
    return _clean(None)


def load_archive() -> pd.DataFrame:
    if not ARCHIVE.exists():
        return _clean(None)
    df = pd.read_csv(ARCHIVE, index_col=0)
    return _clean(df)


def merge(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    if a.empty:
        return b
    if b.empty:
        return a
    df = pd.concat([a, b])
    return df[~df.index.duplicated(keep="last")].sort_index()


def split_days(df: pd.DataFrame) -> list[tuple[pd.Timestamp, pd.DataFrame]]:
    if df.empty:
        return []
    local = df.index.tz_convert(TZ)
    days = local.normalize().tz_localize(None)
    return [(d, df[days == d]) for d in sorted(set(days))]


def _full_session(day: pd.DataFrame) -> bool:
    last = day.index[-1].tz_convert(TZ)
    return last.hour * 60 + last.minute >= CLOSE[0] * 60 + CLOSE[1] - BAR_MIN and len(day) >= 70


# --- symulacja ------------------------------------------------------------------------------

@dataclass
class Trade:
    strategy: str
    dir: int
    entry_i: int
    entry: float
    stop: float
    target: float | None
    exit_i: int | None = None
    exit: float | None = None
    reason: str = ""
    r: float | None = None
    pnl: float | None = None
    open: bool = False
    notes: dict = field(default_factory=dict)


def _cost(day: pd.DataFrame, i: int) -> float:
    t = day.index[i].tz_convert(TZ)
    mins = (t.hour * 60 + t.minute) - (OPEN[0] * 60 + OPEN[1])
    c = SPREAD_PTS / 2 + SLIP_PTS
    return c * OPEN_COST_MULT if mins < OPEN_COST_MIN else c


def _bar_at(day: pd.DataFrame, h: int, m: int) -> int | None:
    t = day.index.tz_convert(TZ)
    hit = np.flatnonzero((t.hour == h) & (t.minute == m))
    return int(hit[0]) if len(hit) else None


def _run(day: pd.DataFrame, d: int, i: int, stop_dist: float, target_r: float | None, last_i: int,
         complete: bool) -> tuple[int | None, float | None, str]:
    """Pozycja od otwarcia świecy i (kierunek d). Zwraca (świeca wyjścia, cena wyjścia, powód)."""
    o = day["Open"].to_numpy(); h = day["High"].to_numpy(); lo = day["Low"].to_numpy(); c = day["Close"].to_numpy()
    entry = o[i]
    stop = entry - d * stop_dist
    target = entry + d * stop_dist * target_r if target_r else None
    end = min(last_i, len(day) - 1)
    for j in range(i, end + 1):
        if (d > 0 and lo[j] <= stop) or (d < 0 and h[j] >= stop):
            px = stop if (d > 0 and o[j] >= stop) or (d < 0 and o[j] <= stop) else o[j]  # luka przez stop
            return j, px, "stop"
        if target is not None and ((d > 0 and h[j] >= target) or (d < 0 and lo[j] <= target)):
            return j, target, "cel"
    if end == last_i and (complete or last_i < len(day) - 1):
        return end, c[end], "czas"
    return None, None, ""


def _finish(tr: Trade, day: pd.DataFrame, equity: float, stop_dist: float) -> Trade:
    price = tr.entry
    per_pt = equity * RISK / stop_dist
    per_pt = min(per_pt, MAX_LEVERAGE * equity / price)          # dźwignia XTB 1:20
    tr.notes["pln_per_pt"] = round(per_pt, 4)
    tr.notes["stop_dist"] = round(stop_dist, 2)
    cost_in = _cost(day, tr.entry_i)
    if tr.exit_i is None:
        cur = float(day["Close"].iloc[-1])
        move = tr.dir * (cur - price) - cost_in - _cost(day, len(day) - 1)
        tr.open = True
        tr.notes["now"] = round(cur, 2)
        tr.notes["unreal_r"] = round(move / stop_dist, 3)
        tr.notes["unreal_pnl"] = round(move * per_pt, 2)
        return tr
    move = tr.dir * (tr.exit - price) - cost_in - _cost(day, tr.exit_i)
    tr.r = round(move / stop_dist, 3)
    tr.pnl = round(move * per_pt, 2)
    return tr


def _sigma(prev_days: list[pd.DataFrame]) -> dict[tuple[int, int], float]:
    """Średni |ruch od otwarcia| o danej godzinie z poprzednich sesji (szerokość „szumu”)."""
    acc: dict[tuple[int, int], list[float]] = {}
    for d in prev_days[-NOISE_DAYS:]:
        o = d["Open"].iloc[0]
        t = d.index.tz_convert(TZ)
        for k, cl in zip(zip(t.hour, t.minute), d["Close"].to_numpy()):
            acc.setdefault(k, []).append(abs(cl / o - 1))
    return {k: float(np.mean(v)) for k, v in acc.items() if len(v) >= max(5, NOISE_DAYS // 2)}


def simulate_day(day: pd.DataFrame, prev_close: float | None, prev_days: list[pd.DataFrame],
                 equity: dict[str, float], complete: bool, force_dir: int | None = None) -> list[Trade]:
    """Zagrania jednego dnia. `force_dir` (+1/−1) – ten sam stop i cel, ale z narzuconym kierunkiem
    (do porównania z losowym kierunkiem). Wynik `noise` nie ma wersji z narzuconym kierunkiem."""
    out: list[Trade] = []
    if len(day) < 2:
        return out
    o = day["Open"].to_numpy(); h = day["High"].to_numpy(); lo = day["Low"].to_numpy(); c = day["Close"].to_numpy()
    last = len(day) - 1
    eod = _bar_at(day, 15, 55)
    eod = eod if eod is not None else (last if complete else len(day) + 99)

    def add(key, d, i, stop_dist, target_r, last_i):
        if i is None or i > last or stop_dist <= 0:
            return
        d = force_dir or d
        j, px, why = _run(day, d, i, stop_dist, target_r, last_i, complete)
        tr = Trade(key, d, i, float(o[i]), float(o[i] - d * stop_dist),
                   float(o[i] + d * stop_dist * target_r) if target_r else None, j, px, why)
        out.append(_finish(tr, day, equity.get(key, CAPITAL), stop_dist))

    # 1) ORB 5: kierunek pierwszej świecy
    if c[0] != o[0] and len(day) > 1:
        d = 1 if c[0] > o[0] else -1
        stop_dist = abs(o[1] - (lo[0] if d > 0 else h[0]))
        add("orb5", d, 1, max(stop_dist, 0.0005 * o[1]), 10, eod)
    # 2) ORB 30: zakres 6 świec, wybicie zamknięciem do 12:00 NY
    if len(day) > 6:
        hi, low = h[:6].max(), lo[:6].min()
        lim = _bar_at(day, 12, 0) or last
        for j in range(6, min(lim, last) + 1):
            if c[j] > hi or c[j] < low:
                d = 1 if c[j] > hi else -1
                if j + 1 <= last:
                    stop_dist = abs(o[j + 1] - (low if d > 0 else hi))
                    add("orb30", d, j + 1, max(stop_dist, 0.0005 * o[j + 1]), 2, eod)
                break
    # 3) luka: od 9:35 NY w stronę wczorajszego zamknięcia, do 10:30 NY
    if prev_close:
        gap = o[0] / prev_close - 1
        if abs(gap) >= 0.003 and len(day) > 1:
            d = -1 if gap > 0 else 1
            dist = abs(o[1] - prev_close)
            t_end = _bar_at(day, 10, 25)
            if dist > 0 and (o[1] - prev_close) * gap > 0:      # luka jeszcze otwarta o 9:35
                add("gap", d, 1, dist, 1.0, t_end if t_end is not None else (last if complete else len(day) + 99))
    # 4) momentum dnia: kierunek od wczorajszego zamknięcia do 10:00 NY, gra 15:30–16:00 NY
    if prev_close:
        i10 = _bar_at(day, 9, 55)
        i1530 = _bar_at(day, 15, 30)
        if i10 is not None and i1530 is not None:
            r1 = c[i10] / prev_close - 1
            if r1 != 0:
                add("mom", 1 if r1 > 0 else -1, i1530, 0.004 * o[i1530], None, eod)
    # 5) wyjście z szumu (bez wersji z narzuconym kierunkiem)
    if force_dir is None and prev_close and len(prev_days) >= NOISE_DAYS // 2:
        out.extend(_noise(day, prev_close, prev_days, equity.get("noise", CAPITAL), complete, eod))
    return out


def _noise(day, prev_close, prev_days, eq, complete, eod) -> list[Trade]:
    sig = _sigma(prev_days)
    o = day["Open"].to_numpy(); c = day["Close"].to_numpy()
    op = o[0]
    up_base, lo_base = max(op, prev_close), min(op, prev_close)
    t = day.index.tz_convert(TZ)
    tp = (day["High"] + day["Low"] + day["Close"]) / 3
    vwap = tp.expanding().mean().to_numpy()          # brak wolumenu indeksu: VWAP ≈ średnia cena typowa
    trades: list[Trade] = []
    pos: Trade | None = None
    for j in range(len(day)):
        if t[j].minute not in (25, 55) or (t[j].hour, t[j].minute) < (9, 55):
            continue                                  # decyzje co 30 min, na zamknięciu świec :25/:55
        k = (t[j].hour, t[j].minute)
        if k not in sig or j + 1 >= len(day) or j >= eod:
            continue
        upper, lower = up_base * (1 + sig[k]), lo_base * (1 - sig[k])
        if pos is not None:
            stop_line = max(upper, vwap[j]) if pos.dir > 0 else min(lower, vwap[j])
            if (pos.dir > 0 and c[j] < stop_line) or (pos.dir < 0 and c[j] > stop_line):
                pos.exit_i, pos.exit, pos.reason = j + 1, float(o[j + 1]), "powrót do szumu"
                trades.append(_finish(pos, day, eq, pos.notes.pop("_sd")))
                pos = None
        if pos is None and (c[j] > upper or c[j] < lower):
            d = 1 if c[j] > upper else -1
            line = max(upper, vwap[j]) if d > 0 else min(lower, vwap[j])
            sd = max(abs(o[j + 1] - line), 0.002 * o[j + 1])
            pos = Trade("noise", d, j + 1, float(o[j + 1]), float(o[j + 1] - d * sd), None)
            pos.notes["_sd"] = sd
            pos.notes["upper"] = round(upper, 2)
            pos.notes["lower"] = round(lower, 2)
    if pos is not None:
        sd = pos.notes.pop("_sd")
        if eod < len(day):
            pos.exit_i, pos.exit, pos.reason = eod, float(c[eod]), "czas"
        trades.append(_finish(pos, day, eq, sd))
    return trades


# --- historia i eksport ---------------------------------------------------------------------

def run_history(df: pd.DataFrame) -> tuple[list[dict], dict | None]:
    """Wszystkie sesje po kolei (kapitał każdej strategii narasta). Zwraca (zakończone zagrania, dzień bieżący)."""
    days = split_days(df)
    equity = {k: CAPITAL for k in STRATEGIES}
    rows: list[dict] = []
    today = None
    prev_close = None
    prev_days: list[pd.DataFrame] = []
    for n, (d, day) in enumerate(days):
        complete = _full_session(day)
        is_last = n == len(days) - 1
        trades = simulate_day(day, prev_close, prev_days, equity, complete)
        base = {}
        for fd in (1, -1):   # porównanie: ten sam stop i cel, kierunek narzucony (średnia z obu = losowy kierunek)
            for tr in simulate_day(day, prev_close, prev_days, equity, complete, force_dir=fd):
                if tr.r is not None:
                    base.setdefault(tr.strategy, []).append(tr.r)
        for tr in trades:
            if tr.r is None:
                continue
            equity[tr.strategy] = round(equity[tr.strategy] + tr.pnl, 2)
            rows.append({"date": f"{d:%Y-%m-%d}", "strategy": tr.strategy, "dir": tr.dir,
                         "entry_time": f"{day.index[tr.entry_i].tz_convert('Europe/Warsaw'):%H:%M}",
                         "exit_time": f"{day.index[tr.exit_i].tz_convert('Europe/Warsaw'):%H:%M}",
                         "entry": round(tr.entry, 2), "exit": round(tr.exit, 2), "reason": tr.reason,
                         "r": tr.r, "pnl": tr.pnl, "equity": equity[tr.strategy], "complete": complete,
                         "base_r": round(float(np.mean(base[tr.strategy])), 3) if tr.strategy in base else None})
        if is_last:
            today = {"date": f"{d:%Y-%m-%d}", "complete": complete, "day": day, "trades": trades,
                     "prev_close": prev_close}
        if complete:
            prev_close = float(day["Close"].iloc[-1])
            prev_days.append(day)
    return rows, today


def _stats(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    r = np.array([x["r"] for x in rows])
    b = [x["base_r"] for x in rows if x.get("base_r") is not None]
    pnl = sum(x["pnl"] for x in rows)
    t = float(r.mean() / (r.std(ddof=1) / math.sqrt(len(r)))) if len(r) > 2 and r.std(ddof=1) > 0 else None
    return {"n": len(rows), "hit_pct": round(float((r > 0).mean() * 100), 1), "avg_r": round(float(r.mean()), 3),
            "base_avg_r": round(float(np.mean(b)), 3) if b else None, "pnl": round(pnl, 2),
            "t": round(t, 2) if t is not None else None,
            "days": len({x["date"] for x in rows})}


def read_ledger() -> pd.DataFrame:
    return pd.read_csv(LEDGER) if LEDGER.exists() else pd.DataFrame()


def archive_and_ledger(fresh: pd.DataFrame | None = None) -> dict:
    """Codziennie po sesji: dopisz świece do archiwum i zakończone sesje do dziennika na niby."""
    fresh = fetch() if fresh is None else fresh
    df = merge(load_archive(), fresh)
    if df.empty:
        return {"bars": 0, "added": 0}
    ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(ARCHIVE)
    rows, _ = run_history(df)
    led = read_ledger()
    full = [x for x in rows if x["complete"]]
    if len(led):
        last_done = str(led["date"].max())
        new = [x for x in full if x["date"] > last_done]
    else:
        # dziennik na niby zaczyna się od ostatniej pełnej sesji w chwili uruchomienia (wcześniej = test wstępny)
        first = max((x["date"] for x in full), default=None)
        new = [x for x in full if x["date"] == first]
    new = [{k: v for k, v in x.items() if k != "complete"} for x in new]
    if new:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        out = pd.concat([led, pd.DataFrame(new)]) if len(led) else pd.DataFrame(new)
        out.to_csv(LEDGER, index=False)
    return {"bars": len(df), "added": len(new)}


def export(fresh: pd.DataFrame | None = None, now: pd.Timestamp | None = None, md=None) -> dict:
    """Plik cfd.json dla aplikacji."""
    now = now or pd.Timestamp.now(tz="UTC")
    fresh = fetch() if fresh is None else fresh
    df = merge(load_archive(), fresh)
    rows, today = run_history(df)
    led = read_ledger()
    live_start = led["date"].min() if len(led) else None
    strategies = []
    for k, s in STRATEGIES.items():
        mine = [x for x in rows if x["strategy"] == k]
        test = [x for x in mine if live_start is None or x["date"] < live_start]
        live = led[led["strategy"] == k].to_dict("records") if len(led) else []
        strategies.append({"id": k, **s, "test": _stats(test), "live": _stats(live),
                           "equity": [[x["date"], x["equity"]] for x in mine][-250:],
                           "recent": mine[-8:][::-1]})
    t_ny = now.tz_convert(TZ)
    hm = t_ny.hour * 60 + t_ny.minute
    state = "zamknięta"
    if t_ny.weekday() < 5 and OPEN[0] * 60 + OPEN[1] <= hm < CLOSE[0] * 60 + CLOSE[1]:
        state = "trwa"
    elif t_ny.weekday() < 5 and hm < OPEN[0] * 60 + OPEN[1]:
        state = "przed otwarciem"
    out = {"generated_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "session": state, "live_start": live_start,
           "costs": {"spread_pts": SPREAD_PTS, "slip_pts": SLIP_PTS, "open_mult": OPEN_COST_MULT,
                     "capital": CAPITAL, "risk_pct": RISK * 100, "leverage": MAX_LEVERAGE},
           "strategies": strategies, "today": None, "bars": len(df)}
    if md is not None:
        from . import flows
        try:
            out["flows"] = flows.export(md, now)
        except Exception as e:  # noqa: BLE001
            log.warning("flows: %s", e)
    if today:
        day = today["day"]
        out["today"] = {
            "date": today["date"], "complete": today["complete"], "prev_close": today["prev_close"],
            "last_bar": day.index[-1].strftime("%Y-%m-%dT%H:%M:%SZ"),
            "bars": [[int(ts.timestamp() * 1000), round(r.Open, 2), round(r.High, 2), round(r.Low, 2), round(r.Close, 2),
                      int(getattr(r, "Volume", 0)) if getattr(r, "Volume", 0) == getattr(r, "Volume", 0) else 0]
                     for ts, r in zip(day.index, day.itertuples())],
            "trades": [{"strategy": t.strategy, "dir": t.dir, "entry_t": int(day.index[t.entry_i].timestamp() * 1000),
                        "entry": round(t.entry, 2), "stop": round(t.stop, 2),
                        "target": round(t.target, 2) if t.target else None,
                        "exit_t": int(day.index[t.exit_i].timestamp() * 1000) if t.exit_i is not None else None,
                        "exit": round(t.exit, 2) if t.exit is not None else None, "reason": t.reason,
                        "r": t.r, "pnl": t.pnl, "open": t.open, "notes": t.notes} for t in today["trades"]],
        }
    return out
