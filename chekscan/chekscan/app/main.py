"""Контролер: маршрути, єдиний формат помилок, health. Ключа у відповідях немає."""
from __future__ import annotations

import uuid

from fastapi import FastAPI, File, Form, Header, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse

from .budget import Budget
from .config import Settings
from .errors import AppError
from .gateway import Gateway
from .providers import build_provider
from .repo import Repo
from .service import ReceiptService
from .telemetry import log_event, register_secret

PAGE = """<!doctype html><meta charset=utf-8><title>ЧекСкан AI</title>
<h1>ЧекСкан AI</h1>
<input type=file id=f accept="image/*"> <input id=n placeholder="примітка (необовʼязково)">
<button onclick=go()>Розпізнати</button><pre id=o></pre>
<script>async function go(){const d=new FormData();d.append('file',f.files[0]);d.append('note',n.value);
const r=await fetch('/receipts',{method:'POST',body:d});o.textContent=JSON.stringify(await r.json(),null,2)}</script>"""


def create_app(settings: Settings | None = None, provider=None) -> FastAPI:
    s = settings or Settings.from_env()
    register_secret(s.llm_api_key)
    provider = provider or build_provider(s)
    gateway = Gateway(provider, Budget(s.budget_daily_usd, s.budget_daily_calls), retries=s.gateway_retries,
                      backoff=s.gateway_backoff_s)
    service = ReceiptService(gateway, s, Repo(s.db_path))
    app = FastAPI(title="ЧекСкан AI")
    app.state.provider = provider

    @app.exception_handler(AppError)
    async def on_app_error(request: Request, e: AppError):
        rid = uuid.uuid4().hex[:8]
        log_event("app_error", request_id=rid, kind=e.kind, status=e.status, detail=e.detail)
        return JSONResponse(e.payload(rid), status_code=e.status)

    @app.exception_handler(Exception)
    async def on_unexpected(request: Request, e: Exception):
        rid = uuid.uuid4().hex[:8]
        log_event("unexpected_error", request_id=rid, type=type(e).__name__)
        return JSONResponse({"error": {"kind": "internal", "message": "Внутрішня помилка.",
                                       "retryable": False, "request_id": rid}}, status_code=500)

    @app.get("/health")
    def health():
        return {"status": "ok", "provider": provider.name, "model": s.llm_model,
                "model_version": s.llm_model_version, "structured_mode": s.structured_mode,
                "record_mode": s.record_mode if provider.name == "recorded" else None}

    @app.get("/", response_class=HTMLResponse)
    def index():
        return PAGE

    @app.post("/receipts")
    def create_receipt(file: UploadFile = File(...), note: str = Form(""),
                       x_user_id: str = Header("demo")):
        data = file.file.read(s.max_image_bytes + 1)
        return service.process(data, note, x_user_id)

    @app.get("/receipts/{rid}")
    def get_receipt(rid: str, x_user_id: str = Header("demo")):
        return service.get(rid, x_user_id)

    return app
