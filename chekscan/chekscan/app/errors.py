"""Єдиний формат помилок. Вид → (HTTP-статус, retryable). Обґрунтування — docs/decisions.md."""
from __future__ import annotations

_TABLE = {
    "invalid_input": (400, False),
    "not_found": (404, False),
    "timeout": (504, True),
    "rate_limit": (429, True),
    "unavailable": (503, True),
    "auth": (502, False),          # наш ключ — не провина користувача
    "bad_request": (502, False),
    "invalid_output": (502, False),  # вхід правильний, збій на нашому боці
    "budget": (503, False),
    "recording_missing": (500, False),
}

_HUMAN = {
    "invalid_input": "Некоректний файл або дані запиту.",
    "not_found": "Запис не знайдено.",
    "timeout": "Сервіс розпізнавання відповідає надто довго. Спробуйте ще раз.",
    "rate_limit": "Забагато запитів до сервісу розпізнавання. Спробуйте за хвилину.",
    "unavailable": "Сервіс розпізнавання тимчасово недоступний.",
    "auth": "Сервіс розпізнавання налаштовано неправильно. Це не ваша помилка.",
    "bad_request": "Сервіс розпізнавання відхилив запит. Це не ваша помилка.",
    "invalid_output": "Не вдалося надійно розпізнати чек. Спробуйте зробити чіткіше фото.",
    "budget": "Денний ліміт розпізнавань вичерпано. Спробуйте завтра.",
    "recording_missing": "Для цього запиту немає запису (режим replay).",
}


class AppError(Exception):
    def __init__(self, kind: str, message: str | None = None, *, detail: str = "", status: int | None = None):
        self.kind = kind
        self.message = message or _HUMAN[kind]
        self.detail = detail  # лише для журналу, у відповідь не йде
        self.status = status or _TABLE[kind][0]
        self.retryable = _TABLE[kind][1]
        super().__init__(self.message)

    def payload(self, request_id: str) -> dict:
        return {"error": {"kind": self.kind, "message": self.message,
                          "retryable": self.retryable, "request_id": request_id}}
