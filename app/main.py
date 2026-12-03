"""Контролер: маршрути, єдиний формат помилок, health, статичний інтерфейс. Ключа у відповідях немає."""
from __future__ import annotations

import uuid
import time
import secrets
from contextlib import asynccontextmanager
from starlette.middleware.cors import CORSMiddleware

from fastapi import FastAPI, File, Form, Header, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.staticfiles import StaticFiles

from . import models as M
from .budget import Budget
from .config import STATIC_DIR, Settings
from .errors import AppError
from .external import build_fx
from .gateway import Gateway
from .ocr import build_ocr
from .providers import build_provider
from .repo import Repo
from .service import ReceiptService
from .telemetry import log_event, register_secret, configure_jsonl
from .resilience import request_id_var, deadline_var

# Інлайн-скриптів немає, тож CSP забороняє їх: навіть якщо текст моделі колись потрапить на сторінку як HTML, він не виконається.
CSP = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self'; script-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def _validation_fields(e: RequestValidationError) -> list[dict]:
    """422 FastAPI → [{field, message}] українською: loc[1] — назва поля."""
    out = []
    for err in e.errors()[:20]:
        loc = err.get("loc", ())
        field = str(loc[1]) if len(loc) > 1 else (str(loc[0]) if loc else "_")
        ctx = err.get("ctx") or {}
        t = err.get("type", "")
        if t == "string_too_long":
            msg = f"Занадто довге значення (максимум {ctx.get('max_length')} символів)."
        elif t == "missing":
            msg = "Обовʼязкове поле."
        elif t in ("greater_than", "greater_than_equal", "less_than_equal"):
            msg = "Число поза допустимими межами."
        elif t == "too_long":
            msg = f"Забагато елементів (максимум {ctx.get('max_length')})."
        else:
            msg = "Некоректне значення."
        if field == "items" and len(loc) > 2 and isinstance(loc[2], int):
            msg = f"Позиція {loc[2] + 1}: {msg}"
        out.append({"field": field, "message": msg})
    return out


def create_app(settings: Settings | None = None, provider=None, ocr=None, fx=None) -> FastAPI:
    s = settings or Settings.from_env()
    if s.app_env not in {"development", "test", "production"}:
        raise RuntimeError("APP_ENV must be development, test, or production")
    if s.app_env == "production":
        missing = []
        if len(s.deployment_api_key) < 32:
            missing.append("DEPLOYMENT_API_KEY (at least 32 characters)")
        if s.llm_provider != "openai_compat":
            missing.append("LLM_PROVIDER=openai_compat")
        if not s.llm_base_url:
            missing.append("LLM_BASE_URL")
        if (not s.llm_api_key or any(
            marker in s.llm_api_key.upper()
            for marker in ("ЗАПОВНЮВАЧ", "YOUR_", "CHANGE_ME", "PLACEHOLDER")
        )):
            missing.append("LLM_API_KEY")
        if not s.llm_model or s.llm_model == "mock-model":
            missing.append("LLM_MODEL")
        if "*" in [origin.strip() for origin in s.cors_origins.split(",")]:
            missing.append("CORS_ORIGINS (wildcard is not allowed)")
        if missing:
            raise RuntimeError("Production configuration is incomplete: " + ", ".join(missing))
    if not 1 <= s.port <= 65535:
        raise RuntimeError("PORT must be between 1 and 65535")
    register_secret(s.llm_api_key)
    register_secret(s.deployment_api_key)
    configure_jsonl(s.jsonl_path)
    provider = provider or build_provider(s)
    budget = Budget(s.budget_daily_usd, s.budget_daily_calls, db_path=s.db_path)
    gateway = Gateway(provider, budget, retries=s.gateway_retries, backoff=s.gateway_backoff_s,
                      breaker=__import__("app.resilience", fromlist=["CircuitBreaker"]).CircuitBreaker("llm", s.circuit_threshold, s.circuit_cooldown_s))
    # етап 3: OCR і зовнішній API збираються так само, як провайдер: з конфігурації або підставляються в тестах
    ocr = ocr if ocr is not None else build_ocr(s)
    fx = fx if fx is not None else build_fx(s)
    service = ReceiptService(gateway, s, Repo(s.db_path), ocr=ocr, fx=fx)
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            yield
        finally:
            budget.close()
            service.repo.close()

    app = FastAPI(
        title="ЧекСкан AI",
        docs_url=None if s.app_env == "production" else "/docs",
        redoc_url=None if s.app_env == "production" else "/redoc",
        openapi_url=None if s.app_env == "production" else "/openapi.json",
        lifespan=lifespan,
    )
    app.state.provider = provider
    app.state.gateway = gateway
    app.state.service = service
    app.state.budget = budget

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("X-Request-ID", "")[:64] or uuid.uuid4().hex[:12]
        request.state.request_id = rid
        token = request_id_var.set(rid)
        deadline_token = deadline_var.set(time.monotonic() + s.request_deadline_s)
        started = time.perf_counter()
        try:
            path = request.url.path
            protected = path == "/api/usage" or path == "/receipts" or path.startswith("/receipts/")
            if s.app_env == "production" and protected:
                supplied = request.headers.get("X-API-Key", "")
                if not secrets.compare_digest(
                    supplied.encode("utf-8"), s.deployment_api_key.encode("utf-8")
                ):
                    response = JSONResponse(
                        {"error": {"kind": "access_denied",
                                   "message": "Потрібен ключ доступу до демоверсії.",
                                   "retryable": False, "request_id": rid}},
                        status_code=401,
                    )
                    response.headers["X-Request-ID"] = rid
                    return response
            response = await call_next(request)
            response.headers["X-Request-ID"] = rid
            log_event("request_complete", stage="http", status=response.status_code,
                      duration_s=round(time.perf_counter()-started, 3))
            return response
        finally:
            deadline_var.reset(deadline_token)
            request_id_var.reset(token)

    def error_response(e: AppError, rid: str) -> JSONResponse:
        headers = {"Retry-After": str(e.retry_after)} if e.retry_after else None
        return JSONResponse(e.payload(rid), status_code=e.status, headers=headers)

    @app.exception_handler(AppError)
    async def on_app_error(request: Request, e: AppError):
        rid = getattr(request.state, "request_id", request_id_var.get())
        log_event("app_error", request_id=rid, kind=e.kind, status=e.status, detail=e.detail)
        return error_response(e, rid)

    @app.exception_handler(StarletteHTTPException)
    async def on_http_exception(request: Request, e: StarletteHTTPException):
        rid = getattr(request.state, "request_id", request_id_var.get())
        if e.status_code == 404:
            err = AppError("not_found")
        elif e.status_code in (408, 504):
            err = AppError("timeout")
        elif e.status_code == 429:
            err = AppError("rate_limit")
        elif e.status_code >= 500:
            err = AppError("internal")
        else:
            err = AppError("invalid_input", status=e.status_code)
        log_event("app_error", request_id=rid, kind=err.kind, status=err.status)
        return error_response(err, rid)

    @app.exception_handler(RequestValidationError)
    async def on_validation(request: Request, e: RequestValidationError):
        # 422 FastAPI загортаємо в єдиний формат: поле fields — для показу біля полів форми
        rid = getattr(request.state, "request_id", request_id_var.get())
        fields = _validation_fields(e)
        log_event("validation_error", request_id=rid, fields=[f["field"] for f in fields])
        return error_response(AppError("invalid_input", "Перевірте виділені поля.", status=422, fields=fields), rid)

    @app.exception_handler(Exception)
    async def on_unexpected(request: Request, e: Exception):
        rid = getattr(request.state, "request_id", request_id_var.get())
        log_event("unexpected_error", request_id=rid, type=type(e).__name__)
        return JSONResponse({"error": {"kind": "internal", "message": "Внутрішня помилка.",
                                       "retryable": False, "request_id": rid}}, status_code=500)

    @app.get("/health")
    def health():
        return {"status": "ok", "provider": provider.name, "model": s.llm_model,
                "model_version": s.llm_model_version, "structured_mode": s.structured_mode,
                "ocr": ocr.name if ocr else "off", "fx": fx.name if fx else "off",
                "record_mode": s.record_mode if provider.name == "recorded" else None,
                "ai_enabled": s.ai_enabled, "circuits": {"llm": gateway.breaker.health(),
                             "fx": fx.breaker.health() if fx is not None and hasattr(fx, "breaker") else {"state": "off"}},
                "limits": {"max_concurrent": s.max_concurrent, "user_rate": s.user_rate_limit},
                "cache_ttl_s": s.cache_ttl_s}

    @app.get("/version")
    def version():
        from .orchestration.scenario import TEMPLATE_VERSION, TEMPLATE_VERSION_OCR
        return {
            "app_version": s.app_version,
            "git_commit": s.git_commit or "unknown",
            "model": s.llm_model,
            "model_version": s.llm_model_version or s.llm_model,
            "template_version": TEMPLATE_VERSION_OCR if ocr is not None else TEMPLATE_VERSION,
        }

    @app.get("/api/ui-config")
    def ui_config():
        """Межі введення для інтерфейсу: беруться з тих самих констант, що й Field(max_length=…) у моделях."""
        return {"max_image_bytes": s.max_image_bytes, "accepted_types": M.ACCEPTED_TYPES,
                "note_max_chars": M.NOTE_MAX,
                "limits": {"merchant_max": M.MERCHANT_MAX, "item_name_max": M.ITEM_NAME_MAX, "items_max": M.ITEMS_MAX},
                "provider": {"name": provider.name},
                "ocr": {"name": ocr.name if ocr else "off"}, "fx": {"name": fx.name if fx else "off"},
                "access_required": s.app_env == "production"}

    @app.get("/api/usage")
    def usage():
        return budget.usage()

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html", headers={"Content-Security-Policy": CSP})

    @app.post("/receipts", response_model=M.ReceiptOut)
    def create_receipt(request: Request, file: UploadFile = File(...), note: str = Form("", max_length=M.NOTE_MAX),
                       x_user_id: str = Header("demo"), idempotency_key: str | None = Header(None),
                       x_bypass_cache: bool = Header(False)):
        data = file.file.read(s.max_image_bytes + 1)
        owner_id = "demo" if s.app_env == "production" else x_user_id
        rate_limit_id = request.client.host if request.client else owner_id
        return service.process(data, note, owner_id, idempotency_key, x_bypass_cache,
                               rate_limit_id=rate_limit_id if s.app_env == "production" else owner_id)

    @app.get("/receipts")
    def list_receipts(x_user_id: str = Header("demo")):
        return service.list("demo" if s.app_env == "production" else x_user_id)

    @app.get("/receipts/{rid}", response_model=M.ReceiptOut)
    def get_receipt(rid: str, x_user_id: str = Header("demo")):
        return service.get(rid, "demo" if s.app_env == "production" else x_user_id)

    @app.patch("/receipts/{rid}", response_model=M.ReceiptOut)
    def edit_receipt(rid: str, patch: M.ReceiptPatch, x_user_id: str = Header("demo")):
        return service.edit(rid, "demo" if s.app_env == "production" else x_user_id, patch)

    @app.post("/receipts/{rid}/confirm", response_model=M.ReceiptOut)
    def confirm_receipt(rid: str, x_user_id: str = Header("demo")):
        return service.confirm(rid, "demo" if s.app_env == "production" else x_user_id)

    origins = [origin.strip() for origin in s.cors_origins.split(",") if origin.strip()]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH"],
            allow_headers=["Content-Type", "Idempotency-Key", "X-Bypass-Cache",
                           "X-API-Key", "X-User-Id", "X-Request-ID"],
        )

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
