"""Структурований журнал з маскуванням секретів. Контекст і зображення в журнал не пишемо."""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
from pathlib import Path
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


_ALLOWED = {"request_id", "kind", "status", "type", "provider", "model", "purpose", "attempt", "ok",
            "tokens_in", "tokens_out", "cost_usd", "latency_s", "template_version", "schema",
            "validation_attempt", "errors", "dependency", "failures", "cooldown_s", "cache_hit",
            "stage", "duration_s", "owner_hash", "retry_after", "fallback", "event_id", "engine", "chars", "source", "currency", "status", "cache_hit"}

def configure_jsonl(path: str) -> None:
    """Окремий JSONL з ротацією; шлях за замовчуванням поза репозиторієм."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    if any(getattr(h, "baseFilename", None) == str(Path(path).resolve()) for h in logger.handlers):
        return
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s")); logger.addHandler(handler)
    logger.setLevel(logging.INFO)

def log_event(event: str, **fields) -> None:
    from .resilience import request_id_var
    safe = {k: v for k, v in fields.items() if k in _ALLOWED}
    safe["request_id"] = safe.get("request_id") or request_id_var.get()
    line = json.dumps({"event": event, **safe}, ensure_ascii=False, default=str)
    logger.info(mask(line))
