"""Конфігурація з середовища / .env. Ключ у repr не потрапляє."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv необовʼязковий для тестів
    load_dotenv = None

BASE_DIR = Path(__file__).resolve().parent.parent  # корінь проєкту
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _p(value: str) -> str:
    if value == ":memory:":
        return value
    p = Path(value)
    return str(p if p.is_absolute() else BASE_DIR / p)


@dataclass(frozen=True)
class Settings:
    llm_provider: str = "mock"          # mock | recorded | openai_compat
    record_mode: str = "replay"         # replay | record | passthrough
    mock_mode: str = "ok"
    llm_base_url: str = ""
    llm_api_key: str = field(default="", repr=False)
    llm_model: str = "mock-model"
    llm_model_version: str = ""
    structured_mode: str = "json_schema"  # json_schema | json_object
    price_in_per_1m: float = 0.0
    price_out_per_1m: float = 0.0
    timeout_s: float = 30.0
    connect_timeout_s: float = 5.0
    read_timeout_s: float = 25.0
    request_deadline_s: float = 45.0
    user_rate_limit: int = 10
    user_rate_period_s: float = 60.0
    max_concurrent: int = 4
    circuit_threshold: int = 3
    circuit_cooldown_s: float = 30.0
    cache_ttl_s: int = 300
    ai_enabled: bool = True
    jsonl_path: str = str(BASE_DIR / "var" / "chekscan.jsonl")
    gateway_retries: int = 2
    gateway_backoff_s: float = 0.5
    budget_daily_usd: float = 1.0
    budget_daily_calls: int = 200
    max_image_bytes: int = 5_000_000
    # бюджет контексту (токени, оцінка)
    ctx_system_max_tokens: int = 1500
    ctx_note_max_tokens: int = 300
    image_tokens_estimate: int = 1100
    ctx_ocr_max_tokens: int = 600        # етап 3: ліміт тексту OCR у контексті
    # перевірки змісту
    sum_tolerance: float = 0.05
    # --- етап 3: OCR / vision і зовнішній API ---
    ocr_engine: str = "off"             # off | mock | tesseract
    ocr_mock_mode: str = "ok"           # ok | mismatch | empty | error
    ocr_langs: str = "eng"              # tesseract: напр. "ukr+eng" (потрібні мовні дані tesseract)
    ocr_timeout_s: float = 20.0
    fx_provider: str = "off"            # off | mock | nbu
    fx_mock_mode: str = "ok"            # ok | no_rate | error_timeout | error_unavailable
    fx_timeout_s: float = 5.0
    fx_cache_ttl_s: int = 86400
    # шляхи
    db_path: str = str(BASE_DIR / "data" / "chekscan.db")
    recordings_dir: str = str(BASE_DIR / "tests" / "recordings" / "receipt_extract")
    prompts_dir: str = str(BASE_DIR / "prompts")
    # Stage 5: production/deployment
    app_env: str = "development"
    deployment_api_key: str = field(default="", repr=False)
    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: str = ""
    app_version: str = "0.5.0"
    git_commit: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        if load_dotenv:
            load_dotenv(BASE_DIR / ".env")
        e = os.getenv
        return cls(
            llm_provider=e("LLM_PROVIDER", "mock"),
            record_mode=e("RECORD_MODE", "replay"),
            mock_mode=e("MOCK_MODE", "ok"),
            llm_base_url=e("LLM_BASE_URL", ""),
            llm_api_key=e("LLM_API_KEY", ""),
            llm_model=e("LLM_MODEL") or "mock-model",
            llm_model_version=e("LLM_MODEL_VERSION", ""),
            structured_mode=e("STRUCTURED_MODE", "json_schema"),
            price_in_per_1m=float(e("PRICE_IN_PER_1M", "0")),
            price_out_per_1m=float(e("PRICE_OUT_PER_1M", "0")),
            timeout_s=float(e("LLM_TIMEOUT_S", "30")),
            connect_timeout_s=float(e("CONNECT_TIMEOUT_S", "5")),
            read_timeout_s=float(e("READ_TIMEOUT_S", "25")),
            request_deadline_s=float(e("REQUEST_DEADLINE_S", "45")),
            user_rate_limit=int(e("USER_RATE_LIMIT", "10")),
            user_rate_period_s=float(e("USER_RATE_PERIOD_S", "60")),
            max_concurrent=int(e("MAX_CONCURRENT", "4")),
            circuit_threshold=int(e("CIRCUIT_THRESHOLD", "3")),
            circuit_cooldown_s=float(e("CIRCUIT_COOLDOWN_S", "30")),
            cache_ttl_s=int(e("CACHE_TTL_S", "300")),
            ai_enabled=e("AI_ENABLED", "true").lower() not in ("0", "false", "off"),
            jsonl_path=_p(e("JSONL_PATH", "var/chekscan.jsonl")),
            gateway_retries=int(e("GATEWAY_RETRIES", "2")),
            gateway_backoff_s=float(e("GATEWAY_BACKOFF_S", "0.5")),
            budget_daily_usd=float(e("BUDGET_DAILY_USD", "1.0")),
            budget_daily_calls=int(e("BUDGET_DAILY_CALLS", "200")),
            max_image_bytes=int(e("MAX_IMAGE_BYTES", "5000000")),
            ctx_system_max_tokens=int(e("CTX_SYSTEM_MAX_TOKENS", "1500")),
            ctx_note_max_tokens=int(e("CTX_NOTE_MAX_TOKENS", "300")),
            image_tokens_estimate=int(e("IMAGE_TOKENS_ESTIMATE", "1100")),
            ctx_ocr_max_tokens=int(e("CTX_OCR_MAX_TOKENS", "600")),
            sum_tolerance=float(e("SUM_TOLERANCE", "0.05")),
            ocr_engine=e("OCR_ENGINE", "off"),
            ocr_mock_mode=e("OCR_MOCK_MODE", "ok"),
            ocr_langs=e("OCR_LANGS", "eng"),
            ocr_timeout_s=float(e("OCR_TIMEOUT_S", "20")),
            fx_provider=e("FX_PROVIDER", "off"),
            fx_mock_mode=e("FX_MOCK_MODE", "ok"),
            fx_timeout_s=float(e("FX_TIMEOUT_S", "5")),
            fx_cache_ttl_s=int(e("FX_CACHE_TTL_S", "86400")),
            db_path=_p(e("DB_PATH", "data/chekscan.db")),
            recordings_dir=_p(e("RECORDINGS_DIR", "tests/recordings/receipt_extract")),
            prompts_dir=_p(e("PROMPTS_DIR", "prompts")),
            app_env=e("APP_ENV", "development").strip().lower(),
            deployment_api_key=e("DEPLOYMENT_API_KEY", ""),
            host=e("HOST", "127.0.0.1"),
            port=int(e("PORT", "8000")),
            cors_origins=e("CORS_ORIGINS", ""),
            app_version=e("APP_VERSION", "0.5.0"),
            git_commit=e("GIT_COMMIT", ""),
        )
