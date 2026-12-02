"""Основний сценарій: контекст → шаблон → шлюз → валідація → (1 повтор) → модель результату."""
from __future__ import annotations

from dataclasses import replace
import time

from ..errors import AppError
from ..gateway import Gateway
from ..models import Meta, ReceiptOut
from ..providers.base import LLMRequest
from ..schemas import SCHEMA_NAME, SCHEMA_VERSION, ReceiptExtraction, json_schema
from ..telemetry import log_event, short_raw
from .context import build_context
from .ocr_step import apply_ocr_check, run_ocr
from .template import load_template
from .validation import validate_raw

SCENARIO = "receipt_extract"
TEMPLATE_VERSION = "v2"
TEMPLATE_VERSION_OCR = "v3"  # з блоком «підказка OCR»; обирається конфігурацією, а не запитом
PROVIDER_KIND = {"mock": "mock", "recorded": "recorded", "openai_compat": "main"}  # fallback/cache — коли зʼявляться
MAX_ATTEMPTS = 2  # перша спроба + один повтор після невалідної відповіді; не «доки не пройде»


def _retry_request(req: LLMRequest, raw: str, errors: list[str]) -> LLMRequest:
    fix = "Відповідь не пройшла перевірку:\n- " + "\n- ".join(errors) + "\nВиправ і поверни лише JSON за тією ж схемою."
    return replace(req, messages=req.messages + [
        {"role": "assistant", "content": raw[:1500]},
        {"role": "user", "content": fix},
    ])


def to_result(x: ReceiptExtraction, meta: Meta, tol: float) -> ReceiptOut:
    if not x.is_receipt:
        return ReceiptOut(status="not_receipt", meta=meta)
    if not x.readable:
        return ReceiptOut(status="unreadable", missing_fields=x.missing_fields, meta=meta)
    items_sum = round(sum(i.line_total for i in x.items), 2)  # сума — код, не модель
    computed = round(items_sum + sum(c.amount for c in x.extra_charges), 2)
    matches = None if x.total_stated is None else abs(computed - x.total_stated) <= tol
    # сюди потрапляють лише результати, що пройшли validate_raw, тож три перші перевірки виконано
    checks = ["schema", "rules", "line_arithmetic"]
    if x.subtotal is not None:
        checks.append("subtotal_matches")
    if matches:
        checks.append("total_matches")
    return ReceiptOut(status="ok", merchant=x.merchant, purchase_date=x.purchase_date, currency=x.currency,
                      items=x.items, items_sum=items_sum, subtotal=x.subtotal, extra_charges=x.extra_charges,
                      computed_total=computed, total_stated=x.total_stated, total_matches=matches,
                      missing_fields=x.missing_fields, checks=checks, meta=meta)


def extract_receipt(image: bytes, mime: str, note: str, *, gateway: Gateway, settings, ocr=None) -> ReceiptOut:
    """ocr=None → етап 2 без змін. Порядок кроків: OCR → контекст → модель → валідація → звірка з OCR."""
    ocr_info, ocr_text = run_ocr(ocr, image, mime)
    tpl = load_template(settings.prompts_dir, SCENARIO, TEMPLATE_VERSION_OCR if ocr is not None else TEMPLATE_VERSION)
    schema = json_schema() if settings.structured_mode == "json_schema" else None
    ctx = build_context(tpl, image, mime, note, settings, schema, ocr_text=ocr_text)
    log_event("pipeline_stage", stage="context", status="ok")
    req = LLMRequest(messages=ctx.messages, model=settings.llm_model, temperature=tpl.temperature,
                     max_tokens=tpl.max_tokens, schema_name=SCHEMA_NAME, response_schema=schema)
    meta_log = {"template_version": tpl.version, "schema": tpl.schema, "context": ctx.composition}

    errors: list[str] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        res = gateway.complete(req, purpose="extract", meta={**meta_log, "validation_attempt": attempt})
        validation_started = time.perf_counter()
        extraction, errors = validate_raw(res.text, settings.sum_tolerance)
        log_event("pipeline_stage", stage="validation", status="ok" if extraction is not None else "failed",
                  duration_s=round(time.perf_counter() - validation_started, 3), validation_attempt=attempt)
        if extraction is not None:
            meta = Meta(model=res.model, template_version=tpl.version, schema_version=SCHEMA_VERSION, attempts=attempt,
                        provider_kind=PROVIDER_KIND.get(gateway.provider.name, "main"))
            result = to_result(extraction, meta, settings.sum_tolerance)
            return apply_ocr_check(result, ocr_info, ocr_text, settings.sum_tolerance)
        log_event("validation_failed", attempt=attempt, errors=errors, raw=short_raw(res.text))
        if attempt < MAX_ATTEMPTS:
            req = _retry_request(req, res.text, errors)
    raise AppError("invalid_output", detail="; ".join(errors)[:500])
