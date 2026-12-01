"""Збирання контексту кодом: шари, бюджет у токенах, правило скорочення, склад — у журнал (без вмісту)."""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass

from ..errors import AppError
from .template import Template, render


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 3)  # груба оцінка для кирилиці; точні числа — з usage відповіді


def truncate_tokens(text: str, limit: int) -> tuple[str, bool]:
    """Правило скорочення для примітки: лишаємо початок, відрізаємо хвіст."""
    if estimate_tokens(text) <= limit:
        return text, False
    return text[: limit * 3], True


@dataclass
class Context:
    messages: list[dict]
    composition: list[dict]  # склад для журналу: джерело, версія, розмір — без вмісту


def build_context(tpl: Template, image: bytes, mime: str, note: str, settings,
                  response_schema: dict | None, ocr_text: str = "") -> Context:
    note, truncated = truncate_tokens((note or "").strip() or "(немає)", settings.ctx_note_max_tokens)
    # етап 3: текст OCR — ще один недовірений шар (на чеку може бути текст-ін'єкція), у тих самих роздільниках
    ocr_block, ocr_truncated = truncate_tokens((ocr_text or "").strip() or "(немає)", settings.ctx_ocr_max_tokens)
    # строга схема йде через response_format і в текст не дублюється;
    # у режимі JSON mode схема лише в тексті (джерело істини те саме — pydantic-модель)
    hint = ""
    if response_schema is None:
        hint = "Схема JSON-відповіді (усі поля обовʼязкові):\n" + json.dumps(_schema_for_text(), ensure_ascii=False)

    system, user = render(tpl, {"schema_hint": hint, "note": note, "ocr": ocr_block})
    sys_tokens = estimate_tokens(system)
    if sys_tokens > settings.ctx_system_max_tokens:
        raise AppError("bad_request", "Системна інструкція перевищує бюджет контексту", status=500,
                       detail=f"{sys_tokens}>{settings.ctx_system_max_tokens}")

    data_url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
    messages = [
        {"role": "system", "content": system},  # стала частина — попереду (кешується)
        {"role": "user", "content": [
            {"type": "text", "text": user},      # змінна частина: недовірена примітка в роздільниках
            {"type": "image_url", "image_url": {"url": data_url}},
        ]},
    ]
    composition = [
        {"source": "system_instruction", "version": tpl.version, "tokens": sys_tokens},
        {"source": "user_note", "trust": "untrusted", "tokens": estimate_tokens(note), "truncated": truncated},
        {"source": "image", "trust": "untrusted", "bytes": len(image), "tokens": settings.image_tokens_estimate},
        {"source": "reserve_for_answer", "tokens": tpl.max_tokens},
    ]
    if (ocr_text or "").strip():
        composition.insert(2, {"source": "ocr_text", "trust": "untrusted", "tokens": estimate_tokens(ocr_block),
                               "truncated": ocr_truncated})
    return Context(messages=messages, composition=composition)


def _schema_for_text() -> dict:
    from ..schemas import json_schema  # імпорт тут, щоб модуль працював без pydantic у простих тестах
    return json_schema()
