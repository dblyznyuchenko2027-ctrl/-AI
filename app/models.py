"""Модель результату API (контракт інтерфейсу). Не збігається зі схемою виходу моделі навмисно.
Межі полів — константи нижче: їх же віддає GET /api/ui-config, тож інтерфейс не дублює числа."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .schemas import ExtraCharge, ReceiptItem

# --- межі введення: єдине місце ---
NOTE_MAX = 500
MERCHANT_MAX = 120
ITEM_NAME_MAX = 200
ITEMS_MAX = 100
ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"]

ProviderKind = Literal["main", "fallback", "cache", "mock", "recorded"]


class Meta(BaseModel):
    model: str
    template_version: str
    schema_version: int
    attempts: int
    provider_kind: ProviderKind = "main"   # заповнює сервер, а не інтерфейс


class ReceiptOut(BaseModel):
    id: str | None = None
    status: Literal["ok", "not_receipt", "unreadable"]
    # none — нічого підтверджувати; awaiting_confirmation — показано, чекає людину; confirmed — додано в журнал
    state: Literal["none", "awaiting_confirmation", "confirmed"] = "none"
    edited: bool = False                  # людина правила результат
    original: dict | None = None          # версія моделі до правок (якщо edited)
    created_at: str | None = None
    merchant: str | None = None
    purchase_date: str | None = None
    currency: str | None = None
    items: list[ReceiptItem] = []
    items_sum: float | None = None       # рахує код
    subtotal: float | None = None
    extra_charges: list[ExtraCharge] = []
    computed_total: float | None = None  # позиції + збори, рахує код
    total_stated: float | None = None
    total_matches: bool | None = None    # порівнює код
    missing_fields: list[str] = []
    checks: list[str] = []               # які перевірки змісту пройдено (сигнали з коду, не самооцінка моделі)
    meta: Meta


class PatchItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=ITEM_NAME_MAX)
    quantity: float = Field(gt=0, le=1_000_000)
    unit_price: float = Field(ge=0, le=1_000_000_000)
    line_total: float = Field(ge=0, le=1_000_000_000)


class ReceiptPatch(BaseModel):
    """Правки людини. Поля, яких немає в тілі запиту, не змінюються."""
    model_config = ConfigDict(extra="forbid")
    merchant: str | None = Field(None, max_length=MERCHANT_MAX)
    purchase_date: str | None = Field(None, max_length=10)
    currency: str | None = Field(None, max_length=3)
    total_stated: float | None = Field(None, ge=0, le=1_000_000_000)
    items: list[PatchItem] | None = Field(None, max_length=ITEMS_MAX)
