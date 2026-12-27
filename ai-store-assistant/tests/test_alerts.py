from __future__ import annotations

import json
import random
from datetime import datetime, timezone

import httpx
import pytest

from store_assistant.alerts import (
    AlertDispatcher,
    BaseNotifier,
    NotifierResult,
    TelegramNotifier,
    WebhookNotifier,
    format_alert_text,
)
from store_assistant.config import Settings
from store_assistant.domain import Alert
from store_assistant.resilience import RetryPolicy

ALERT = Alert(
    alert_id="alert_test",
    store_id="store-1",
    camera_id="cam-1",
    run_id="run-1",
    rule="restricted_zone_intrusion",
    severity="high",
    message="Track 1 entered restricted zone",
    created_at=datetime(2026, 12, 27, 6, 0, 0, tzinfo=timezone.utc),
)


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_format_alert_text_contains_key_fields():
    text = format_alert_text(ALERT)
    assert "[HIGH]" in text and "restricted_zone_intrusion" in text
    assert "store-1" in text and "alert_test" in text


def test_telegram_disabled_and_repr_hides_token():
    notifier = TelegramNotifier(None, None)
    assert notifier.enabled is False
    result = notifier.send(ALERT)
    assert result.delivered is False and "not configured" in (result.error or "")
    notifier2 = TelegramNotifier("super-secret-token", "123")
    assert "super-secret-token" not in repr(notifier2)


def test_telegram_send_success_and_payload():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    notifier = TelegramNotifier("token-123", "999", client=_client(handler))
    result = notifier.send(ALERT)
    assert result.delivered is True and result.status_code == 200 and result.attempts == 1
    assert seen["path"] == "/bottoken-123/sendMessage"
    assert seen["body"]["chat_id"] == "999"
    assert "restricted_zone_intrusion" in seen["body"]["text"]


def test_telegram_retries_429_with_retry_after_and_503_with_backoff():
    statuses = [429, 503, 200]
    headers = [{"Retry-After": "0.25"}, {}, {}]
    calls = {"n": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        idx = calls["n"]
        calls["n"] += 1
        return httpx.Response(statuses[idx], headers=headers[idx], json={"ok": idx == 2})

    notifier = TelegramNotifier(
        "token",
        "123",
        client=_client(handler),
        policy=RetryPolicy(max_retries=2, base_delay=0.5, max_delay=2.0, jitter_ratio=0.0),
        sleep=sleeps.append,
    )
    result = notifier.send(ALERT)
    assert result.delivered is True and result.attempts == 3
    assert sleeps == [0.25, 1.0]


def test_telegram_exhausted_retries_and_api_error_do_not_leak_token():
    calls = {"n": 0}

    def handler_503(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, json={"ok": False})

    notifier = TelegramNotifier(
        "token-secret-xyz",
        "123",
        client=_client(handler_503),
        policy=RetryPolicy(max_retries=1, base_delay=0.0, jitter_ratio=0.0),
        sleep=lambda _: None,
    )
    result = notifier.send(ALERT)
    assert result.delivered is False and result.status_code == 503 and result.attempts == 2
    assert calls["n"] == 2
    assert "token-secret-xyz" not in (result.error or "")
    assert "token-secret-xyz" not in repr(result)

    def handler_ok_false(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "description": "chat not found"})

    notifier2 = TelegramNotifier("token", "123", client=_client(handler_ok_false))
    result2 = notifier2.send(ALERT)
    assert result2.delivered is False and "chat not found" in (result2.error or "")


def test_telegram_transport_error_is_sanitized():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection failed")

    notifier = TelegramNotifier(
        "token-secret",
        "123",
        client=_client(handler),
        policy=RetryPolicy(max_retries=1, base_delay=0.0, jitter_ratio=0.0),
        sleep=lambda _: None,
    )
    result = notifier.send(ALERT)
    assert result.delivered is False and result.attempts == 2
    assert result.error == "ConnectError"
    assert "token-secret" not in (result.error or "")


def test_webhook_signature_and_retry():
    calls = {"n": 0}
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        captured["headers"] = dict(request.headers)
        captured["body"] = request.content
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(204)

    sleeps: list[float] = []
    notifier = WebhookNotifier(
        "https://example.invalid/hook",
        "topsecret",
        client=_client(handler),
        policy=RetryPolicy(max_retries=2, base_delay=0.1, jitter_ratio=0.0),
        sleep=sleeps.append,
    )
    result = notifier.send(ALERT)
    assert result.delivered is True and result.attempts == 2
    assert sleeps == []
    headers = captured["headers"]
    signature = headers.get("x-store-assistant-signature")
    assert signature and signature.startswith("sha256=")
    import hashlib
    import hmac

    expected = hmac.new(b"topsecret", captured["body"], hashlib.sha256).hexdigest()
    assert signature == f"sha256={expected}"
    assert headers.get("x-store-assistant-delivery") == "alert_test"
    payload = json.loads(captured["body"].decode("utf-8"))
    assert payload["alert_id"] == "alert_test" and payload["severity"] == "high"

    disabled = WebhookNotifier(None)
    assert disabled.enabled is False
    assert disabled.send(ALERT).delivered is False


class _BrokenNotifier(BaseNotifier):
    channel = "broken"

    @property
    def enabled(self) -> bool:
        return True

    def send(self, alert: Alert) -> NotifierResult:
        raise RuntimeError("boom")


class _RecordingNotifier(BaseNotifier):
    channel = "recording"

    def __init__(self) -> None:
        self.alerts: list[Alert] = []

    @property
    def enabled(self) -> bool:
        return True

    def send(self, alert: Alert) -> NotifierResult:
        self.alerts.append(alert)
        return NotifierResult(self.channel, True, 200, 1)


def test_dispatcher_isolates_failures_and_builds_from_settings():
    recorder = _RecordingNotifier()
    dispatcher = AlertDispatcher([_BrokenNotifier(), recorder])
    results = dispatcher.dispatch(ALERT)
    assert [r.channel for r in results] == ["broken", "recording"]
    assert results[0].delivered is False and results[0].error == "RuntimeError"
    assert results[1].delivered is True
    assert recorder.alerts == [ALERT]

    empty = Settings(telegram_bot_token=None, telegram_chat_id=None, webhook_url=None)
    assert AlertDispatcher.from_settings(empty).channels == []
    configured = Settings(
        telegram_bot_token="tok",
        telegram_chat_id="42",
        webhook_url="https://example.invalid/hook",
        webhook_secret="sec",
    )
    built = AlertDispatcher.from_settings(configured)
    assert built.channels == ["telegram", "webhook"]
    for notifier in built.notifiers:
        assert "tok" not in repr(notifier)
