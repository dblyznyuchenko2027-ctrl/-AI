import logging

import pytest

from app.budget import Budget
from app.errors import AppError
from app.gateway import Gateway
from app.providers.base import LLMRequest
from app.providers.mock import MockProvider
from app.providers.recorded import RecordedProvider, request_key
from app.telemetry import mask, register_secret

REQ = LLMRequest(messages=[{"role": "user", "content": "привіт"}], model="m", temperature=0.0, max_tokens=10,
                 schema_name="S", response_schema={"type": "object"})


def test_budget_stops_with_budget_error():
    b = Budget(max_usd=10, max_calls=2)
    b.reserve(); b.reserve()
    with pytest.raises(AppError) as e:
        b.reserve()
    assert e.value.kind == "budget"


def test_budget_usd_limit():
    b = Budget(max_usd=0.01, max_calls=100)
    b.reserve(); b.add_cost(0.02)
    with pytest.raises(AppError):
        b.reserve()


def test_gateway_retries_only_retryable(monkeypatch):
    p = MockProvider("error_timeout")
    g = Gateway(p, Budget(1, 100), retries=2, sleep=lambda s: None)
    with pytest.raises(AppError) as e:
        g.complete(REQ, purpose="t")
    assert e.value.kind == "timeout" and p.calls == 3   # 1 + 2 повтори


def test_recorded_record_then_replay_and_missing(tmp_path):
    rec = RecordedProvider(str(tmp_path), "record", inner=MockProvider("ok"))
    r1 = rec.complete(REQ)
    replay = RecordedProvider(str(tmp_path), "replay")
    assert replay.complete(REQ).text == r1.text
    changed = LLMRequest(**{**REQ.__dict__, "messages": [{"role": "user", "content": "привіт!"}]})
    with pytest.raises(AppError) as e:
        replay.complete(changed)                         # зміна одного символу → нового запису немає
    assert e.value.kind == "recording_missing"


def test_recording_key_depends_on_image_bytes_and_params():
    def with_img(url):
        return LLMRequest(messages=[{"role": "user", "content": [
            {"type": "text", "text": "x"}, {"type": "image_url", "image_url": {"url": url}}]}],
            model="m", temperature=0.0, max_tokens=10)
    assert request_key(with_img("data:a")) != request_key(with_img("data:b"))
    assert request_key(with_img("data:a")) == request_key(with_img("data:a"))


def test_mask_hides_registered_and_pattern_secrets():
    register_secret("мій-ключ-12345")
    out = mask("ключ мій-ключ-12345, sk-abcdefghijk, Bearer tok123, 4111 1111 1111 1111")
    assert "мій-ключ-12345" not in out and "sk-abcdefghijk" not in out and "4111" not in out


def test_openai_exceptions_are_translated():
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    from app.providers.openai_compat import _translate
    r = httpx.Request("POST", "http://x")
    assert _translate(openai.APITimeoutError(request=r)).kind == "timeout"
    assert _translate(openai.APIConnectionError(request=r)).kind == "unavailable"
