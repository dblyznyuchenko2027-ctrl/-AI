"""Підставний провайдер: повертає заготовлене. Перевіряє застосунок, а не модель."""
from __future__ import annotations

import copy
import json

from ..errors import AppError
from .base import LLMRequest, LLMResult

GOOD = {
    "is_receipt": True, "readable": True, "merchant": "АТБ-Маркет",
    "purchase_date": "2026-11-10", "currency": "UAH",
    "items": [
        {"name": "Хліб", "quantity": 1, "unit_price": 28.5, "line_total": 28.5},
        {"name": "Молоко 2.5%", "quantity": 2, "unit_price": 42.0, "line_total": 84.0},
    ],
    "subtotal": 112.5, "extra_charges": [],
    "total_stated": 112.5, "missing_fields": [], "confidence": "high",
}


class MockProvider:
    name = "mock"
    billable = False

    def __init__(self, mode: str = "ok"):
        self.mode, self.calls = mode, 0

    def _body(self, mode: str) -> str:
        d = copy.deepcopy(GOOD)
        if mode == "invalid_json":
            return "{not json"
        if mode == "bad_sum":
            d["total_stated"] = 999.0
        elif mode == "usd":  # чек в іноземній валюті: на етапі 3 показує суму в гривнях за курсом
            d["currency"] = "USD"
        elif mode == "extra_field":
            d["surprise"] = 1
        elif mode == "not_receipt":
            d.update(is_receipt=False, readable=True, merchant=None, purchase_date=None,
                     currency=None, items=[], subtotal=None, total_stated=None, missing_fields=[])
        elif mode == "unreadable":
            d.update(readable=False, merchant=None, purchase_date=None, currency=None, items=[],
                     subtotal=None, total_stated=None, missing_fields=["merchant", "items", "total_stated"], confidence="low")
        return json.dumps(d, ensure_ascii=False)

    def complete(self, req: LLMRequest) -> LLMResult:
        self.calls += 1
        mode = self.mode
        if mode == "bad_then_ok":
            mode = "bad_sum" if self.calls == 1 else "ok"
        if mode == "error_timeout":
            raise AppError("timeout", detail="mock")
        if mode == "error_unavailable":
            raise AppError("unavailable", detail="mock")
        return LLMResult(text=self._body(mode), model=req.model, input_tokens=1000, output_tokens=150)
