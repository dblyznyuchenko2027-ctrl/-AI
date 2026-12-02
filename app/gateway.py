"""Шлюз: ліміт, повтори збоїв звʼязку, журнал виклику. Про зміст відповіді не знає."""
from __future__ import annotations

import time

from .budget import Budget
from .errors import AppError
from .providers.base import LLMRequest, LLMResult
from .telemetry import log_event


class Gateway:
    def __init__(self, provider, budget: Budget, retries: int = 2, backoff: float = 0.5, sleep=time.sleep):
        self.provider, self.budget = provider, budget
        self.retries, self.backoff, self.sleep = retries, backoff, sleep

    def complete(self, req: LLMRequest, *, purpose: str, meta: dict | None = None) -> LLMResult:
        meta = meta or {}
        for attempt in range(1, self.retries + 2):
            if self.provider.billable:
                self.budget.reserve()
            try:
                res = self.provider.complete(req)
            except AppError as e:
                log_event("llm_call", ok=False, kind=e.kind, attempt=attempt, purpose=purpose,
                          provider=self.provider.name, model=req.model, **meta)
                if e.retryable and attempt <= self.retries:
                    self.sleep(self.backoff * 2 ** (attempt - 1))
                    continue
                raise
            if self.provider.billable:
                self.budget.add_cost(res.cost_usd)
            log_event("llm_call", ok=True, attempt=attempt, purpose=purpose, provider=self.provider.name,
                      model=res.model, tokens_in=res.input_tokens, tokens_out=res.output_tokens,
                      cost_usd=round(res.cost_usd, 6), latency_s=round(res.latency_s, 3), **meta)
            return res
        raise AssertionError("unreachable")
