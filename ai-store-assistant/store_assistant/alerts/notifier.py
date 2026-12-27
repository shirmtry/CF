"""Alert notifiers (Telegram Bot API, generic webhook) with bounded 429/5xx retries."""

from __future__ import annotations

import hashlib
import hmac
import json
import random
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import httpx

from store_assistant.config import Settings
from store_assistant.domain import Alert, iso
from store_assistant.resilience import RetryPolicy, policy_from_settings, request_with_retry


@dataclass(slots=True)
class NotifierResult:
    channel: str
    delivered: bool
    status_code: int | None = None
    attempts: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "delivered": self.delivered,
            "status_code": self.status_code,
            "attempts": self.attempts,
            "error": self.error,
        }


class BaseNotifier(ABC):
    channel: str = "notifier"

    @property
    @abstractmethod
    def enabled(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def send(self, alert: Alert) -> NotifierResult:
        raise NotImplementedError


def format_alert_text(alert: Alert) -> str:
    lines = [
        f"[{alert.severity.upper()}] {alert.rule}",
        alert.message,
        f"Store: {alert.store_id} | Camera: {alert.camera_id or '-'} | Time: {iso(alert.created_at)}",
        f"Alert ID: {alert.alert_id}",
    ]
    return "\n".join(lines)


def _response_error(response: httpx.Response | None, outcome_error: str | None) -> str | None:
    if response is None:
        return outcome_error or "no response"
    if 200 <= response.status_code < 300:
        return None
    return outcome_error or f"HTTP {response.status_code}"


class TelegramNotifier(BaseNotifier):
    channel = "telegram"

    def __init__(
        self,
        bot_token: str | None,
        chat_id: str | None,
        *,
        client: httpx.Client | None = None,
        policy: RetryPolicy | None = None,
        timeout: float = 10.0,
        sleep: Callable[[float], Any] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self._token = (bot_token or "").strip()
        self._chat_id = str(chat_id).strip() if chat_id is not None else ""
        self._client = client
        self._owns_client = client is None
        self._policy = policy or RetryPolicy()
        self._timeout = float(timeout)
        self._sleep = sleep
        self._rng = rng

    @property
    def enabled(self) -> bool:
        return bool(self._token and self._chat_id)

    def __repr__(self) -> str:  # never leak the token
        return f"TelegramNotifier(enabled={self.enabled}, chat_id={'***' if self._chat_id else ''})"

    def send(self, alert: Alert) -> NotifierResult:
        return self.send_message(format_alert_text(alert))

    def send_message(self, text: str, chat_id: str | None = None) -> NotifierResult:
        target_chat = str(chat_id).strip() if chat_id is not None else self._chat_id
        if not self._token or not target_chat:
            return NotifierResult(self.channel, False, error="telegram not configured")
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        payload = {
            "chat_id": target_chat,
            "text": text,
            "disable_web_page_preview": True,
        }
        client = self._client
        if client is None:
            client = httpx.Client(timeout=self._timeout)
        try:
            outcome = request_with_retry(
                lambda: client.post(url, json=payload),
                self._policy,
                sleep=self._sleep,
                rng=self._rng,
            )
        except Exception as exc:
            return NotifierResult(
                self.channel, False, attempts=self._policy.max_retries + 1, error=type(exc).__name__
            )
        finally:
            if self._owns_client and client is not None:
                client.close()
        response = outcome.response
        delivered = response is not None and 200 <= response.status_code < 300
        error = _response_error(response, outcome.last_error)
        if delivered and response is not None:
            try:
                body = response.json()
                if isinstance(body, dict) and body.get("ok") is False:
                    delivered = False
                    error = str(body.get("description") or "telegram api error")
            except ValueError:
                pass
        return NotifierResult(
            channel=self.channel,
            delivered=delivered,
            status_code=response.status_code if response is not None else None,
            attempts=outcome.attempts,
            error=error,
        )


class WebhookNotifier(BaseNotifier):
    channel = "webhook"

    def __init__(
        self,
        url: str | None,
        secret: str | None = None,
        *,
        client: httpx.Client | None = None,
        policy: RetryPolicy | None = None,
        timeout: float = 10.0,
        sleep: Callable[[float], Any] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self._url = (url or "").strip()
        self._secret = secret or None
        self._client = client
        self._owns_client = client is None
        self._policy = policy or RetryPolicy()
        self._timeout = float(timeout)
        self._sleep = sleep
        self._rng = rng

    @property
    def enabled(self) -> bool:
        return bool(self._url)

    def __repr__(self) -> str:
        return f"WebhookNotifier(enabled={self.enabled})"

    def build_request(self, alert: Alert) -> tuple[bytes, dict[str, str]]:
        body = json.dumps(alert.to_dict(), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-Store-Assistant-Event": "alert",
            "X-Store-Assistant-Delivery": alert.alert_id,
        }
        if self._secret:
            signature = hmac.new(self._secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
            headers["X-Store-Assistant-Signature"] = f"sha256={signature}"
        return body, headers

    def send(self, alert: Alert) -> NotifierResult:
        if not self.enabled:
            return NotifierResult(self.channel, False, error="webhook not configured")
        body, headers = self.build_request(alert)
        client = self._client
        if client is None:
            client = httpx.Client(timeout=self._timeout)
        try:
            outcome = request_with_retry(
                lambda: client.post(self._url, content=body, headers=headers),
                self._policy,
                sleep=self._sleep,
                rng=self._rng,
            )
        except Exception as exc:
            return NotifierResult(
                self.channel, False, attempts=self._policy.max_retries + 1, error=type(exc).__name__
            )
        finally:
            if self._owns_client and client is not None:
                client.close()
        response = outcome.response
        delivered = response is not None and 200 <= response.status_code < 300
        error = _response_error(response, outcome.last_error)
        return NotifierResult(
            channel=self.channel,
            delivered=delivered,
            status_code=response.status_code if response is not None else None,
            attempts=outcome.attempts,
            error=error,
        )


class AlertDispatcher:
    def __init__(self, notifiers: Iterable[BaseNotifier] = ()) -> None:
        self.notifiers: list[BaseNotifier] = [n for n in notifiers if n.enabled]

    def add(self, notifier: BaseNotifier) -> None:
        if notifier.enabled:
            self.notifiers.append(notifier)

    @property
    def channels(self) -> list[str]:
        return [n.channel for n in self.notifiers]

    def dispatch(self, alert: Alert) -> list[NotifierResult]:
        results: list[NotifierResult] = []
        for notifier in self.notifiers:
            try:
                results.append(notifier.send(alert))
            except Exception as exc:  # never let a notifier break the pipeline
                results.append(NotifierResult(notifier.channel, False, error=type(exc).__name__))
        return results

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], Any] = time.sleep,
        rng: random.Random | None = None,
    ) -> "AlertDispatcher":
        policy = policy_from_settings(settings)
        notifiers: list[BaseNotifier] = []
        if settings.telegram_bot_token and settings.telegram_chat_id:
            notifiers.append(
                TelegramNotifier(
                    settings.telegram_bot_token,
                    settings.telegram_chat_id,
                    client=client,
                    policy=policy,
                    timeout=settings.http_timeout_seconds,
                    sleep=sleep,
                    rng=rng,
                )
            )
        if settings.webhook_url:
            notifiers.append(
                WebhookNotifier(
                    settings.webhook_url,
                    settings.webhook_secret,
                    client=client,
                    policy=policy,
                    timeout=settings.http_timeout_seconds,
                    sleep=sleep,
                    rng=rng,
                )
            )
        return cls(notifiers)
