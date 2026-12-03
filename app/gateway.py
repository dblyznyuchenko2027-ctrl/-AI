"""Шлюз: ліміт, повтори збоїв звʼязку, журнал виклику. Про зміст відповіді не знає."""
from __future__ import annotations

import time
import random

from .budget import Budget
from .errors import AppError
from .providers.base import LLMRequest, LLMResult
from .telemetry import log_event
from .resilience import CircuitBreaker, check_deadline, remaining_s


class Gateway:
    def __init__(self, provider, budget: Budget, retries: int = 2, backoff: float = 0.5, sleep=time.sleep,
                 breaker=None, max_attempts: int | None = None):
        self.provider, self.budget = provider, budget
        self.retries, self.backoff, self.sleep = retries, backoff, sleep
        self.breaker = breaker or CircuitBreaker("llm")
        self.max_attempts = max_attempts or retries + 1

    def complete(self, req: LLMRequest, *, purpose: str, meta: dict | None = None) -> LLMResult:
        meta = meta or {}
        for attempt in range(1, min(self.retries + 1, self.max_attempts - 1) + 2):
            check_deadline()
            self.breaker.before()
            if self.provider.billable:
                self.budget.reserve()
            try:
                res = self.provider.complete(req)
            except AppError as e:
                log_event("llm_call", ok=False, kind=e.kind, attempt=attempt, purpose=purpose,
                          provider=self.provider.name, model=req.model, **meta)
                if e.retryable:
                    self.breaker.failure(e.kind)
                else:
                    self.breaker.success()
                if e.retryable and attempt < min(self.retries + 1, self.max_attempts):
                    left = remaining_s()
                    pause = self.backoff * (2 ** (attempt - 1)) * random.uniform(0.8, 1.2)
                    pause = max(pause, e.server_retry_after or 0)
                    if left is not None and pause >= left: raise AppError("timeout", detail="deadline before retry")
                    self.sleep(pause)
                    check_deadline()
                    continue
                raise
            self.breaker.success()
            if self.provider.billable:
                self.budget.add_cost(res.cost_usd)
            log_event("llm_call", ok=True, attempt=attempt, purpose=purpose, provider=self.provider.name,
                      model=res.model, tokens_in=res.input_tokens, tokens_out=res.output_tokens,
                      cost_usd=round(res.cost_usd, 6), latency_s=round(res.latency_s, 3), **meta)
            return res
        raise AssertionError("unreachable")
