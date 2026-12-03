"""Етап 3: суми з тексту OCR. Чисті функції — без моделі, без tesseract, без мережі."""
from app.ocr.amounts import candidates, contains_amount, find_amounts


def test_plain_and_decimal():
    assert candidates("28.50") == {28.5}
    assert candidates("112,50") == {112.5}
    assert candidates("2026") == {2026.0}


def test_thousands_with_spaces_and_mixed_separators():
    assert candidates("223 000") == {223000.0}
    assert candidates("1.234,56") == {1234.56}
    assert candidates("1,234.56") == {1234.56}
    assert candidates("1,234,567") == {1234567.0}


def test_ambiguous_three_digits_gives_both_readings():
    # знахідка чека Ichiban (IDR): «257.565» — це 257 565, але сам запис цього не каже
    assert candidates("257.565") == {257.565, 257565.0}


def test_not_amounts():
    assert candidates("10.11.2026") == set()       # дата
    assert candidates("1,23,456") == set()          # неправильні групи
    assert find_amounts("") == [] and find_amounts(None) == []


def test_find_amounts_on_receipt_text():
    text = "Subtotal 223.000\nService 11.150\nTax Resto 10% 23415\nTotal 257.565\nPrinted Aug 19, 2024"
    a = find_amounts(text)
    assert contains_amount(a, 257565.0, 0.05) and contains_amount(a, 223000.0, 0.05)
    assert contains_amount(a, 23415.0, 0.05)
    assert not contains_amount(a, 257566.0, 0.05)    # одна цифра інакше — не збіг


def test_contains_amount_handles_none_and_tolerance():
    assert contains_amount([112.5], None, 0.05) is False
    assert contains_amount([112.5], 112.54, 0.05) is True
    assert contains_amount([112.5], 112.6, 0.05) is False
