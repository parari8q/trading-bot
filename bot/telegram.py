"""Wysyłanie wiadomości na Telegram (token i chat ID z sekretów GitHuba)."""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)
LIMIT = 3900


def _chunks(text: str) -> list[str]:
    parts, cur = [], ""
    for line in text.splitlines(keepends=True):
        if len(cur) + len(line) > LIMIT:
            parts.append(cur)
            cur = ""
        cur += line
    if cur.strip():
        parts.append(cur)
    return parts


def send(text: str) -> bool:
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("[Telegram wyłączony – brak TELEGRAM_TOKEN/TELEGRAM_CHAT_ID]\n" + text)
        return False
    import requests

    ok = True
    for part in _chunks(text):
        try:
            r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                              data={"chat_id": chat, "text": part, "disable_web_page_preview": "true"}, timeout=30)
            if r.status_code != 200:
                log.error("Telegram: %s %s", r.status_code, r.text[:200])
                ok = False
        except Exception as e:  # noqa: BLE001
            log.error("Telegram: %s", e)
            ok = False
    return ok
