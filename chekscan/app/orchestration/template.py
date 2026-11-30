"""Шаблон інструкції як артефакт: файл із версією й параметрами генерації; підставляємо лише значення."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..errors import AppError

_PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")


@dataclass(frozen=True)
class Template:
    version: str
    model_role: str
    temperature: float
    max_tokens: int
    schema: str          # напр. ReceiptExtraction@1
    system: str
    user: str


def escape_value(value: str) -> str:
    """Недовірений текст не може закрити роздільник і вийти з блоку даних."""
    return value.replace("<<<", "< < <").replace(">>>", "> > >")


@lru_cache(maxsize=16)
def load_template(prompts_dir: str, scenario: str, version: str = "v1") -> Template:
    text = Path(prompts_dir, scenario, f"{version}.md").read_text(encoding="utf-8")
    _, header, body = text.split("---\n", 2)
    meta = dict(line.split(":", 1) for line in header.strip().splitlines())
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    system_part, user_part = body.split("## USER", 1)
    return Template(
        version=meta["version"], model_role=meta["model_role"],
        temperature=float(meta["temperature"]), max_tokens=int(meta["max_tokens"]),
        schema=meta["schema"], system=system_part.replace("## SYSTEM", "", 1).strip(), user=user_part.strip(),
    )


def render(template: Template, values: dict[str, str]) -> tuple[str, str]:
    """Один прохід: підставлене значення не розкривається вдруге як шаблон."""
    def sub(m: re.Match) -> str:
        name = m.group(1)
        if name not in values:
            raise AppError("bad_request", f"Шаблон потребує значення '{name}'", status=500)
        return escape_value(str(values[name]))

    return _PLACEHOLDER.sub(sub, template.system), _PLACEHOLDER.sub(sub, template.user)
