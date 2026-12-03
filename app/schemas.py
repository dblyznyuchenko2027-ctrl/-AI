"""Одна модель даних: з неї схема для провайдера і нею ж перевіряється відповідь."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_NAME = "ReceiptExtraction"
SCHEMA_VERSION = 2


class ReceiptItem(BaseModel):
    # extra=forbid і поля без значень за замовчуванням → сумісність зі строгим режимом
    model_config = ConfigDict(extra="forbid")
    name: str = Field(description="Назва позиції так, як на чеку")
    quantity: float = Field(description="Кількість")
    unit_price: float = Field(description="Ціна за одиницю з чека")
    line_total: float = Field(description="Сума по рядку з чека")


class ExtraCharge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(description="Назва: сервісний збір, податок, знижка, чайові тощо")
    amount: float = Field(description="Сума зі знаком: збір і податок додатні, знижка від'ємна")


class ReceiptExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_receipt: bool = Field(description="false, якщо на фото не касовий чек")
    readable: bool = Field(description="false, якщо чек неможливо прочитати")
    merchant: str | None = Field(description="Продавець або null")
    purchase_date: str | None = Field(description="Дата YYYY-MM-DD або null")
    currency: str | None = Field(description="Код ISO 4217 або null")
    items: list[ReceiptItem] = Field(description="Позиції чека; порожній список, якщо їх немає")
    subtotal: float | None = Field(description="Сума позицій до зборів і податків, якщо надрукована, інакше null")
    extra_charges: list[ExtraCharge] = Field(description="Збори, податки, знижки поза позиціями; [] якщо немає")
    total_stated: float | None = Field(description="Фінальний підсумок до сплати з чека або null")
    missing_fields: list[str] = Field(description="Назви полів, яких бракує або які не вдалося прочитати")
    confidence: Literal["low", "medium", "high"] = Field(description="Упевненість у результаті")


def json_schema() -> dict:
    return ReceiptExtraction.model_json_schema()
