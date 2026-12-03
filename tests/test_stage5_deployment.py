import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.mock import MockProvider
from tests.conftest import PNG


def production_settings(tmp_path, **overrides):
    values = dict(
        app_env="production",
        deployment_api_key="stage5-demo-key-not-for-gemini-123",
        llm_provider="openai_compat",
        llm_base_url="https://example.invalid/v1",
        llm_api_key="provider-secret-test",
        llm_model="stage5-test-model",
        llm_model_version="stage5-test-model",
        db_path=str(tmp_path / "data" / "chekscan.db"),
        jsonl_path=str(tmp_path / "var" / "events.jsonl"),
    )
    values.update(overrides)
    from app.config import Settings
    return Settings(**values)


def test_production_requires_separate_deployment_key(tmp_path):
    settings = production_settings(tmp_path, deployment_api_key="")
    with pytest.raises(RuntimeError, match="DEPLOYMENT_API_KEY"):
        create_app(settings, provider=MockProvider())


def test_production_protects_receipts_and_usage_but_keeps_health_public(tmp_path):
    key = "stage5-demo-key-not-for-gemini-123"
    app = create_app(production_settings(tmp_path), provider=MockProvider())
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200
    assert 'id="access-form"' in client.get("/").text
    assert client.get("/api/ui-config").json()["access_required"] is True
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/receipts").status_code == 401
    assert client.get("/api/usage").status_code == 401

    headers = {"X-API-Key": key}
    assert client.get("/api/usage", headers=headers).status_code == 200
    created = client.post(
        "/receipts",
        files={"file": ("receipt.png", PNG, "image/png")},
        data={"note": ""},
        headers={**headers, "X-User-Id": "attacker-chosen-owner"},
    )
    assert created.status_code == 200
    rid = created.json()["id"]

    # У демоверсії один спільний простір: X-User-Id клієнта не визначає власника.
    listed = client.get("/receipts", headers=headers)
    assert listed.status_code == 200
    assert any(item["id"] == rid for item in listed.json())
    assert client.get(f"/receipts/{rid}", headers=headers).status_code == 200

    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert key not in client.get("/version").text
    assert "provider-secret-test" not in client.get("/version").text
    client.close()


def test_budget_persists_usage_across_instances(tmp_path):
    from app.budget import Budget
    from app.errors import AppError

    db_path = str(tmp_path / "budget.db")
    first = Budget(max_usd=1.0, max_calls=2, db_path=db_path)
    first.reserve()
    first.add_cost(0.25)
    first.close()

    second = Budget(max_usd=1.0, max_calls=2, db_path=db_path)
    assert second.usage() == {
        "calls": 1, "max_calls": 2, "usd": 0.25, "max_usd": 1.0
    }
    second.reserve()
    with pytest.raises(AppError):
        second.reserve()
    second.close()


def test_app_budget_is_attached_to_shared_sqlite_and_survives_app_restart(tmp_path):
    settings = production_settings(tmp_path)
    first_app = create_app(settings, provider=MockProvider())
    first_client = TestClient(first_app)
    first_app.state.budget.reserve()
    first_app.state.budget.add_cost(0.125)
    first_client.close()

    second_app = create_app(settings, provider=MockProvider())
    second_client = TestClient(second_app)
    usage = second_client.get(
        "/api/usage",
        headers={"X-API-Key": settings.deployment_api_key},
    )
    assert usage.status_code == 200
    assert usage.json()["calls"] == 1
    assert usage.json()["usd"] == 0.125
    second_client.close()


def test_cors_only_allows_explicit_origins(tmp_path):
    settings = production_settings(
        tmp_path,
        cors_origins="https://demo.example.com",
    )
    app = create_app(settings, provider=MockProvider())
    client = TestClient(app)
    response = client.options(
        "/receipts",
        headers={
            "Origin": "https://demo.example.com",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-api-key",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://demo.example.com"
    client.close()


def test_stage5_settings_are_loaded_from_environment(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEPLOYMENT_API_KEY", "x" * 40)
    monkeypatch.setenv("HOST", "0.0.0.0")
    monkeypatch.setenv("PORT", "8123")
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example,https://b.example")
    monkeypatch.setenv("DB_PATH", ":memory:")
    monkeypatch.setenv("GATEWAY_BACKOFF_S", "0.9")
    monkeypatch.setenv("CTX_OCR_MAX_TOKENS", "700")
    settings = Settings.from_env()

    assert settings.app_env == "production"
    assert settings.deployment_api_key == "x" * 40
    assert settings.host == "0.0.0.0" and settings.port == 8123
    assert settings.cors_origins == "https://a.example,https://b.example"
    assert settings.db_path == ":memory:"
    assert settings.gateway_backoff_s == 0.9
    assert settings.ctx_ocr_max_tokens == 700
    assert "x" * 40 not in repr(settings)
