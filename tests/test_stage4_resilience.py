import json
import time
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import AppError
from app.main import create_app
from app.providers.mock import MockProvider
from app.resilience import CircuitBreaker, ResultCache, UserRateLimiter, deadline_var
from app.budget import Budget
from app.gateway import Gateway
from app.providers.base import LLMRequest

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 200
REQ = LLMRequest(messages=[{"role": "user", "content": "x"}], model="m", temperature=0,
                 max_tokens=10)


def test_retry_attempt_limit_is_first_plus_configured_retries():
    p = MockProvider("error_timeout")
    g = Gateway(p, Budget(1, 100), retries=2, backoff=0, sleep=lambda _: None,
                breaker=CircuitBreaker("test", threshold=10))
    with pytest.raises(AppError):
        g.complete(REQ, purpose="test")
    assert p.calls == 3


def test_deadline_is_shared_and_stops_before_call():
    p = MockProvider("ok")
    token = deadline_var.set(time.monotonic() - 1)
    try:
        with pytest.raises(AppError) as e:
            Gateway(p, Budget(1, 10)).complete(REQ, purpose="test")
        assert e.value.kind == "timeout" and p.calls == 0
    finally:
        deadline_var.reset(token)


def test_circuit_counts_only_availability_failures():
    c = CircuitBreaker("x", threshold=2, cooldown_s=30)
    c.failure("auth")
    assert c.health()["state"] == "closed" and c.health()["failures"] == 0
    c.failure("timeout"); c.failure("unavailable")
    assert c.health()["state"] == "open"
    with pytest.raises(AppError): c.before()


def test_user_rate_limiter_has_retry_after():
    now = [0.0]
    l = UserRateLimiter(rate=1, period_s=10, clock=lambda: now[0])
    l.check("owner")
    with pytest.raises(AppError) as e: l.check("owner")
    assert e.value.kind == "user_rate_limit" and e.value.retry_after == 10
    now[0] = 10
    l.check("owner")


def test_cache_key_is_owner_scoped_and_ttl_expires():
    now = [0.0]
    c = ResultCache(ttl_s=5, clock=lambda: now[0])
    class S:
        llm_model="m"; llm_model_version="1"; structured_mode="json_schema"; llm_provider="mock"
        ocr_engine="off"; ocr_langs="eng"; fx_provider="off"; price_in_per_1m=0; price_out_per_1m=0
        prompts_dir="/missing"
    a = c.key("alice", PNG, "", S()); b = c.key("bob", PNG, "", S())
    assert a != b
    now[0] = 6
    assert c.get(a) is None


def _post(client, owner="alice", idem=None):
    headers = {"X-User-Id": owner}
    if idem: headers["Idempotency-Key"] = idem
    return client.post("/receipts", files={"file": ("r.png", PNG, "image/png")}, data={"note": ""}, headers=headers)


def test_cache_hit_is_visible_and_does_not_call_model(tmp_path):
    s = Settings(db_path=":memory:", jsonl_path=str(tmp_path/"events.jsonl"), cache_ttl_s=60)
    p = MockProvider("ok")
    c = TestClient(create_app(s, provider=p))
    first = _post(c).json()
    second = _post(c).json()
    assert p.calls == 1
    assert first["meta"]["provider_kind"] == "mock"
    assert second["meta"]["provider_kind"] == "cache"


def test_cache_is_not_shared_between_owners(tmp_path):
    s = Settings(db_path=":memory:", jsonl_path=str(tmp_path/"events.jsonl"))
    p = MockProvider("ok"); c = TestClient(create_app(s, provider=p))
    assert _post(c, "alice").status_code == 200
    assert _post(c, "bob").status_code == 200
    assert p.calls == 2


def test_per_user_limit_and_request_id(tmp_path):
    s = Settings(db_path=":memory:", jsonl_path=str(tmp_path/"events.jsonl"), user_rate_limit=1)
    c = TestClient(create_app(s, provider=MockProvider("ok")))
    h = c.get("/health", headers={"X-Request-ID": "trace-stage4-01"})
    assert h.headers["X-Request-ID"] == "trace-stage4-01"
    assert h.json()["circuits"]["llm"]["state"] == "closed"
    assert _post(c).status_code == 200
    r = _post(c)
    assert r.status_code == 429
    assert r.headers["Retry-After"]
    assert r.json()["error"]["kind"] == "user_rate_limit"


def test_jsonl_contains_trace_but_not_user_text_or_secret(tmp_path):
    path = tmp_path/"events.jsonl"
    s = Settings(db_path=":memory:", jsonl_path=str(path))
    c = TestClient(create_app(s, provider=MockProvider("ok")))
    response = c.post("/receipts", files={"file": ("r.png", PNG, "image/png")},
                      data={"note": "PRIVATE_NOTE_123"}, headers={"X-Request-ID": "trace-safe-123"})
    assert response.status_code == 200
    lines = [json.loads(x) for x in path.read_text().splitlines()]
    assert any(x.get("request_id") == "trace-safe-123" for x in lines)
    dump = path.read_text()
    assert "PRIVATE_NOTE_123" not in dump and "data:image" not in dump and "sk-test" not in dump


def test_every_documented_error_kind_has_same_envelope():
    from app.errors import _TABLE, _HUMAN
    for kind in _TABLE:
        err = AppError(kind)
        payload = err.payload("trace-1")
        assert set(payload) == {"error"}
        assert payload["error"]["kind"] == kind
        assert payload["error"]["request_id"] == "trace-1"
        assert isinstance(payload["error"]["message"], str)
        assert isinstance(payload["error"]["retryable"], bool)
        assert kind in _HUMAN


def test_fx_socket_timeout_really_aborts_slow_connection():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from app.external.fx import NbuFxClient, ExternalError
    class Slow(BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(.25)
            try:
                self.send_response(200); self.end_headers(); self.wfile.write(b"[]")
            except (BrokenPipeError, ConnectionResetError):
                pass
        def log_message(self, *args): pass
    server = HTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = NbuFxClient(timeout_s=.04, retries=0)
    started = time.monotonic()
    try:
        with pytest.raises(ExternalError) as e:
            client._http_get(f"http://127.0.0.1:{server.server_port}/slow")
        assert e.value.kind == "timeout"
        assert time.monotonic() - started < .2
    finally:
        server.shutdown(); server.server_close()


def test_retry_after_is_respected_by_gateway_sleep():
    from app.providers.base import LLMResult
    class Once:
        name = "once"; billable = False
        def __init__(self): self.calls = 0
        def complete(self, req):
            self.calls += 1
            if self.calls == 1: raise AppError("unavailable", server_retry_after=7)
            return LLMResult(text="{}", model="m")
    sleeps = []
    p = Once()
    g = Gateway(p, Budget(1, 10), retries=1, backoff=.01, sleep=sleeps.append)
    g.complete(REQ, purpose="test")
    assert p.calls == 2 and len(sleeps) == 1 and sleeps[0] >= 7


def test_bypass_cache_forces_new_model_call(tmp_path):
    s = Settings(db_path=":memory:", jsonl_path=str(tmp_path/"events.jsonl"))
    p = MockProvider("ok"); c = TestClient(create_app(s, provider=p))
    assert _post(c).status_code == 200
    assert _post(c).json()["meta"]["provider_kind"] == "cache"
    r = c.post("/receipts", files={"file": ("r.png", PNG, "image/png")}, data={"note": ""},
               headers={"X-User-Id": "alice", "X-Bypass-Cache": "true"})
    assert r.status_code == 200 and r.json()["meta"]["provider_kind"] == "mock"
    assert p.calls == 2


def test_cache_owner_invalidation_removes_only_that_owner():
    c = ResultCache()
    class R:
        status = "ok"
        def model_copy(self, deep=False): return self
    c.put("alice-key", R(), owner="alice")
    c.put("bob-key", R(), owner="bob")
    c.invalidate_owner("alice")
    assert c.get("alice-key") is None
    assert c.get("bob-key") is not None


def test_openai_http_read_timeout_aborts_slow_response():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    pytest.importorskip("openai")
    from app.providers.openai_compat import OpenAICompatProvider
    class SlowLLM(BaseHTTPRequestHandler):
        def do_POST(self):
            time.sleep(.3)
            try:
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.end_headers(); self.wfile.write(b'{"choices":[]}')
            except (BrokenPipeError, ConnectionResetError): pass
        def log_message(self, *args): pass
    server = HTTPServer(("127.0.0.1", 0), SlowLLM)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings = Settings(llm_base_url=f"http://127.0.0.1:{server.server_port}/v1",
                        llm_api_key="test-key", connect_timeout_s=.05, read_timeout_s=.05)
    provider = OpenAICompatProvider(settings)
    started = time.monotonic()
    try:
        with pytest.raises(AppError) as e:
            provider.complete(REQ)
        assert e.value.kind == "timeout"
        assert time.monotonic() - started < .25
    finally:
        provider._client.close(); server.shutdown(); server.server_close()


def test_request_id_is_same_in_error_body_and_response(tmp_path):
    s = Settings(db_path=":memory:", jsonl_path=str(tmp_path/"events.jsonl"))
    c = TestClient(create_app(s, provider=MockProvider("ok")))
    r = c.post("/receipts", files={"file": ("x.txt", b"not an image", "text/plain")},
               headers={"X-Request-ID": "trace-error-42"})
    assert r.status_code == 415
    assert r.headers["X-Request-ID"] == "trace-error-42"
    assert r.json()["error"]["request_id"] == "trace-error-42"


def test_ai_kill_switch_is_visible_and_prevents_model_call(tmp_path):
    s = Settings(db_path=":memory:", jsonl_path=str(tmp_path/"events.jsonl"), ai_enabled=False)
    p = MockProvider("ok"); c = TestClient(create_app(s, provider=p))
    assert c.get("/health").json()["ai_enabled"] is False
    r = _post(c)
    assert r.status_code == 503 and r.json()["error"]["kind"] == "unavailable"
    assert p.calls == 0


def test_unknown_route_uses_common_not_found_envelope():
    s = Settings(db_path=":memory:", jsonl_path="/tmp/chekscan-stage4-errors.jsonl")
    c = TestClient(create_app(s, provider=MockProvider("ok")))
    r = c.get("/route-that-does-not-exist", headers={"X-Request-ID": "trace-404"})
    assert r.status_code == 404
    assert r.json()["error"]["kind"] == "not_found"
    assert r.json()["error"]["request_id"] == "trace-404"


def test_jsonl_fields_are_allowlisted(tmp_path):
    from app.telemetry import _ALLOWED
    path = tmp_path/"events.jsonl"
    s = Settings(db_path=":memory:", jsonl_path=str(path))
    c = TestClient(create_app(s, provider=MockProvider("ok")))
    assert _post(c).status_code == 200
    for line in path.read_text().splitlines():
        row = json.loads(line)
        assert set(row) <= (_ALLOWED | {"event"})


def test_gateway_rate_limit_retries_only_within_retry_budget():
    from app.providers.base import LLMResult
    class Limited:
        name = "limited"; billable = False
        def __init__(self): self.calls = 0
        def complete(self, req):
            self.calls += 1
            if self.calls < 3: raise AppError("rate_limit", server_retry_after=0)
            return LLMResult(text="{}", model="m")
    p = Limited(); g = Gateway(p, Budget(1, 10), retries=2, backoff=0, sleep=lambda _: None)
    assert g.complete(REQ, purpose="test").model == "m"
    assert p.calls == 3


def test_concurrency_limit_returns_controlled_503(tmp_path):
    s = Settings(db_path=":memory:", jsonl_path=str(tmp_path/"events.jsonl"), max_concurrent=1)
    c = TestClient(create_app(s, provider=MockProvider("ok")))
    service = c.app.state.service
    assert service.concurrency.acquire(blocking=False)
    try:
        r = _post(c)
        assert r.status_code == 503
        assert r.json()["error"]["kind"] == "unavailable"
        assert r.headers["Retry-After"] == "5"
    finally:
        service.concurrency.release()


def test_sqlite_storage_failure_becomes_internal_without_details(tmp_path):
    import sqlite3
    s = Settings(db_path=":memory:", jsonl_path=str(tmp_path/"events.jsonl"))
    c = TestClient(create_app(s, provider=MockProvider("ok")), raise_server_exceptions=False)
    def broken_save(*args, **kwargs):
        raise sqlite3.OperationalError("PRIVATE_DB_PATH / secret")
    c.app.state.service.repo.save = broken_save
    r = _post(c)
    assert r.status_code == 500
    assert r.json()["error"]["kind"] == "internal"
    assert "PRIVATE_DB_PATH" not in r.text and "secret" not in r.text
