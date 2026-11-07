"""Samodoskonalenie: mistrz i pretendenci.

Raz w tygodniu, dla każdej strategii:
1. Rozstrzyga pretendentów, którzy mają już wystarczająco dużo transakcji na niby:
   awans (gdy z wysokim prawdopodobieństwem są lepsi od mistrza na tych samych dniach)
   albo emerytura (gdy wyraźnie nie są lepsi albo grają za długo bez rozstrzygnięcia).
2. Jeśli jest wolne miejsce, generuje kandydatów (mistrz z 1-2 zmienionymi parametrami,
   tylko w dozwolonych zakresach), ocenia ich na historii rok po roku i najlepszego
   wpuszcza jako nowego pretendenta. Pretendent zaczyna grać na niby od następnej sesji.

Zabezpieczenia przed przeuczeniem:
- mało parametrów i sztywne zakresy (strategies.SPACE),
- kandydat musi wygrać z mistrzem w większości lat, nie tylko w sumie,
- prawdziwy sprawdzian to transakcje na niby na danych, których nie widział (min. 30),
- zasady ryzyka (config/risk.yaml) są poza zasięgiem optymalizatora.
"""
from __future__ import annotations

import hashlib
import random
from datetime import date

import pandas as pd

from . import variants as V
from .data import MarketData, load_config
from .engine import Simulator
from .metrics import prob_better, summary, yearly_r
from .strategies import STRATEGIES, Param


def _mutate(strategy: str, base: dict, rng: random.Random, max_changes: int) -> tuple[dict, list[str]]:
    space = STRATEGIES[strategy].space
    tunable = [k for k, p in space.items() if p.tunable]
    keys = rng.sample(tunable, k=rng.randint(1, max_changes))
    new = dict(base)
    changes = []
    for k in keys:
        p: Param = space[k]
        old = base[k]
        if p.choices is not None:
            opts = [c for c in p.choices if c != old]
            if not opts:
                continue
            new[k] = rng.choice(opts)
        else:
            step = p.step
            for _ in range(10):
                val = old + rng.choice([-2, -1, 1, 2]) * step
                if p.low <= val <= p.high:
                    break
            else:
                continue
            new[k] = int(val) if isinstance(p.default, int) and not isinstance(p.default, bool) else round(float(val), 4)
        changes.append(f"{k}: {old} → {new[k]}")
    return new, changes


def evaluate_history(md: MarketData, strategy: str, params: dict, years: int, risk: dict, costs: dict):
    start = md.last_date - pd.DateOffset(years=years)
    res = Simulator(md, STRATEGIES[strategy], params, risk, costs).run(start=start)
    return res, summary(res.trades, res.equity, risk["start_capital_pln"]), yearly_r(res.trades)


def paper_result(md: MarketData, v: dict, risk: dict, costs: dict, start: str | None = None):
    s = STRATEGIES[v["strategy"]]
    return Simulator(md, s, V.full_params(v), risk, costs).run(start=start or v["paper_start"])


def decide_challengers(md: MarketData, reg: dict, strategy: str, cfg: dict, risk: dict, costs: dict, today: str) -> list[str]:
    msgs = []
    champ = V.champion(reg, strategy)
    if champ is None:
        return msgs
    for ch in V.challengers(reg, strategy):
        res_ch = paper_result(md, ch, risk, costs)
        n = len(res_ch.trades)
        age = (pd.Timestamp(today) - pd.Timestamp(ch["paper_start"])).days
        if n >= cfg["promote_min_trades"]:
            res_ca = paper_result(md, champ, risk, costs, start=ch["paper_start"])
            prob = prob_better(res_ch.trades["r_multiple"].values, res_ca.trades["r_multiple"].values)
            ret_ch = float(res_ch.equity.iloc[-1]) if len(res_ch.equity) else risk["start_capital_pln"]
            ret_ca = float(res_ca.equity.iloc[-1]) if len(res_ca.equity) else risk["start_capital_pln"]
            if prob >= cfg["promote_prob"] and ret_ch >= ret_ca:
                champ["role"], champ["retired"] = "retired", today
                ch["role"], ch["promoted"] = "champion", today
                text = (f"AWANS: {ch['id']} zostaje nowym mistrzem strategii {strategy} "
                        f"(zastępuje {champ['id']}). Na niby od {ch['paper_start']}: {n} transakcji, "
                        f"kapitał {ret_ch:.0f} zł vs {ret_ca:.0f} zł u mistrza, "
                        f"prawdopodobieństwo przewagi {prob:.0%}. Zmiany: {ch.get('changes', '-')}")
                V.log_change(text, today)
                msgs.append(text)
                champ = ch
                continue
            if prob <= cfg["retire_prob"]:
                ch["role"], ch["retired"] = "retired", today
                text = (f"ODPADA: pretendent {ch['id']} ({strategy}) – po {n} transakcjach na niby "
                        f"nie jest lepszy od mistrza {champ['id']} (prawdop. przewagi {prob:.0%}).")
                V.log_change(text, today)
                msgs.append(text)
                continue
        if age > cfg["max_challenger_age_days"]:
            ch["role"], ch["retired"] = "retired", today
            text = f"ODPADA: pretendent {ch['id']} ({strategy}) – {age} dni bez rozstrzygnięcia ({n} transakcji)."
            V.log_change(text, today)
            msgs.append(text)
    return msgs


def propose_challenger(md: MarketData, reg: dict, strategy: str, cfg: dict, risk: dict, costs: dict, today: str) -> list[str]:
    champ = V.champion(reg, strategy)
    if champ is None or len(V.challengers(reg, strategy)) >= cfg["max_challengers_per_strategy"]:
        return []
    seen = {V.params_key(v["strategy"], v["params"]) for v in reg["variants"]}
    base = V.full_params(champ)
    seed = int(hashlib.sha256(f"{today}{strategy}".encode()).hexdigest()[:8], 16)
    rng = random.Random(seed)

    _, champ_sum, champ_years = evaluate_history(md, strategy, base, cfg["backtest_years"], risk, costs)
    years = sorted(champ_years.index)[-cfg["folds"]:] if len(champ_years) else []

    best = None
    tried = set()
    for _ in range(cfg["candidates_per_week"] * 3):
        if len(tried) >= cfg["candidates_per_week"]:
            break
        cand, changes = _mutate(strategy, base, rng, cfg["max_params_changed"])
        key = V.params_key(strategy, cand)
        if not changes or key in seen or key in tried:
            continue
        tried.add(key)
        _, s, yr = evaluate_history(md, strategy, cand, cfg["backtest_years"], risk, costs)
        if s.get("trades", 0) < cfg["min_trades_backtest"]:
            continue
        wins = sum(1 for y in years if yr.get(y, 0.0) > champ_years.get(y, 0.0))
        if wins < cfg["min_fold_wins"]:
            continue
        if s.get("t_stat", 0) <= champ_sum.get("t_stat", 0):
            continue
        if cfg.get("require_positive_history", True) and s.get("avg_r", 0) <= 0:
            continue
        score = (wins, s.get("t_stat", 0))
        if best is None or score > best[0]:
            best = (score, cand, changes, s, wins)

    if best is None:
        return []
    _, cand, changes, s, wins = best
    vid = V.new_id(reg, strategy)
    paper_start = md.last_date.strftime("%Y-%m-%d")
    reg["variants"].append({
        "id": vid, "strategy": strategy, "params": cand,
        "role": "challenger", "created": today, "paper_start": paper_start,
        "origin": f"mutacja {champ['id']}", "changes": "; ".join(changes),
        "backtest": {"years": cfg["backtest_years"], "fold_wins": f"{wins}/{len(years)}", **s},
    })
    text = (f"NOWY PRETENDENT: {vid} ({strategy}) – wersja mistrza {champ['id']} ze zmianami: "
            f"{'; '.join(changes)}. Na historii ({cfg['backtest_years']} lat): wygrana w {wins}/{len(years)} ostatnich latach, "
            f"t-stat {s.get('t_stat')} vs {champ_sum.get('t_stat')} u mistrza. Gra na niby od następnej sesji.")
    V.log_change(text, today)
    return [text]


def weekly(md: MarketData, reg: dict | None = None, today: str | None = None) -> tuple[dict, list[str]]:
    reg = reg or V.load()
    today = today or date.today().isoformat()
    cfg = load_config("optimizer.yaml")
    risk, costs = load_config("risk.yaml"), load_config("costs.yaml")
    msgs: list[str] = []
    for strategy in STRATEGIES:
        msgs += decide_challengers(md, reg, strategy, cfg, risk, costs, today)
        msgs += propose_challenger(md, reg, strategy, cfg, risk, costs, today)
    return reg, msgs
