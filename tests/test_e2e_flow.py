"""Тест повного шляху ПР17: ті самі запити, що робить інтерфейс, на підставному провайдері.
Щасливий шлях: конфіг → створення (з ключем ідемпотентності) → правка → підтвердження → читання збереженого.
Шлях зі збоєм: контрольований формат помилки, Retry-After, нічого не збережено."""
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import models as M
from app.main import create_app
from app.providers import mock
from app.providers.mock import MockProvider
from app.repo import Repo
from tests.conftest import PNG

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
KEY = "key-0001-abcdefgh"


def client(settings, mode="ok"):
    p = MockProvider(mode)
    return TestClient(create_app(settings, provider=p)), p


def post(c, key=KEY, note="", user="demo", data=PNG):
    h = {"X-User-Id": user}
    if key:
        h["Idempotency-Key"] = key
    return c.post("/receipts", files={"file": ("c.png", data, "image/png")}, data={"note": note}, headers=h)


GOOD_ITEMS = [{"name": "Хліб", "quantity": 1, "unit_price": 30.0, "line_total": 30.0},
              {"name": "Молоко", "quantity": 2, "unit_price": 42.0, "line_total": 84.0}]


def test_full_happy_path(settings):
    c, p = client(settings)
    # 0. сторінка і межі введення від сервера
    page = c.get("/")
    assert page.status_code == 200 and "script-src 'self'" in page.headers["content-security-policy"]
    cfg = c.get("/api/ui-config").json()
    assert cfg["note_max_chars"] == M.NOTE_MAX and "image/png" in cfg["accepted_types"]
    # 1. створення: результат із походженням і сигналами з коду
    r = post(c)
    j = r.json()
    assert r.status_code == 200 and j["state"] == "awaiting_confirmation" and j["edited"] is False
    assert j["meta"]["provider_kind"] == "mock" and "line_arithmetic" in j["checks"]
    rid = j["id"]
    # 2. подвійне надсилання з тим самим ключем: той самий запис, модель не викликано вдруге
    again = post(c)
    assert again.json()["id"] == rid and p.calls == 1
    assert len(c.get("/receipts").json()) == 1
    # 3. правка: сума нова, версія моделі лишається
    r = c.patch(f"/receipts/{rid}", json={"items": GOOD_ITEMS, "total_stated": 114.0})
    e = r.json()
    assert r.status_code == 200 and e["edited"] is True and e["computed_total"] == 114.0 and e["total_matches"] is True
    assert e["original"]["items"][0]["name"] == "Хліб" and e["original"]["total_stated"] == 112.5
    # 4. правка, що не проходить перевірку, — 422 з полями; збережене не змінилось
    bad = c.patch(f"/receipts/{rid}", json={"total_stated": 999.0})
    assert bad.status_code == 422 and bad.json()["error"]["fields"][0]["field"] == "total_stated"
    assert c.get(f"/receipts/{rid}").json()["total_stated"] == 114.0
    # 5. підтвердження: двічі — той самий результат, дія не повторюється
    c1 = c.post(f"/receipts/{rid}/confirm")
    c2 = c.post(f"/receipts/{rid}/confirm")
    assert c1.status_code == c2.status_code == 200 and c1.json() == c2.json() and c1.json()["state"] == "confirmed"
    # 6. після підтвердження правити не можна
    assert c.patch(f"/receipts/{rid}", json={"merchant": "X"}).json()["error"]["kind"] == "conflict"
    # 7. результат видно при поверненні в застосунок (історія)
    row = c.get("/receipts").json()[0]
    assert row["id"] == rid and row["state"] == "confirmed" and row["edited"] is True


def test_failure_path_is_controlled(settings):
    c, p = client(settings, "error_unavailable")
    r = post(c)
    err = r.json()["error"]
    assert r.status_code == 503 and err["kind"] == "unavailable" and err["retryable"] is True and err["request_id"]
    assert r.headers["retry-after"] == "30" and err["retry_after"] == 30
    assert "mock" not in r.text and "Traceback" not in r.text      # внутрішні подробиці не виходять назовні
    assert c.get("/receipts").json() == []                         # помилка нічого не зберегла


def test_non_retryable_kinds_have_no_retry_flag(settings):
    c, _ = client(settings, "invalid_json")
    err = post(c).json()["error"]
    assert err["kind"] == "invalid_output" and err["retryable"] is False


def test_422_is_wrapped_into_unified_format(settings):
    c, p = client(settings)
    r = post(c, note="x" * (M.NOTE_MAX + 1))
    err = r.json()["error"]
    assert r.status_code == 422 and err["kind"] == "invalid_input" and err["request_id"]
    assert err["fields"][0]["field"] == "note" and p.calls == 0
    r = c.post("/receipts", data={"note": ""})                      # немає файлу
    assert r.status_code == 422 and r.json()["error"]["fields"][0]["field"] == "file"


def test_owner_cannot_touch_foreign_receipt(settings):
    c, _ = client(settings)
    rid = post(c, user="alice").json()["id"]
    h = {"X-User-Id": "bob"}
    assert c.patch(f"/receipts/{rid}", json={"merchant": "X"}, headers=h).status_code == 404
    assert c.post(f"/receipts/{rid}/confirm", headers=h).status_code == 404
    assert c.get("/receipts", headers=h).json() == []
    assert c.get(f"/receipts/{rid}", headers={"X-User-Id": "alice"}).json()["state"] == "awaiting_confirmation"


def test_not_receipt_cannot_be_confirmed(settings):
    c, _ = client(settings, "not_receipt")
    rid = post(c).json()["id"]
    assert c.post(f"/receipts/{rid}/confirm").status_code == 409


def test_model_text_is_data_not_markup(settings, monkeypatch):
    """Сервер віддає текст як є (JSON), а сторінка вставляє його лише як текст: innerHTML у клієнті немає, CSP без inline."""
    monkeypatch.setitem(mock.GOOD, "merchant", "<img src=x onerror=alert(1)>")
    c, _ = client(settings)
    assert post(c).json()["merchant"] == "<img src=x onerror=alert(1)>"
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert banned not in js
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "onclick=" not in html and "<script>" not in html     # немає inline-скриптів, які CSP усе одно заблокує


def test_old_database_is_migrated(tmp_path):
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE receipts (id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, created_at TEXT NOT NULL, result_json TEXT NOT NULL)")
    old = ('{"id":"abc","status":"ok","items":[],"meta":{"model":"m","template_version":"v2","schema_version":2,"attempts":1}}')
    db.execute("INSERT INTO receipts VALUES ('abc','demo','2026-11-01T10:00:00+00:00',?)", (old,))
    db.commit(); db.close()
    repo = Repo(path)
    r = repo.get("abc", "demo")
    assert r.state == "awaiting_confirmation" and r.meta.provider_kind == "main"
