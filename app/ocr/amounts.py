"""Суми з тексту OCR. Чисті функції без залежностей — тестуються без моделі й без tesseract.
Формат чека невідомий: «257.565» — це 257565 (тисячі) чи 257,565 (дроби)? Тому для неоднозначного запису
повертаємо обидва прочитання, а звіряння з сумою від моделі шукає збіг серед усіх."""
from __future__ import annotations

import re

# 1) група з пробілами/апострофами: 223 000, 1 234,56; 2) звичайне число з крапками/комами
_NUMBER = re.compile(r"(?<![\w.,])(?:\d{1,3}(?:[ \u00a0'’]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)*)(?![\w])")


def candidates(token: str) -> set[float]:
    """Можливі числові значення одного запису. Порожня множина, якщо запис не схожий на суму."""
    s = re.sub(r"[ \u00a0'’]", "", token)
    if not s or not s[0].isdigit():
        return set()
    seps = [c for c in s if c in ".,"]
    try:
        if not seps:
            return {float(s)}
        if "." in s and "," in s:                       # 1.234,56 або 1,234.56: десятковий — останній
            dec = max(s.rfind("."), s.rfind(","))
            return {float(s[:dec].replace(".", "").replace(",", "") + "." + s[dec + 1:])}
        sep = seps[0]
        parts = s.split(sep)
        if len(seps) > 1:                               # 1,234,567 або 1.234.567: лише тисячі
            return {float("".join(parts))} if all(len(p) == 3 for p in parts[1:]) else set()
        tail = parts[1]
        if len(tail) in (1, 2):
            return {float(parts[0] + "." + tail)}
        if len(tail) == 3:                              # неоднозначно: 257.565 → 257565 або 257.565
            return {float(parts[0] + tail), float(parts[0] + "." + tail)}
        return {float(parts[0] + "." + tail)}
    except ValueError:
        return set()


def find_amounts(text: str) -> list[float]:
    out: set[float] = set()
    for m in _NUMBER.finditer(text or ""):
        out |= {round(v, 2) for v in candidates(m.group(0)) if v > 0}
    return sorted(out)


def contains_amount(amounts: list[float], value: float | None, tol: float) -> bool:
    return value is not None and any(abs(a - value) <= tol for a in amounts)
