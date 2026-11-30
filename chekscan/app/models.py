"""Модель результату API (контракт інтерфейсу). Не збігається зі схемою виходу моделі навмисно."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from .schemas import ExtraCharge, ReceiptItem


class Meta(BaseModel):
    model: str
    template_version: str
    schema_version: int
    attempts: int


class ReceiptOut(BaseModel):
    id: str | None = None
    status: Literal["ok", "not_receipt", "unreadable"]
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
    meta: Meta
