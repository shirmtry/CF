from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from store_assistant.resilience import (
    RetryPolicy,
    backoff_delay,
    parse_retry_after,
    request_with_retry,
)


def test_parse_retry_after_seconds_and_http_date():
    assert parse_retry_after("3") == 3.0
    assert parse_retry_after("0.5") == 0.5
    assert parse_retry_after("-2") == 0.0
    assert parse_retry_after("") is None
    assert parse_retry_after("garbage") is None
    now = datetime(2026, 12, 27, 6, 0, 0, tzinfo=timezone.utc)
    future = "Sun, 27 Dec 2026 06:00:10 GMT"
    assert parse_retry_after(future, now=now) == pytest.approx(10.0)
    past = "Sun, 27 Dec 2026 05:59:00 GMT"
    assert parse_retry_after(past, now=now) == 0.0


def test_backoff_is_exponential_bounded_and_has_jitter():
    policy = RetryPolicy(max_retries=5, base_delay=1.0, max_delay=5.0, jitter_ratio=0.25)
    rng = random.Random(42)
    values = [backoff_delay(i, policy, rng=rng) for i in range(1, 6)]
    assert values[0] >= 1.0
    assert all(v <= 5.0 for v in values)
    assert values[2] >= 4.0
    assert values[-1] <= 5.0
    # deterministic with a fixed RNG and different from no jitter
    assert backoff_delay(1, policy, retry_after=2.5, rng=rng) == 2.5
    assert 1.0 < values[0] < 1.25


def _sequence_transport(statuses: list[int], headers: list[dict[str, str]] | None = None):
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        idx = min(calls["count"], len(statuses) - 1)
        calls["count"] += 1
        hdrs = headers[idx] if headers else {}
        return httpx.Response(statuses[idx], headers=hdrs, json={"attempt": calls["count"]})

    return httpx.MockTransport(handler), calls


def test_retry_503_then_success_bounded_with_backoff():
    transport, calls = _sequence_transport([503, 503, 200])
    client = httpx.Client(transport=transport)
    sleeps: list[float] = []
    outcome = request_with_retry(
        lambda: client.get("http://test.local/"),
        RetryPolicy(max_retries=2, base_delay=0.1, max_delay=1.0, jitter_ratio=0.0),
        sleep=sleeps.append,
        rng=random.Random(1),
    )
    assert outcome.response is not None and outcome.response.status_code == 200
    assert outcome.attempts == 3
    assert calls["count"] == 3
    assert sleeps == [0.1, 0.2]


def test_retry_429_honors_retry_after_header():
    transport, calls = _sequence_transport([429, 200], headers=[{"Retry-After": "0.75"}, {}])
    client = httpx.Client(transport=transport)
    sleeps: list[float] = []
    outcome = request_with_retry(
        lambda: client.get("http://test.local/"),
        RetryPolicy(max_retries=3, base_delay=0.1, max_delay=5.0, jitter_ratio=0.0),
        sleep=sleeps.append,
    )
    assert outcome.response is not None and outcome.response.status_code == 200
    assert outcome.attempts == 2
    assert sleeps == [0.75]


def test_retry_stops_when_retry_after_exceeds_ceiling():
    transport, calls = _sequence_transport([429, 200], headers=[{"Retry-After": "120"}, {}])
    client = httpx.Client(transport=transport)
    sleeps: list[float] = []
    outcome = request_with_retry(
        lambda: client.get("http://test.local/"),
        RetryPolicy(max_retries=3, base_delay=0.1, max_retry_after=60.0),
        sleep=sleeps.append,
    )
    assert outcome.stopped_for_retry_after is True
    assert outcome.response is not None and outcome.response.status_code == 429
    assert outcome.attempts == 1
    assert sleeps == []
    assert calls["count"] == 1


def test_retry_exhaustion_is_bounded():
    transport, calls = _sequence_transport([503])
    client = httpx.Client(transport=transport)
    outcome = request_with_retry(
        lambda: client.get("http://test.local/"),
        RetryPolicy(max_retries=2, base_delay=0.0, jitter_ratio=0.0),
        sleep=lambda _: None,
    )
    assert outcome.attempts == 3
    assert calls["count"] == 3
    assert outcome.response.status_code == 503


def test_non_retryable_status_not_retried():
    transport, calls = _sequence_transport([400, 200])
    client = httpx.Client(transport=transport)
    outcome = request_with_retry(
        lambda: client.post("http://test.local/"),
        RetryPolicy(max_retries=4, base_delay=0.0),
        sleep=lambda _: None,
    )
    assert outcome.attempts == 1
    assert calls["count"] == 1
    assert outcome.response.status_code == 400


def test_transport_error_retried_then_raises():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] < 2:
            raise httpx.ConnectError("offline")
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    outcome = request_with_retry(
        lambda: client.get("http://test.local/"),
        RetryPolicy(max_retries=1, base_delay=0.0, jitter_ratio=0.0),
        sleep=lambda _: None,
    )
    assert outcome.response.status_code == 200
    assert calls["count"] == 2

    def always_fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("still offline")

    client2 = httpx.Client(transport=httpx.MockTransport(always_fail))
    with pytest.raises(httpx.ConnectError):
        request_with_retry(
            lambda: client2.get("http://test.local/"),
            RetryPolicy(max_retries=1, base_delay=0.0, jitter_ratio=0.0),
            sleep=lambda _: None,
        )
