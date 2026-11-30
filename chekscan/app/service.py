"""Прикладний сервіс: перевірка файлу до виклику моделі, сценарій, збереження. Сирий текст моделі сюди не доходить."""
from __future__ import annotations

from .errors import AppError
from .models import ReceiptOut
from .orchestration.scenario import extract_receipt
from .repo import Repo


def sniff_mime(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class ReceiptService:
    def __init__(self, gateway, settings, repo: Repo):
        self.gateway, self.settings, self.repo = gateway, settings, repo

    def process(self, data: bytes, note: str, owner_id: str) -> ReceiptOut:
        if not data:
            raise AppError("invalid_input", "Файл порожній.")
        if len(data) > self.settings.max_image_bytes:
            raise AppError("invalid_input", "Файл завеликий.", status=413)
        mime = sniff_mime(data)  # за вмістом, а не за іменем чи заголовком
        if mime is None:
            raise AppError("invalid_input", "Потрібне зображення JPEG, PNG або WebP.", status=415)
        result = extract_receipt(data, mime, (note or "")[:2000], gateway=self.gateway, settings=self.settings)
        return result.model_copy(update={"id": self.repo.save(owner_id, result)})

    def get(self, rid: str, owner_id: str) -> ReceiptOut:
        return self.repo.get(rid, owner_id)
