"""Денний ліміт: USD і кількість викликів. Перевищення — AppError('budget'), не тиха робота далі."""
from __future__ import annotations

import threading
from datetime import date

from .errors import AppError


class Budget:
    def __init__(self, max_usd: float, max_calls: int, today=date.today):
        self.max_usd, self.max_calls, self._today = max_usd, max_calls, today
        self._day, self.calls, self.usd = today(), 0, 0.0
        self._lock = threading.Lock()

    def _rollover(self) -> None:
        if self._today() != self._day:
            self._day, self.calls, self.usd = self._today(), 0, 0.0

    def reserve(self) -> None:
        """Викликати ДО звернення до провайдера: ловить цикл, що викликає модель сто разів."""
        with self._lock:
            self._rollover()
            if self.calls >= self.max_calls or self.usd >= self.max_usd:
                raise AppError("budget", detail=f"calls={self.calls} usd={self.usd:.4f}")
            self.calls += 1

    def add_cost(self, usd: float) -> None:
        with self._lock:
            self.usd += usd
