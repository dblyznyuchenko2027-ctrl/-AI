"""Етап 3: зовнішній API (курс НБУ). Мережа заблокована conftest, тому клієнт отримує підставну функцію запиту."""
import json
from datetime import date

import pytest

from app.external.fx import ExternalError, FxQuote, MockFxClient, NbuFxClient, ResilientFx

D = date(2026, 11, 7)  # субота


def body(rate=41.9, cc="USD", d="06.11.2026"):
    return json.dumps([{"r030": 840, "txt": "Долар США", "rate": rate, "cc": cc, "exchangedate": d}]).encode()


def nbu(fetch):
    return NbuFxClient(fetch=fetch, sleep=lambda s: None)


def test_url_is_built_from_validated_parts():
    urls = []
    nbu(lambda u: urls.append(u) or body()).rate("USD", D)
    assert urls == ["https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?valcode=USD&date=20261107&json"]
    with pytest.raises(ExternalError) as e:
        nbu(lambda u: body()).rate("USD&x=1", D)                   # не код валюти → до мережі не доходить
    assert e.value.kind == "bad_response"


def test_steps_back_when_no_rate_on_weekend():
    calls = []

    def fetch(u):
        calls.append(u)
        return b"[]" if "date=20261107" in u else body()
    q = nbu(fetch).rate("USD", D)
    assert q.rate == 41.9 and q.rate_date == date(2026, 11, 6) and q.source == "nbu" and len(calls) == 2


def test_no_rate_after_all_steps():
    c = NbuFxClient(fetch=lambda u: b"[]", sleep=lambda s: None, back_days=2)
    with pytest.raises(ExternalError) as e:
        c.rate("XXX", D)
    assert e.value.kind == "no_rate"


def test_retry_only_retryable_errors():
    n = {"calls": 0}

    def flaky(u):
        n["calls"] += 1
        if n["calls"] == 1:
            raise ExternalError("timeout", "t")
        return body()
    assert nbu(flaky).rate("USD", D).rate == 41.9 and n["calls"] == 2

    n["calls"] = 0

    def bad(u):
        n["calls"] += 1
        raise ExternalError("bad_response", "http 404")
    with pytest.raises(ExternalError):
        nbu(bad).rate("USD", D)
    assert n["calls"] == 1                                          # 4xx повторювати марно


@pytest.mark.parametrize("raw", [b"<html>", b'{"a":1}', json.dumps([{"cc": "USD", "rate": -1}]).encode(),
                                 json.dumps([{"cc": "USD", "rate": "abc"}]).encode()])
def test_garbage_response_is_bad_response(raw):
    with pytest.raises(ExternalError) as e:
        nbu(lambda u: raw).rate("USD", D)
    assert e.value.kind == "bad_response"


def test_cache_returns_source_cache_and_saves_calls():
    t = [0.0]
    fx = ResilientFx(MockFxClient(), ttl_s=10, clock=lambda: t[0])
    assert fx.rate("USD", D).source == "mock"
    assert fx.rate("USD", D).source == "cache" and fx.inner.calls == 1
    t[0] = 11                                                       # ttl минув → знову в API
    assert fx.rate("USD", D).source == "mock" and fx.inner.calls == 2


def test_circuit_opens_after_failures_and_closes_after_cooldown():
    t = [0.0]

    class Down:
        name, n = "down", 0

        def rate(self, c, d):
            self.n += 1
            raise ExternalError("unavailable", "x")
    inner = Down()
    fx = ResilientFx(inner, fail_threshold=2, cooldown_s=60, clock=lambda: t[0])
    for _ in range(4):
        with pytest.raises(ExternalError):
            fx.rate("USD", D)
    assert inner.n == 2                                             # третій і четвертий запити API не турбували
    t[0] = 61
    with pytest.raises(ExternalError):
        fx.rate("USD", D)
    assert inner.n == 3


def test_no_rate_does_not_open_circuit():
    fx = ResilientFx(MockFxClient("no_rate"), fail_threshold=1)
    for _ in range(3):
        with pytest.raises(ExternalError) as e:
            fx.rate("USD", D)
        assert e.value.kind == "no_rate"                            # «курсу немає» — не збій сервісу


@pytest.mark.live
def test_live_nbu_usd_rate_is_sane():
    q = NbuFxClient(timeout_s=10).rate("USD", date(2025, 1, 15))
    assert isinstance(q, FxQuote) and 30 < q.rate < 60
