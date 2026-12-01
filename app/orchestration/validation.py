"""Шари перевірки від дешевих до дорогих: схема → правила → зміст. Детермінований код, тестується без моделі."""
from __future__ import annotations

import re
from datetime import date, timedelta

from pydantic import ValidationError

from ..schemas import ReceiptExtraction

_CUR = re.compile(r"^[A-Z]{3}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CRITICAL = ("merchant", "purchase_date", "currency", "total_stated")


def _strip_fences(raw: str) -> str:
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    return s


def check_schema(raw: str) -> tuple[ReceiptExtraction | None, list[str]]:
    try:
        return ReceiptExtraction.model_validate_json(_strip_fences(raw)), []
    except ValidationError as e:
        # лише шлях і тип помилки: значення (можливі персональні дані) в текст помилки не беремо
        return None, [f"схема: поле {'.'.join(map(str, err['loc'])) or '<корінь>'}: {err['msg']}"
                      for err in e.errors()[:5]]


def check_rules(x: ReceiptExtraction, today: date | None = None) -> list[str]:
    today = today or date.today()
    errs: list[str] = []
    if x.purchase_date is not None:
        if not _DATE.match(x.purchase_date):
            errs.append("правило: purchase_date має бути у форматі YYYY-MM-DD")
        else:
            try:
                d = date.fromisoformat(x.purchase_date)
                if d > today + timedelta(days=1):
                    errs.append("правило: purchase_date у майбутньому")
                elif d.year < 2000:
                    errs.append("правило: purchase_date раніше 2000 року")
            except ValueError:
                errs.append("правило: purchase_date не є існуючою датою")
    if x.currency is not None and not _CUR.match(x.currency):
        errs.append("правило: currency має бути кодом ISO 4217 (три великі латинські літери)")
    for i, it in enumerate(x.items):
        if it.quantity <= 0 or it.unit_price < 0 or it.line_total < 0:
            errs.append(f"правило: позиція {i}: quantity>0, unit_price>=0, line_total>=0")
    if not x.is_receipt and x.items:
        errs.append("правило: is_receipt=false, але items не порожній")
    if x.is_receipt and not x.readable and not x.missing_fields:
        errs.append("правило: readable=false, але missing_fields порожній")
    if x.is_receipt and x.readable:
        if not x.items:
            errs.append("правило: читабельний чек без позицій; якщо їх не видно, readable=false")
        for f in _CRITICAL:
            if getattr(x, f) is None and f not in x.missing_fields:
                errs.append(f"правило: {f}=null, але його немає в missing_fields")
    return errs


def check_content(x: ReceiptExtraction, tol: float) -> list[str]:
    """Перевірки змісту: арифметику чека рахує код, а не модель."""
    if not (x.is_receipt and x.readable):
        return []
    errs: list[str] = []
    for i, it in enumerate(x.items):
        expected = it.quantity * it.unit_price
        if abs(expected - it.line_total) > max(tol, 0.01 * it.line_total):
            errs.append(f"зміст: позиція {i}: quantity*unit_price={expected:.2f}, але line_total={it.line_total}")
    items_sum = sum(it.line_total for it in x.items)
    if x.subtotal is not None and x.items and abs(items_sum - x.subtotal) > tol:
        errs.append(f"зміст: сума позицій {items_sum:.2f} не дорівнює subtotal={x.subtotal}")
    if x.total_stated is not None and x.items:
        computed = items_sum + sum(c.amount for c in x.extra_charges)
        if abs(computed - x.total_stated) > tol:
            errs.append(f"зміст: позиції+збори={computed:.2f} не дорівнює total_stated={x.total_stated}")
    return errs


def validate_raw(raw: str, tol: float, today: date | None = None) -> tuple[ReceiptExtraction | None, list[str]]:
    x, errs = check_schema(raw)
    if x is None:
        return None, errs
    errs = check_rules(x, today)
    if errs:
        return None, errs
    errs = check_content(x, tol)
    return (None, errs) if errs else (x, [])
