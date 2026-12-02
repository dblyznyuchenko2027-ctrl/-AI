"""Контракт провайдера. Усе, що вище, не знає, що за ним — LLM, OCR чи mock."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class LLMRequest:
    messages: list[dict]               # формат OpenAI; content — str або список частин (text / image_url)
    model: str
    temperature: float
    max_tokens: int
    schema_name: str = ""
    response_schema: dict | None = None  # None → JSON mode (схема лише в тексті інструкції)


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0


class Provider(Protocol):
    name: str
    billable: bool  # чи списується з денного ліміту

    def complete(self, req: LLMRequest) -> LLMResult: ...
