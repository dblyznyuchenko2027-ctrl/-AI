"""Зовнішній API (етап 3): офіційний курс НБУ, щоб показати суму чека в гривнях.
Назовні йде лише код валюти й дата — зображення, позиції, продавець і примітка не йдуть нікуди.
Сума в гривнях — довідкове збагачення: збій цього кроку не зупиняє розпізнавання (див. orchestration/enrich.py).
Тільки стандартна бібліотека: нових залежностей немає."""
from __future__ import annotations

import json
import re
import socket
import threading
import time
import random
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Callable, Protocol

from ..telemetry import log_event
from ..resilience import remaining_s, check_deadline, CircuitBreaker

NBU_URL = "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange"
_CUR = re.compile(r"^[A-Z]{3}$")
MAX_BODY = 65_536  # відповідь на одну валюту — кілька сотень байтів; більше — це не те, чого ми чекаємо


class ExternalError(Exception):
    """kind: timeout | unavailable | bad_response | no_rate. Текст — лише для журналу."""

    def __init__(self, kind: str, detail: str = "", retry_after: int | None = None):
        self.kind, self.detail, self.retry_after = kind, detail, retry_after
        super().__init__(f"{kind}: {detail}")

    @property
    def retryable(self) -> bool:
        return self.kind in ("timeout", "unavailable")


@dataclass(frozen=True)
class FxQuote:
    currency: str
    rate: float          # гривень за 1 одиницю валюти
    rate_date: date      # на яку дату діє курс (може бути раніше за дату чека: вихідні)
    source: str          # nbu | cache | mock


class FxClient(Protocol):
    name: str

    def rate(self, currency: str, on_date: date) -> FxQuote: ...


class NbuFxClient:
    name = "nbu"

    def __init__(self, timeout_s: float = 5.0, retries: int = 1, backoff_s: float = 0.5, back_days: int = 3,
                 fetch: Callable[[str], bytes] | None = None, sleep=time.sleep):
        self.timeout_s, self.retries, self.backoff_s, self.back_days = timeout_s, retries, backoff_s, back_days
        self._fetch, self._sleep = fetch or self._http_get, sleep

    def _http_get(self, url: str) -> bytes:
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "chekscan/3"})
        try:
            check_deadline()
            left = remaining_s()
            effective_timeout = min(self.timeout_s, left) if left is not None else self.timeout_s
            with urllib.request.urlopen(req, timeout=effective_timeout) as r:  # URL збираємо самі, схема https
                body = r.read(MAX_BODY + 1)
        except urllib.error.HTTPError as e:
            retry_after = None
            try: retry_after = max(0, int(float(e.headers.get("Retry-After"))))
            except (ValueError, TypeError): pass
            raise ExternalError("unavailable" if e.code == 429 or e.code >= 500 else "bad_response",
                                f"http {e.code}", retry_after=retry_after)
        except (socket.timeout, TimeoutError) as e:
            raise ExternalError("timeout", str(e)[:100]) from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise ExternalError("timeout", "urlopen") from e
            raise ExternalError("unavailable", type(e.reason).__name__) from e
        if len(body) > MAX_BODY:
            raise ExternalError("bad_response", "завелика відповідь")
        return body

    def _url(self, currency: str, d: date) -> str:
        # currency перевірено регулярним виразом ^[A-Z]{3}$, дата — date: ін'єкції в URL немає; «&json» — як у документації НБУ
        return f"{NBU_URL}?valcode={currency}&date={d.strftime('%Y%m%d')}&json"

    def _get_with_retries(self, url: str) -> bytes:
        for attempt in range(1, self.retries + 2):
            try:
                return self._fetch(url)
            except ExternalError as e:
                if e.retryable and attempt <= self.retries:
                    pause = max(self.backoff_s * 2 ** (attempt - 1) * random.uniform(0.8, 1.2), e.retry_after or 0)
                    left = remaining_s()
                    if left is not None and pause >= left:
                        raise ExternalError("timeout", "deadline before FX retry")
                    self._sleep(pause)
                    check_deadline()
                    continue
                raise
        raise AssertionError("unreachable")

    def rate(self, currency: str, on_date: date) -> FxQuote:
        if not _CUR.match(currency or ""):
            raise ExternalError("bad_response", "код валюти")
        # НБУ віддає курс на дату; на вихідні/свята список може бути порожнім → крок назад на кілька днів
        for back in range(self.back_days + 1):
            d = on_date - timedelta(days=back)
            raw = self._get_with_retries(self._url(currency, d))
            try:
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, list):  # очікуємо список; інша форма — це не «курсу немає», а чужа відповідь
                    raise ValueError("не список")
                row = next((x for x in data if isinstance(x, dict) and x.get("cc") == currency), None)
                if row is None:
                    continue
                rate = float(row["rate"])
                if not rate > 0:
                    raise ValueError("rate")
                rd = datetime.strptime(row["exchangedate"], "%d.%m.%Y").date() if row.get("exchangedate") else d
            except (ValueError, KeyError, TypeError, UnicodeDecodeError) as e:
                raise ExternalError("bad_response", type(e).__name__) from e
            return FxQuote(currency, rate, rd, "nbu")
        raise ExternalError("no_rate", f"{currency} {on_date}")


class MockFxClient:
    name = "mock"
    RATES = {"USD": 41.5, "EUR": 45.0, "PLN": 10.0, "IDR": 0.0026}

    def __init__(self, mode: str = "ok"):
        self.mode, self.calls = mode, 0

    def rate(self, currency: str, on_date: date) -> FxQuote:
        self.calls += 1
        if self.mode == "error_timeout":
            raise ExternalError("timeout", "mock")
        if self.mode == "error_unavailable":
            raise ExternalError("unavailable", "mock")
        if self.mode == "no_rate" or currency not in self.RATES:
            raise ExternalError("no_rate", currency)
        return FxQuote(currency, self.RATES[currency], on_date, "mock")


class ResilientFx:
    """Кеш + запобіжник навколо клієнта. Історичний курс не змінюється, тож кеш безпечний.
    Запобіжник: після `fail_threshold` збоїв поспіль не б'ємо в API `cooldown_s` секунд — чек не чекає даремно."""

    def __init__(self, inner: FxClient, ttl_s: int = 86400, fail_threshold: int = 3, cooldown_s: float = 60.0,
                 max_entries: int = 512, clock=time.monotonic):
        self.inner, self.ttl_s, self.fail_threshold = inner, ttl_s, fail_threshold
        self.cooldown_s, self.max_entries, self._clock = cooldown_s, max_entries, clock
        self._cache: dict[tuple[str, date], tuple[float, FxQuote]] = {}
        self._fails, self._open_until = 0, 0.0
        self._lock = threading.Lock()
        self.breaker = CircuitBreaker("fx", fail_threshold, cooldown_s, clock)

    @property
    def name(self) -> str:
        return self.inner.name

    def rate(self, currency: str, on_date: date) -> FxQuote:
        key, now = (currency, on_date), self._clock()
        with self._lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] <= self.ttl_s:
                return replace(hit[1], source="cache")
            if self._fails >= self.fail_threshold and now < self._open_until:
                raise ExternalError("unavailable", "запобіжник відкрито")
        try:
            self.breaker.before()
        except Exception as e:
            raise ExternalError("unavailable", "circuit open") from e
        try:
            q = self.inner.rate(currency, on_date)
        except ExternalError as e:
            if e.retryable:
                self.breaker.failure(e.kind)
            else:
                self.breaker.success()
            if e.retryable:
                with self._lock:
                    self._fails += 1
                    if self._fails >= self.fail_threshold:
                        self._open_until = self._clock() + self.cooldown_s
                        log_event("fx_circuit_open", fails=self._fails, cooldown_s=self.cooldown_s)
            raise
        with self._lock:
            self._fails = 0
            self.breaker.success()
            if len(self._cache) >= self.max_entries:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = (now, q)
        return q
