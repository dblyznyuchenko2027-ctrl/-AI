"""Загальні механізми стійкості: дедлайн, ліміти, одночасність, circuit breaker і кеш."""
from __future__ import annotations
import hashlib, json, random, threading, time
from contextvars import ContextVar
from dataclasses import replace
from .errors import AppError
from .telemetry import log_event

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
deadline_var: ContextVar[float | None] = ContextVar("deadline", default=None)


def remaining_s() -> float | None:
    d = deadline_var.get()
    return None if d is None else max(0.0, d - time.monotonic())


def check_deadline() -> None:
    left = remaining_s()
    if left is not None and left <= 0:
        raise AppError("timeout", detail="request deadline exceeded")


class UserRateLimiter:
    """Token bucket на власника; Retry-After обчислюється до наступного токена."""
    def __init__(self, rate: float = 10, period_s: float = 60, clock=time.monotonic):
        self.capacity, self.period, self.clock = rate, period_s, clock
        self._buckets, self._lock = {}, threading.Lock()
    def check(self, owner: str):
        now = self.clock()
        with self._lock:
            tokens, stamp = self._buckets.get(owner, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now-stamp)*self.capacity/self.period)
            if tokens < 1:
                wait = max(1, int((1-tokens)*self.period/self.capacity + .999))
                raise AppError("user_rate_limit", detail=f"owner bucket; retry={wait}", retry_after=wait)
            self._buckets[owner] = (tokens-1, now)


class CircuitBreaker:
    """Рахує лише timeout/rate_limit/unavailable; auth/bad_request не відкривають його."""
    def __init__(self, name: str, threshold=3, cooldown_s=30, clock=time.monotonic):
        self.name, self.threshold, self.cooldown_s, self.clock = name, threshold, cooldown_s, clock
        self.failures, self.open_until, self._lock = 0, 0.0, threading.Lock()
        self.half_open = False
    def before(self):
        with self._lock:
            if self.open_until and self.clock() < self.open_until:
                raise AppError("unavailable", detail=f"circuit open: {self.name}")
            if self.open_until:
                if self.half_open:
                    raise AppError("unavailable", detail=f"circuit half-open: {self.name}")
                self.half_open = True # один пробний виклик після cooldown
    def success(self):
        with self._lock: self.failures, self.open_until, self.half_open = 0, 0.0, False
    def failure(self, kind: str):
        if kind not in {"timeout", "rate_limit", "unavailable"}: return
        with self._lock:
            self.failures += 1
            if self.failures >= self.threshold:
                self.open_until = self.clock()+self.cooldown_s
                self.half_open = False
                log_event("circuit_open", dependency=self.name, failures=self.failures, cooldown_s=self.cooldown_s)
    def health(self):
        with self._lock:
            state = "open" if self.open_until > self.clock() else ("half_open" if self.half_open else "closed")
            return {"state": state, "failures": self.failures}


def _prompt_fingerprint(directory: str) -> str:
    import pathlib
    h = hashlib.sha256()
    root = pathlib.Path(directory)
    for path in sorted(root.rglob("*.md")) if root.exists() else []:
        h.update(path.relative_to(root).as_posix().encode()); h.update(path.read_bytes())
    return h.hexdigest()


class ResultCache:
    """Кеш тільки успішних результатів. Власник входить у ключ; ніяких сирих даних у журналі."""
    def __init__(self, ttl_s=300, max_entries=256, clock=time.monotonic):
        self.ttl_s, self.max_entries, self.clock = ttl_s, max_entries, clock
        self._items, self._lock = {}, threading.Lock()
    @staticmethod
    def key(owner: str, image: bytes, note: str, settings) -> str:
        material = json.dumps([owner, hashlib.sha256(image).hexdigest(), note, settings.llm_model,
                              settings.llm_model_version, settings.structured_mode, settings.llm_provider,
                              settings.ocr_engine, settings.ocr_langs, settings.fx_provider,
                              settings.price_in_per_1m, settings.price_out_per_1m,
                              _prompt_fingerprint(settings.prompts_dir)], separators=(",", ":"))
        return hashlib.sha256(material.encode()).hexdigest()
    def get(self, key):
        with self._lock:
            hit = self._items.get(key)
            if not hit: return None
            if self.clock() - hit[0] > self.ttl_s:
                self._items.pop(key, None); return None
            return hit[2].model_copy(deep=True)
    def put(self, key, value, owner=None):
        if value.status != "ok": return
        with self._lock:
            if len(self._items) >= self.max_entries: self._items.pop(next(iter(self._items)))
            self._items[key] = (self.clock(), owner, value.model_copy(deep=True))
    def invalidate_owner(self, owner):
        with self._lock:
            for key in [k for k, v in self._items.items() if v[1] == owner]:
                self._items.pop(key, None)
    def invalidate(self, key):
        with self._lock: self._items.pop(key, None)
