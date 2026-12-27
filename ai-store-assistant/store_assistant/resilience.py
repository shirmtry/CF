"""Bounded retry/backoff helpers for HTTP 429/5xx and flaky network calls.

Rules:
- bounded retries (never infinite loops);
- honor Retry-After (seconds or HTTP-date) when present;
- exponential backoff with jitter otherwise;
- only retry transient statuses / transport errors;
- stop if Retry-After exceeds the configured ceiling.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

RETRYABLE_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})


@dataclass(slots=True)
class RetryPolicy:
    max_retries: int = 2
    base_delay: float = 0.5
    max_delay: float = 8.0
    max_retry_after: float = 60.0
    jitter_ratio: float = 0.25
    retry_statuses: frozenset[int] = field(default_factory=lambda: RETRYABLE_STATUSES)

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if self.base_delay < 0:
            raise ValueError("base_delay must be >= 0")
        if self.max_delay < 0:
            raise ValueError("max_delay must be >= 0")


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Parse Retry-After as delta seconds or HTTP-date. Returns non-negative seconds."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if parsed is None:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        reference = now or datetime.now(timezone.utc)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=timezone.utc)
        return max(0.0, (parsed - reference.astimezone(timezone.utc)).total_seconds())
    if seconds < 0:
        return 0.0
    return seconds


def backoff_delay(
    attempt: int,
    policy: RetryPolicy,
    retry_after: float | None = None,
    rng: random.Random | None = None,
) -> float:
    """Compute delay before retry number `attempt` (1-based)."""
    if retry_after is not None:
        return max(0.0, float(retry_after))
    exponential = policy.base_delay * (2 ** max(0, attempt - 1))
    capped = min(policy.max_delay, exponential)
    generator = rng or random
    jitter = capped * policy.jitter_ratio * generator.random()
    return min(policy.max_delay, capped + jitter)


@dataclass(slots=True)
class RetryOutcome:
    response: httpx.Response | None
    attempts: int
    delays: list[float]
    last_error: str | None = None
    stopped_for_retry_after: bool = False


def request_with_retry(
    request_fn: Callable[[], httpx.Response],
    policy: RetryPolicy | None = None,
    *,
    sleep: Callable[[float], Any] = time.sleep,
    rng: random.Random | None = None,
    now: Callable[[], datetime] | None = None,
    on_retry: Callable[[int, int | str, float], None] | None = None,
) -> RetryOutcome:
    """Call request_fn with bounded retries.

    Returns the final response (even if it is a retryable status after exhausting
    retries) or raises the last transport error after exhausting retries.
    """
    policy = policy or RetryPolicy()
    delays: list[float] = []
    attempts = 0
    last_error: str | None = None
    last_response: httpx.Response | None = None

    while attempts <= policy.max_retries:
        attempts += 1
        try:
            response = request_fn()
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempts > policy.max_retries:
                raise
            delay = backoff_delay(attempts, policy, rng=rng)
            delays.append(delay)
            if on_retry:
                on_retry(attempts, type(exc).__name__, delay)
            if delay > 0:
                sleep(delay)
            continue

        last_response = response
        if response.status_code not in policy.retry_statuses:
            return RetryOutcome(response=response, attempts=attempts, delays=delays, last_error=last_error)

        if attempts > policy.max_retries:
            return RetryOutcome(
                response=response,
                attempts=attempts,
                delays=delays,
                last_error=last_error or f"HTTP {response.status_code}",
            )

        retry_after = parse_retry_after(response.headers.get("Retry-After"), now=now() if now else None)
        delay = backoff_delay(attempts, policy, retry_after=retry_after, rng=rng)
        if retry_after is not None and retry_after > policy.max_retry_after:
            return RetryOutcome(
                response=response,
                attempts=attempts,
                delays=delays,
                last_error=f"Retry-After {retry_after:.1f}s exceeds ceiling {policy.max_retry_after:.1f}s",
                stopped_for_retry_after=True,
            )
        delays.append(delay)
        if on_retry:
            on_retry(attempts, response.status_code, delay)
        if delay > 0:
            sleep(delay)

    return RetryOutcome(response=last_response, attempts=attempts, delays=delays, last_error=last_error)


def policy_from_settings(settings: Any) -> RetryPolicy:
    return RetryPolicy(
        max_retries=int(settings.http_max_retries),
        base_delay=float(settings.http_backoff_base),
        max_delay=float(settings.http_backoff_max),
        max_retry_after=float(settings.http_max_retry_after),
    )
