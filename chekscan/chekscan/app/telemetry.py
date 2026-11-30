"""Структурований журнал з маскуванням секретів. Контекст і зображення в журнал не пишемо."""
from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger("chekscan")

_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{10,}"),
    re.compile(r"Bearer\s+\S+"),
    re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}\b"),  # номери карток
]
_secrets: set[str] = set()


def register_secret(value: str) -> None:
    if value and len(value) >= 4:
        _secrets.add(value)


def mask(text: str) -> str:
    for s in _secrets:
        text = text.replace(s, "***")
    for p in _PATTERNS:
        text = p.sub("***", text)
    return text


def short_raw(raw: str, limit: int = 300) -> str:
    return mask(raw[:limit])


def log_event(event: str, **fields) -> None:
    line = json.dumps({"event": event, **fields}, ensure_ascii=False, default=str)
    logger.info(mask(line))
