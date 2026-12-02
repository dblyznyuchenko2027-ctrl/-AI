
"""Єдине місце, що знає SDK. Хмара чи локальна модель відрізняються лише base_url і model."""
from __future__ import annotations

import time

from ..errors import AppError
from .base import LLMRequest, LLMResult
from ..resilience import remaining_s, check_deadline


def _translate(exc: Exception) -> AppError:
    import openai

    if isinstance(exc, openai.APITimeoutError):
        return AppError("timeout", detail=type(exc).__name__)
    if isinstance(exc, openai.RateLimitError):
        retry_after = None
        try:
            value = exc.response.headers.get("retry-after")
            retry_after = max(0, int(float(value))) if value else None
        except (ValueError, TypeError):
            pass
        return AppError("rate_limit", detail=type(exc).__name__, server_retry_after=retry_after)
    if isinstance(exc, (openai.APIConnectionError, openai.InternalServerError)):
        return AppError("unavailable", detail=type(exc).__name__)
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return AppError("auth", detail=type(exc).__name__)
    if isinstance(exc, openai.BadRequestError):
        print("GEMINI ERROR:", str(exc)[:500], flush=True)
        return AppError("bad_request", detail=str(exc)[:300])
    if isinstance(exc, openai.APIStatusError):
        return AppError("unavailable" if exc.status_code >= 500 else "bad_request", detail=type(exc).__name__)
    return AppError("unavailable", detail=type(exc).__name__)


class OpenAICompatProvider:
    name = "openai_compat"
    billable = True

    def __init__(self, settings):
        from openai import OpenAI
        import httpx2

        self._s = settings
        timeout = httpx2.Timeout(
            settings.read_timeout_s,
            connect=settings.connect_timeout_s
        )
        self._client = OpenAI(
            base_url=settings.llm_base_url or None,
            api_key=settings.llm_api_key or "none",
            timeout=timeout,
            max_retries=0
        )

    def complete(self, req: LLMRequest) -> LLMResult:
        kwargs = dict(
            model=req.model,
            messages=req.messages,
            temperature=req.temperature,
            max_tokens=req.max_tokens
        )

        if req.response_schema is not None:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": req.schema_name,
                    "schema": req.response_schema,
                    "strict": True
                }
            }
        else:
            kwargs["response_format"] = {"type": "json_object"}

        t0 = time.perf_counter()
        check_deadline()
        left = remaining_s()

        if left is not None:
            import httpx2
            kwargs["timeout"] = httpx2.Timeout(
                min(self._s.read_timeout_s, left),
                connect=min(self._s.connect_timeout_s, left)
            )
        try:
                      resp = self._client.chat.completions.create(**kwargs)
        except Exception as exc:  # noqa: BLE001
            print("GEMINI ERROR TYPE:", type(exc).__name__, flush=True)
            print("GEMINI ERROR DETAILS:", str(exc)[:1000], flush=True)
            if hasattr(exc, "request"):
                print("GEMINI REQUEST URL:", exc.request.url, flush=True)
            if hasattr(exc, "response"):
                print("GEMINI RESPONSE BODY:", exc.response.text[:1000], flush=True)
            raise _translate(exc) from None

        usage = resp.usage  
        tin = getattr(usage, "prompt_tokens", 0) or 0
        tout = getattr(usage, "completion_tokens", 0) or 0
        cost = (
            tin * self._s.price_in_per_1m +
            tout * self._s.price_out_per_1m
        ) / 1_000_000

        text = resp.choices[0].message.content or ""

        return LLMResult(
            text=text,
            model=resp.model or req.model,
            input_tokens=tin,
            output_tokens=tout,
            cost_usd=cost,
            latency_s=time.perf_counter() - t0
        )
