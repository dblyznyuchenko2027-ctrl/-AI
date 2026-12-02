"""Збагачення зовнішнім API (етап 3): сума чека в гривнях за курсом НБУ. Рахує код, не модель.
Довідкова дія: будь-який збій дає fx.status і порожню суму, але чек усе одно розпізнано й може бути підтверджено."""
from __future__ import annotations

from datetime import date

from ..external.fx import ExternalError
from ..models import FxInfo, ReceiptOut
from ..telemetry import log_event


def enrich_fx(result: ReceiptOut, fx) -> ReceiptOut:
    """fx=None → зовнішній API вимкнено, результат без змін. Викликається і після створення, і після правки людини."""
    if fx is None or result.status != "ok":
        return result
    total, cur, d = result.total_stated, result.currency, result.purchase_date
    if total is None or not cur or not d:
        log_event("pipeline_stage", stage="fx", status="skipped")
        return result.model_copy(update={"fx": FxInfo(status="skipped"), "total_uah": None})
    if cur == "UAH":
        log_event("pipeline_stage", stage="fx", status="not_needed")
        return result.model_copy(update={"fx": FxInfo(status="not_needed"), "total_uah": total})
    try:
        q = fx.rate(cur, date.fromisoformat(d))
    except (ExternalError, ValueError) as e:
        kind = getattr(e, "kind", "bad_date")
        log_event("fx_call", ok=False, source=fx.name, kind=kind, currency=cur)
        log_event("pipeline_stage", stage="fx", status="failed")
        status = "no_rate" if kind == "no_rate" else "unavailable"
        return result.model_copy(update={"fx": FxInfo(status=status), "total_uah": None})
    log_event("fx_call", ok=True, source=q.source, currency=cur)
    log_event("pipeline_stage", stage="fx", status="ok")
    return result.model_copy(update={
        "fx": FxInfo(status="ok", rate=q.rate, rate_date=q.rate_date.isoformat(), source=q.source),
        "total_uah": round(total * q.rate, 2)})
