import logging

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers.mock import MockProvider
from tests.conftest import PNG

KEY = "sk-test-SECRET123456"


def client(settings, mode="ok"):
    p = MockProvider(mode)
    return TestClient(create_app(settings, provider=p)), p


def post(c, data=PNG, note="", user="demo"):
    return c.post("/receipts", files={"file": ("c.png", data, "image/png")}, data={"note": note},
                  headers={"X-User-Id": user})


def test_happy_path(settings):
    c, p = client(settings)
    r = post(c)
    j = r.json()
    assert r.status_code == 200 and j["status"] == "ok" and j["items_sum"] == 112.5 and j["total_matches"]
    assert j["meta"]["template_version"] == "v2" and j["meta"]["attempts"] == 1


def test_invalid_output_after_one_retry_is_controlled_error(settings):
    c, p = client(settings, "invalid_json")
    r = post(c)
    assert r.status_code == 502 and r.json()["error"]["kind"] == "invalid_output"
    assert p.calls == 2                                   # рівно один повтор
    assert "{not json" not in r.text                      # сирий текст не доходить до екрана


def test_retry_fixes_bad_sum(settings):
    c, p = client(settings, "bad_then_ok")
    r = post(c)
    assert r.status_code == 200 and r.json()["meta"]["attempts"] == 2 and p.calls == 2


@pytest.mark.parametrize("mode,status", [("not_receipt", "not_receipt"), ("unreadable", "unreadable")])
def test_honest_refusal_statuses(settings, mode, status):
    c, _ = client(settings, mode)
    assert post(c).json()["status"] == status


def test_bad_inputs(settings):
    c, p = client(settings)
    assert post(c, data=b"%PDF-1.4 not image").status_code == 415
    assert post(c, data=b"").status_code in (400, 422)
    assert p.calls == 0                                   # модель не викликали


def test_owner_check(settings):
    c, _ = client(settings)
    rid = post(c, user="alice").json()["id"]
    assert c.get(f"/receipts/{rid}", headers={"X-User-Id": "alice"}).status_code == 200
    assert c.get(f"/receipts/{rid}", headers={"X-User-Id": "bob"}).status_code == 404


def test_gateway_timeout_maps_to_504(settings):
    c, p = client(settings, "error_timeout")
    r = post(c)
    assert r.status_code == 504 and r.json()["error"]["retryable"] is True


def test_api_key_never_leaks(settings, caplog):
    caplog.set_level(logging.INFO, logger="chekscan")
    for mode in ("ok", "invalid_json", "error_unavailable"):
        c, _ = client(settings, mode)
        texts = [c.get("/health").text, post(c, note=f"ключ {KEY}").text]
        assert all(KEY not in t for t in texts)
    assert KEY not in caplog.text and KEY not in repr(settings)
