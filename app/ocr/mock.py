"""Підставний OCR: відомий текст для тестів і демо без tesseract."""
from __future__ import annotations

from .base import OcrError, OcrResult

_OK = "АТБ-Маркет\n10.11.2026\nХліб 1 x 28,50 28,50\nМолоко 2.5% 2 x 42,00 84,00\nРАЗОМ 112,50 UAH\n"
_MISMATCH = "АТБ-Маркет\nХліб 1 x 28,50 28,50\nМолоко 2.5% 2 x 42,00 84,00\nРАЗОМ 121,50 UAH\n"


class MockOcr:
    name = "mock"

    def __init__(self, mode: str = "ok"):
        self.mode, self.calls = mode, 0

    def read(self, image: bytes, mime: str) -> OcrResult:
        self.calls += 1
        if self.mode == "error":
            raise OcrError("unavailable", "mock")
        text = {"ok": _OK, "mismatch": _MISMATCH, "empty": ""}.get(self.mode, _OK)
        return OcrResult(text=text, engine=self.name, latency_s=0.01)
