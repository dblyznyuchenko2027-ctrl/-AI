"""Крок OCR (етап 3). Дві частини: прочитати фото ДО моделі (текст піде в контекст як підказка) і
звірити результат моделі з числами OCR ПІСЛЯ валідації. OCR не вирішує, що правильно: він лише дає
незалежне читання цифр, а розбіжність — сигнал людині. Збій OCR не зупиняє сценарій."""
from __future__ import annotations

import time

from ..models import OcrInfo, ReceiptOut
from ..ocr.amounts import contains_amount, find_amounts
from ..ocr.base import OcrError
from ..telemetry import log_event

OCR_TEXT_MAX_CHARS = 20_000


def run_ocr(engine, image: bytes, mime: str) -> tuple[OcrInfo | None, str]:
    """(інфо, текст). engine=None → (None, ''): етап 3 вимкнено, поведінка як на етапі 2."""
    if engine is None:
        log_event("pipeline_stage", stage="ocr", status="skipped")
        return None, ""
    t0 = time.monotonic()
    try:
        res = engine.read(image, mime)
    except OcrError as e:
        log_event("ocr", ok=False, engine=engine.name, kind=e.kind)       # без тексту й без вмісту фото
        log_event("pipeline_stage", stage="ocr", status="failed")
        return OcrInfo(engine=engine.name, status="failed"), ""
    except Exception as e:  # будь-який збій рушія не має валити запит
        log_event("ocr", ok=False, engine=engine.name, kind="internal", type=type(e).__name__)
        log_event("pipeline_stage", stage="ocr", status="failed")
        return OcrInfo(engine=engine.name, status="failed"), ""
    text = (res.text or "").strip()[:OCR_TEXT_MAX_CHARS]
    latency = round(time.monotonic() - t0, 3)
    log_event("ocr", ok=True, engine=engine.name, chars=len(text), latency_s=latency)
    log_event("pipeline_stage", stage="ocr", status="ok" if text else "empty", duration_s=latency)
    return OcrInfo(engine=engine.name, status="used" if text else "empty", latency_s=latency), text


def apply_ocr_check(result: ReceiptOut, info: OcrInfo | None, text: str, tol: float) -> ReceiptOut:
    """Додає до результату `ocr` і, якщо підсумок знайдено серед чисел OCR, позначку ocr_total_found."""
    if info is None:
        return result
    if result.status != "ok" or info.status != "used":
        return result.model_copy(update={"ocr": info})
    amounts = find_amounts(text)
    if not amounts:
        return result.model_copy(update={"ocr": info})  # цифр немає — звірити нічим, це не «розбіжність»
    total_found = contains_amount(amounts, result.total_stated, tol) if result.total_stated is not None else None
    lines_found = sum(1 for i in result.items if contains_amount(amounts, i.line_total, tol))
    info = info.model_copy(update={"total_found": total_found, "lines_found": lines_found,
                                   "lines_total": len(result.items)})
    checks = result.checks + ["ocr_total_found"] if total_found else result.checks
    return result.model_copy(update={"ocr": info, "checks": checks})
