"""Рукою написані невалідні результати — без моделі."""
import copy
import json
from datetime import date

import pytest

from app.orchestration.validation import validate_raw
from app.providers.mock import GOOD

TOL = 0.05


def raw(**patch):
    d = copy.deepcopy(GOOD)
    d.update(patch)
    return json.dumps(d, ensure_ascii=False)


def test_good_passes():
    x, errs = validate_raw(raw(), TOL)
    assert x is not None and errs == []


def test_fenced_json_is_accepted():
    x, _ = validate_raw("```json\n" + raw() + "\n```", TOL)
    assert x is not None


@pytest.mark.parametrize("bad,expect", [
    ("{not json", "схема"),
    (raw(surprise=1), "схема"),                                      # зайве поле
    (json.dumps({k: v for k, v in GOOD.items() if k != "items"}), "схема"),  # бракує поля
    (raw(purchase_date="10.11.2026"), "YYYY-MM-DD"),                 # формат дати
    (raw(purchase_date="2999-01-01"), "майбутньому"),
    (raw(currency="грн"), "currency"),
    (raw(items=[]), "без позицій"),
    (raw(is_receipt=False), "is_receipt=false"),                     # items не порожній
    (raw(readable=False, missing_fields=[]), "missing_fields"),
    (raw(merchant=None), "missing_fields"),                          # null без пояснення
    (raw(total_stated=999.0), "не дорівнює"),                        # сума не збігається
    (raw(items=[{"name": "Хліб", "quantity": 2, "unit_price": 28.5, "line_total": 28.5}], total_stated=28.5),
     "quantity*unit_price"),
])
def test_invalid_results_are_rejected(bad, expect):
    x, errs = validate_raw(bad, TOL, today=date(2026, 11, 15))
    assert x is None and any(expect in e for e in errs), errs


def test_error_text_does_not_echo_values():
    _, errs = validate_raw(raw(confidence="СЕКРЕТНЕ_ЗНАЧЕННЯ"), TOL)
    assert errs and "СЕКРЕТНЕ_ЗНАЧЕННЯ" not in " ".join(errs)


def test_honest_refusal_is_valid():
    x, errs = validate_raw(raw(is_receipt=False, items=[], merchant=None, purchase_date=None,
                               currency=None, total_stated=None, missing_fields=[]), TOL)
    assert x is not None and errs == []


# --- реальний чек (Ichiban Sushi, IDR): збори й податок поза позиціями, валюта не надрукована ---
IDR = {
    "is_receipt": True, "readable": True, "merchant": "ICHIBAN SUSHI", "purchase_date": "2024-08-19",
    "currency": None,
    "items": [
        {"name": "Beef Teriyaki Ramen", "quantity": 1, "unit_price": 42000, "line_total": 42000},
        {"name": "Sapporo Garlic Sesame Rame", "quantity": 1, "unit_price": 39000, "line_total": 39000},
        {"name": "Katsu Roll", "quantity": 1, "unit_price": 35000, "line_total": 35000},
        {"name": "Salmon sakura", "quantity": 1, "unit_price": 35000, "line_total": 35000},
        {"name": "Spicy Creamy Namazu Roll", "quantity": 1, "unit_price": 35000, "line_total": 35000},
        {"name": "Black Current 1L", "quantity": 1, "unit_price": 37000, "line_total": 37000},
    ],
    "subtotal": 223000,
    "extra_charges": [{"name": "Service Charge", "amount": 11150}, {"name": "Tax Resto 10%", "amount": 23415}],
    "total_stated": 257565, "missing_fields": ["currency"], "confidence": "high",
}


def test_receipt_with_service_and_tax_is_valid():
    x, errs = validate_raw(json.dumps(IDR), TOL, today=date(2026, 11, 15))
    assert x is not None and errs == []


def test_fees_forgotten_are_caught():
    bad = {**IDR, "extra_charges": []}                      # модель пропустила збори
    x, errs = validate_raw(json.dumps(bad), TOL, today=date(2026, 11, 15))
    assert x is None and any("total_stated" in e for e in errs)


def test_subtotal_mismatch_is_caught():
    x, errs = validate_raw(json.dumps({**IDR, "subtotal": 200000}), TOL, today=date(2026, 11, 15))
    assert x is None and any("subtotal" in e for e in errs)


def test_discount_as_negative_charge_is_valid():
    d = {**IDR, "extra_charges": [{"name": "Discount", "amount": -23000}], "total_stated": 200000}
    x, errs = validate_raw(json.dumps(d), TOL, today=date(2026, 11, 15))
    assert x is not None, errs
