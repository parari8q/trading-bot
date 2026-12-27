"""Rejestr wersji strategii (mistrzowie, pretendenci, emerytowani) i dziennik zmian."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .data import ROOT
from .strategies import STRATEGIES

STATE_DIR = ROOT / "state"
VARIANTS_FILE = STATE_DIR / "variants.json"
CHANGELOG = STATE_DIR / "changelog.md"
PENDING_NOTES = STATE_DIR / "pending_notifications.json"


def load(path: Path = VARIANTS_FILE) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(reg: dict, path: Path = VARIANTS_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=2, ensure_ascii=False)
        f.write("\n")


def active(reg: dict) -> list[dict]:
    return [v for v in reg["variants"] if v["role"] in ("champion", "challenger")]


def champion(reg: dict, strategy: str) -> dict | None:
    for v in reg["variants"]:
        if v["strategy"] == strategy and v["role"] == "champion":
            return v
    return None


def challengers(reg: dict, strategy: str) -> list[dict]:
    return [v for v in reg["variants"] if v["strategy"] == strategy and v["role"] == "challenger"]


def full_params(v: dict) -> dict:
    return STRATEGIES[v["strategy"]].params(v["params"])


def params_key(strategy: str, params: dict) -> str:
    return strategy + json.dumps(STRATEGIES[strategy].params(params), sort_keys=True)


def new_id(reg: dict, strategy: str) -> str:
    prefix = strategy[0]
    n = reg.setdefault("next_id", {}).get(prefix, 1)
    reg["next_id"][prefix] = n + 1
    return f"{prefix}{n}"


def log_change(text: str, when: str | None = None) -> None:
    """Dopisuje wpis do dziennika zmian i kolejki zmian do najbliższego raportu."""
    when = when or date.today().isoformat()
    CHANGELOG.parent.mkdir(parents=True, exist_ok=True)
    if not CHANGELOG.exists():
        CHANGELOG.write_text("# Dziennik zmian bota\n\n", encoding="utf-8")
    with open(CHANGELOG, "a", encoding="utf-8") as f:
        f.write(f"- **{when}** – {text}\n")
    notes = []
    if PENDING_NOTES.exists():
        notes = json.loads(PENDING_NOTES.read_text(encoding="utf-8") or "[]")
    notes.append(f"{when}: {text}")
    PENDING_NOTES.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")


def pop_notifications() -> list[str]:
    if not PENDING_NOTES.exists():
        return []
    notes = json.loads(PENDING_NOTES.read_text(encoding="utf-8") or "[]")
    PENDING_NOTES.write_text("[]", encoding="utf-8")
    return notes


def is_experimental(v: dict | None) -> bool:
    return bool(v and v.get("experimental"))


def signal_champions(reg: dict) -> list[dict]:
    """Mistrzowie, których sygnały trafiają do raportu (bez strategii eksperymentalnych)."""
    out = []
    for st in STRATEGIES:
        c = champion(reg, st)
        if c is not None and not is_experimental(c):
            out.append(c)
    return out
