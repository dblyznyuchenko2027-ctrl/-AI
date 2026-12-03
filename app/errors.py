"""Єдиний формат помилок. Вид → (HTTP-статус, retryable). Обґрунтування — docs/decisions.md."""
from __future__ import annotations

_TABLE = {
    "invalid_input": (400, False),
    "not_found": (404, False),
    "conflict": (409, False),        # дія неможлива в поточному стані результату (напр. уже підтверджено)
    "timeout": (504, True),
    "rate_limit": (429, True),
    "unavailable": (503, True),
    "auth": (502, False),          # наш ключ — не провина користувача
    "bad_request": (502, False),
    "invalid_output": (502, False),  # вхід правильний, збій на нашому боці
    "budget": (503, False),
    "recording_missing": (500, False),
    "user_rate_limit": (429, False),
    "internal": (500, False),
}

# Скільки секунд радимо почекати перед повтором (заголовок Retry-After і поле retry_after)
_RETRY_AFTER = {"rate_limit": 60, "timeout": 10, "unavailable": 30}

_HUMAN = {
    "invalid_input": "Некоректний файл або дані запиту.",
    "not_found": "Запис не знайдено.",
    "conflict": "Ця дія зараз неможлива: чек уже підтверджено або не потребує підтвердження.",
    "timeout": "Сервіс розпізнавання відповідає надто довго. Спробуйте ще раз.",
    "rate_limit": "Забагато запитів до сервісу розпізнавання. Спробуйте за хвилину.",
    "unavailable": "Сервіс розпізнавання тимчасово недоступний.",
    "auth": "Сервіс розпізнавання налаштовано неправильно. Це не ваша помилка.",
    "bad_request": "Сервіс розпізнавання відхилив запит. Це не ваша помилка.",
    "invalid_output": "Не вдалося надійно розпізнати чек. Спробуйте зробити чіткіше фото.",
    "budget": "Денний ліміт розпізнавань вичерпано. Спробуйте завтра.",
    "recording_missing": "Для цього запиту немає запису (режим replay).",
    "user_rate_limit": "Ви надіслали забагато запитів. Зачекайте й повторіть.",
    "internal": "Внутрішня помилка.",
}


class AppError(Exception):
    def __init__(self, kind: str, message: str | None = None, *, detail: str = "", status: int | None = None,
                 fields: list[dict] | None = None, retry_after: int | None = None, server_retry_after: int | None = None):
        self.kind = kind
        self.message = message or _HUMAN[kind]
        self.detail = detail  # лише для журналу, у відповідь не йде
        self.status = status or _TABLE[kind][0]
        self.retryable = _TABLE[kind][1]
        self.retry_after = retry_after if retry_after is not None else _RETRY_AFTER.get(kind)
        self.server_retry_after = server_retry_after
        self.fields = fields or []  # [{"field": "note", "message": "..."}] — для показу біля полів
        super().__init__(self.message)

    def payload(self, request_id: str) -> dict:
        err = {"kind": self.kind, "message": self.message, "retryable": self.retryable, "request_id": request_id}
        if self.fields:
            err["fields"] = self.fields
        if self.retry_after:
            err["retry_after"] = self.retry_after
        return {"error": err}
