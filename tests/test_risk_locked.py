"""Zasady ryzyka może zmienić tylko właściciel projektu.

Jeśli ten test nie przechodzi, ktoś (albo coś) zmienił config/risk.yaml.
Właściciel, który świadomie zmienia zasady, aktualizuje też wartości poniżej.
"""
from bot.data import load_config

EXPECTED = {
    "start_capital_pln": 1000,
    "risk_per_trade": 0.02,
    "max_positions": 3,
    "max_position_pct": 0.5,
    "min_position_pln": 20,
}


def test_risk_rules_unchanged():
    assert load_config("risk.yaml") == EXPECTED


def test_optimizer_never_touches_risk_file():
    import inspect

    from bot import optimizer

    src = inspect.getsource(optimizer)
    assert "risk.yaml\"" not in src.replace("load_config(\"risk.yaml\")", "")
    assert "open(" not in src  # optymalizator nie zapisuje plików bezpośrednio
