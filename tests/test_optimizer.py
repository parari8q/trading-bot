import copy
import json
import random
from pathlib import Path

import pytest

from bot import optimizer
from bot import variants as V
from bot.strategies import STRATEGIES

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def tmp_state(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "CHANGELOG", tmp_path / "changelog.md")
    monkeypatch.setattr(V, "PENDING_NOTES", tmp_path / "pending.json")
    from bot import portfolio
    monkeypatch.setattr(portfolio, "PORTFOLIO_DIR", tmp_path / "portfolios")
    monkeypatch.setattr(portfolio, "LEDGER_DIR", tmp_path / "ledger")
    reg = json.loads((ROOT / "state" / "variants.json").read_text())
    for v in reg["variants"]:
        v["paper_start"] = "2018-01-02"
    return reg


def test_mutations_stay_in_allowed_space():
    rng = random.Random(1)
    for name, s in STRATEGIES.items():
        base = s.params()
        for _ in range(200):
            cand, changes = optimizer._mutate(name, base, rng, 2)
            assert len(changes) <= 2
            for k, p in s.space.items():
                if p.choices is not None:
                    assert cand[k] in p.choices
                else:
                    assert p.low <= cand[k] <= p.high


def test_weekly_runs_and_logs(md, tmp_state, monkeypatch):
    from bot.data import load_config

    cfg = dict(load_config("optimizer.yaml"), candidates_per_week=6, min_trades_backtest=5,
               min_fold_wins=1, backtest_years=4)
    monkeypatch.setattr(optimizer, "load_config", lambda name: cfg if name == "optimizer.yaml" else load_config(name))
    reg, msgs = optimizer.weekly(md, copy.deepcopy(tmp_state), today="2019-12-30")
    from bot.strategies import STRATEGIES

    for st in STRATEGIES:  # zawsze dokładnie jeden mistrz na strategię
        champs = [v for v in reg["variants"] if v["strategy"] == st and v["role"] == "champion"]
        assert len(champs) == 1
    assert len(V.challengers(reg, "A_reversal")) <= cfg["max_challengers_per_strategy"]
    log = V.CHANGELOG.read_text() if V.CHANGELOG.exists() else ""
    for m in msgs:
        assert m[:40] in log


def test_promotion_requires_min_trades(md, tmp_state, risk, costs):
    cfg = optimizer.load_config("optimizer.yaml")
    reg = copy.deepcopy(tmp_state)
    # Pretendent zaczął wczoraj -> brak transakcji -> nie może awansować
    for v in reg["variants"]:
        if v["role"] == "challenger":
            v["paper_start"] = str(md.last_date.date())
    msgs = optimizer.decide_challengers(md, reg, "A_reversal", cfg, risk, costs, str(md.last_date.date()))
    assert not any("AWANS" in m for m in msgs)
    assert V.champion(reg, "A_reversal")["id"] == "A1"
