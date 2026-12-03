"""Прикладний сервіс: перевірка файлу до виклику моделі, сценарій, збереження, правки, підтвердження.
Сирий текст моделі сюди не доходить."""
from __future__ import annotations

import re
import threading
from .resilience import ResultCache, UserRateLimiter, check_deadline

from .errors import AppError
from .orchestration.enrich import enrich_fx
from .models import ReceiptOut, ReceiptPatch
from .orchestration.scenario import extract_receipt, to_result
from .orchestration.validation import check_content, check_rules
from .repo import Repo
from .telemetry import log_event
from .schemas import ReceiptExtraction, ReceiptItem

_KEY_OK = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")


def sniff_mime(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _field_errors(errs: list[str]) -> list[dict]:
    """Перетворює технічні повідомлення перевірки на поля форми й текст для людини."""
    out, seen = [], set()
    for e in errs:
        m = re.search(r"позиція (\d+)", e)
        if "purchase_date" in e:
            f, msg = "purchase_date", "Дата має існувати, бути у форматі РРРР-ММ-ДД і не бути в майбутньому."
        elif "currency" in e:
            f, msg = "currency", "Валюта — код із трьох великих латинських літер, наприклад UAH."
        elif "total_stated" in e:
            f, msg = "total_stated", "Підсумок не збігається з сумою позицій і зборів. Перевірте позиції або підсумок."
        elif m:
            f, msg = "items", f"Позиція {int(m.group(1)) + 1}: кількість має бути більшою за 0, а сума рядка дорівнювати кількість × ціна."
        elif "subtotal" in e:
            f, msg = "items", "Сума позицій не збігається з проміжною сумою чека."
        else:
            f, msg = "items", "Перевірте позиції чека."
        if (f, msg) not in seen:
            seen.add((f, msg))
            out.append({"field": f, "message": msg})
    return out


class ReceiptService:
    def __init__(self, gateway, settings, repo: Repo, ocr=None, fx=None, cache=None, limiter=None, concurrency=None):
        self.gateway, self.settings, self.repo = gateway, settings, repo
        self.ocr, self.fx = ocr, fx  # етап 3: None → крок вимкнено
        self.cache = cache or ResultCache(settings.cache_ttl_s)
        self.limiter = limiter or UserRateLimiter(settings.user_rate_limit, settings.user_rate_period_s)
        self.concurrency = concurrency or threading.BoundedSemaphore(settings.max_concurrent)
        self._key_locks: dict[tuple[str, str], threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock_for(self, owner_id: str, key: str) -> threading.Lock:
        with self._guard:
            return self._key_locks.setdefault((owner_id, key), threading.Lock())

    def _run(self, data: bytes, note: str, owner_id: str, idem_key: str | None, bypass_cache=False) -> ReceiptOut:
        if not data:
            raise AppError("invalid_input", "Файл порожній.")
        if len(data) > self.settings.max_image_bytes:
            raise AppError("invalid_input", "Файл завеликий.", status=413)
        mime = sniff_mime(data)  # за вмістом, а не за іменем чи заголовком
        if mime is None:
            raise AppError("invalid_input", "Потрібне зображення JPEG, PNG або WebP.", status=415)
        check_deadline()
        cache_key = self.cache.key(owner_id, data, note or "", self.settings)
        if not bypass_cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                cached.meta = cached.meta.model_copy(update={"provider_kind": "cache"})
                log_event("cache_lookup", cache_hit=True, owner_hash=__import__("hashlib").sha256(owner_id.encode()).hexdigest()[:12])
                rid = self.repo.save(owner_id, cached, idem_key)
                log_event("pipeline_stage", stage="storage", status="ok")
                return self.repo.get(rid, owner_id)
        log_event("cache_lookup", cache_hit=False, owner_hash=__import__("hashlib").sha256(owner_id.encode()).hexdigest()[:12])
        result = extract_receipt(data, mime, (note or "")[:2000], gateway=self.gateway, settings=self.settings,
                                 ocr=self.ocr)
        check_deadline()
        result = enrich_fx(result, self.fx)  # довідкова сума в гривнях; збій кроку не скасовує чек
        if self.fx is None:
            log_event("pipeline_stage", stage="fx", status="skipped")
        self.cache.put(cache_key, result, owner=owner_id)
        rid = self.repo.save(owner_id, result, idem_key)
        log_event("pipeline_stage", stage="storage", status="ok")
        return self.repo.get(rid, owner_id)

    def process(self, data: bytes, note: str, owner_id: str, idem_key: str | None = None,
                bypass_cache=False, rate_limit_id: str | None = None) -> ReceiptOut:
        self.limiter.check(rate_limit_id or owner_id)
        if not self.settings.ai_enabled:
            raise AppError("unavailable", "AI-функцію тимчасово вимкнено адміністратором.", detail="AI_DISABLED")
        if not self.concurrency.acquire(blocking=False):
            raise AppError("unavailable", "Сервіс зайнятий. Спробуйте трохи пізніше.", detail="concurrency limit", retry_after=5)
        try:
            if idem_key is None:
                return self._run(data, note, owner_id, None, bypass_cache)
            if not _KEY_OK.match(idem_key):
                raise AppError("invalid_input", "Некоректний Idempotency-Key.")
            with self._lock_for(owner_id, idem_key):
                existing = self.repo.find_by_key(owner_id, idem_key)
                if existing is not None:
                    return existing
                return self._run(data, note, owner_id, idem_key, bypass_cache)
        finally:
            self.concurrency.release()

    def get(self, rid: str, owner_id: str) -> ReceiptOut:
        return self.repo.get(rid, owner_id)

    def list(self, owner_id: str) -> list[dict]:
        return self.repo.list_for(owner_id)

    def edit(self, rid: str, owner_id: str, patch: ReceiptPatch) -> ReceiptOut:
        """Правлена людиною версія проходить ті самі правила й перевірки змісту, що й результат моделі."""
        cur = self.repo.get(rid, owner_id)
        if cur.status != "ok" or cur.state != "awaiting_confirmation":
            raise AppError("conflict")
        d = patch.model_dump(exclude_unset=True)

        def pick(k):
            return d[k] if k in d else getattr(cur, k)

        merchant = (pick("merchant") or "").strip() or None
        date_ = (pick("purchase_date") or "").strip() or None
        currency = (pick("currency") or "").strip().upper() or None
        total = pick("total_stated")
        raw_items = d["items"] if d.get("items") is not None else [i.model_dump() for i in cur.items]
        items = [ReceiptItem(**i) for i in raw_items]
        missing = [n for n, v in (("merchant", merchant), ("purchase_date", date_), ("currency", currency),
                                  ("total_stated", total)) if v is None]
        subtotal = round(sum(i.line_total for i in items), 2) if cur.subtotal is not None else None
        x = ReceiptExtraction(is_receipt=True, readable=True, merchant=merchant, purchase_date=date_,
                              currency=currency, items=items, subtotal=subtotal, extra_charges=cur.extra_charges,
                              total_stated=total, missing_fields=missing, confidence="high")
        errs = check_rules(x)
        if not errs:
            errs = check_content(x, self.settings.sum_tolerance)
        if errs:
            raise AppError("invalid_input", "Правлені дані не пройшли перевірку.", status=422,
                           fields=_field_errors(errs), detail="; ".join(errs)[:500])
        new = to_result(x, cur.meta, self.settings.sum_tolerance)
        # OCR читав фото, а не правки людини: порівняння з OCR для відредагованих даних не показуємо, лишаємо лише факт
        ocr = cur.ocr.model_copy(update={"total_found": None, "lines_found": None, "lines_total": None}) if cur.ocr else None
        new = enrich_fx(new.model_copy(update={"ocr": ocr}), self.fx)  # підсумок/дата/валюта могли змінитися → курс заново
        self.repo.update(rid, owner_id, new)
        self.cache.invalidate_owner(owner_id)
        return self.repo.get(rid, owner_id)

    def confirm(self, rid: str, owner_id: str) -> ReceiptOut:
        return self.repo.confirm(rid, owner_id)
