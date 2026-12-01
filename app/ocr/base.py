"""Контракт OCR-рушія. Усе, що вище, не знає, tesseract це чи підставний рушій.
OCR — додатковий крок: його збій не зупиняє розпізнавання (деградація до «лише модель»)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class OcrError(Exception):
    """Збій OCR. kind: unavailable | timeout | bad_image | internal. Текст — лише для журналу."""

    def __init__(self, kind: str, detail: str = ""):
        self.kind, self.detail = kind, detail
        super().__init__(f"{kind}: {detail}")


@dataclass
class OcrResult:
    text: str
    engine: str
    latency_s: float = 0.0


class OcrEngine(Protocol):
    name: str

    def read(self, image: bytes, mime: str) -> OcrResult: ...
