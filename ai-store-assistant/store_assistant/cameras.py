"""Camera/RTSP configuration validation, credential redaction and explicit probing."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from store_assistant.config import Settings
from store_assistant.logging_setup import sanitize_text
from store_assistant.statuses import (
    STATUS_ERROR,
    STATUS_LIVE,
    STATUS_NOT_CONFIGURED,
    STATUS_NOT_VERIFIABLE,
)

ALLOWED_CAMERA_SCHEMES = frozenset({"rtsp", "rtsps", "rtmp", "http", "https"})
MAX_URI_LENGTH = 2048


def redact_uri(uri: object) -> str:
    """Return a URI safe for logs/API: embedded credentials and tokens are masked."""
    text = str(uri or "").strip()
    if not text:
        return ""
    if "://" not in text:
        return sanitize_text(text, max_length=300)
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
        try:
            port = parts.port
        except ValueError:
            port = None
        if port is not None:
            host = f"{host}:{port}"
        if parts.username is not None or parts.password is not None:
            netloc = f"<REDACTED>@{host}"
        else:
            netloc = parts.netloc
        # Camera vendors use arbitrary names for signed query parameters.
        rebuilt = urlunsplit((parts.scheme, netloc, parts.path, "", ""))
        return sanitize_text(rebuilt, max_length=300)
    except ValueError:
        return "<REDACTED>"


def validate_camera_uri(uri: object) -> tuple[bool, str]:
    """Validate a camera source URI without opening any network connection."""
    text = str(uri or "").strip()
    if not text:
        return False, "source_uri is empty"
    if len(text) > MAX_URI_LENGTH:
        return False, f"source_uri exceeds {MAX_URI_LENGTH} characters"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return False, "source_uri contains control characters"
    if text.isdigit():
        index = int(text)
        if index > 64:
            return False, "webcam index is out of range"
        return True, "valid local camera index"
    if "://" not in text:
        return False, "must be rtsp://, rtsps://, rtmp://, http(s):// URL or a numeric webcam index"
    if any(ch.isspace() for ch in text):
        return False, "source_uri must not contain whitespace"
    try:
        parts = urlsplit(text)
        scheme = parts.scheme.lower()
        if scheme not in ALLOWED_CAMERA_SCHEMES:
            return False, f"unsupported URL scheme '{scheme}'"
        if not parts.hostname:
            return False, "URL is missing a host"
        try:
            port = parts.port
        except ValueError:
            return False, "URL has an invalid port"
        if port is not None and not (1 <= port <= 65535):
            return False, "URL port must be in 1..65535"
    except ValueError:
        return False, "URL cannot be parsed"
    return True, "valid camera URL"


def _open_source(uri: str, timeout_seconds: float):
    from store_assistant.ingestion.frame_source import OpenCVFrameSource

    source: int | str = int(uri) if str(uri).strip().isdigit() else uri
    return OpenCVFrameSource(
        source,
        reconnect_attempts=0,
        reconnect_base_delay=0.1,
        reconnect_max_delay=0.5,
        open_timeout_seconds=timeout_seconds,
        read_timeout_seconds=timeout_seconds,
        max_consecutive_failures=1,
    )


def probe_camera(
    uri: object,
    *,
    timeout_seconds: float = 5.0,
    allow_live: bool = False,
) -> dict[str, Any]:
    """Probe a camera source only when explicitly permitted.

    Never log or return credentials embedded in the URI.
    """
    text = str(uri or "").strip()
    redacted = redact_uri(text)
    valid, reason = validate_camera_uri(text)
    if not text:
        return {"status": STATUS_NOT_CONFIGURED, "uri": "", "detail": "camera source_uri is not configured"}
    if not valid:
        return {"status": STATUS_ERROR, "uri": redacted, "detail": sanitize_text(reason)}
    if allow_live is not True:
        return {
            "status": STATUS_NOT_VERIFIABLE,
            "uri": redacted,
            "detail": "live connection not attempted (probe permission not granted; set allow_live=true)",
        }
    source = None
    started = time.perf_counter()
    try:
        source = _open_source(text, float(timeout_seconds))
        source.open()
        packet = source.read()
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if packet is None:
            return {
                "status": STATUS_ERROR,
                "uri": redacted,
                "detail": "camera opened but no frame could be decoded",
                "latency_ms": latency_ms,
            }
        height, width = packet.frame.shape[:2]
        return {
            "status": STATUS_LIVE,
            "uri": redacted,
            "detail": "camera opened and one frame was decoded",
            "fps": float(packet.fps),
            "width": int(width),
            "height": int(height),
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        detail = sanitize_text(f"{type(exc).__name__}: {exc}")
        # Defensive: never echo the raw URI with credentials.
        if text and text != redacted:
            detail = detail.replace(text, redacted)
        return {
            "status": STATUS_ERROR,
            "uri": redacted,
            "detail": detail,
            "latency_ms": round((time.perf_counter() - started) * 1000.0, 2),
        }
    finally:
        if source is not None:
            try:
                source.close()
            except Exception:
                pass


def camera_items(
    db: Any,
    settings: Settings,
    *,
    probe: bool = False,
    allow_live: bool = False,
) -> list[dict[str, Any]]:
    cameras = db.list_cameras() if db is not None else []
    items: list[dict[str, Any]] = []
    for camera in cameras:
        uri = camera.get("source_uri") or ""
        redacted = redact_uri(uri)
        valid, reason = validate_camera_uri(uri)
        item: dict[str, Any] = {
            "camera_id": camera.get("camera_id"),
            "store_id": camera.get("store_id"),
            "name": camera.get("name"),
            "uri": redacted,
            "configured": bool(str(uri).strip()),
            "connectable": False,
        }
        if not str(uri).strip():
            item["status"] = STATUS_NOT_CONFIGURED
            item["detail"] = "camera has no source_uri configured"
        elif not valid:
            item["status"] = STATUS_ERROR
            item["detail"] = reason
        elif probe is not True or allow_live is not True:
            item["status"] = STATUS_NOT_VERIFIABLE
            item["detail"] = (
                "source_uri is valid; live connection was not attempted "
                "(no explicit probe permission)"
            )
        else:
            result = probe_camera(
                uri,
                timeout_seconds=settings.camera_open_timeout_seconds,
                allow_live=True,
            )
            item.update({k: v for k, v in result.items() if k != "uri"})
            item["connectable"] = result.get("status") == STATUS_LIVE
        items.append(item)
    return items


def summarize_camera_status(items: list[dict[str, Any]]) -> str:
    if not items:
        return STATUS_NOT_CONFIGURED
    statuses = [item.get("status") for item in items]
    if any(status == STATUS_ERROR for status in statuses):
        return STATUS_ERROR
    if statuses and all(status == STATUS_LIVE for status in statuses):
        return STATUS_LIVE
    if any(status == STATUS_LIVE for status in statuses):
        return STATUS_NOT_VERIFIABLE
    if any(status == STATUS_NOT_VERIFIABLE for status in statuses):
        return STATUS_NOT_VERIFIABLE
    return STATUS_NOT_CONFIGURED
