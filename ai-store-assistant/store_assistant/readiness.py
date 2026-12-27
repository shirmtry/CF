"""Environment-specific configuration validation and component readiness checks."""

from __future__ import annotations

import importlib.util
import os
import re
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from store_assistant.cameras import camera_items, summarize_camera_status, validate_camera_uri
from store_assistant.config import WORKSPACE_ROOT, Settings, is_within_workspace
from store_assistant.domain import iso, utcnow
from store_assistant.logging_setup import sanitize_text
from store_assistant.statuses import (
    STATUS_DEMO,
    STATUS_ERROR,
    STATUS_LIVE,
    STATUS_NOT_CONFIGURED,
    STATUS_NOT_VERIFIABLE,
)

TELEGRAM_TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{20,}$")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "testserver"})
MIN_API_KEY_LENGTH = 16
MIN_WEBHOOK_SECRET_LENGTH = 16


def _issue(component: str, code: str, message: str) -> dict[str, str]:
    return {"component": component, "code": code, "message": sanitize_text(message)}


def _component(status: str, kind: str, detail: str, **extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"status": status, "kind": kind, "detail": sanitize_text(detail)}
    data.update(extra)
    return data


def _writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".asa_write_", delete=True):
            pass
        return True
    except OSError:
        return False


def _storage_check(settings: Settings) -> tuple[dict[str, Any], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    directories = {
        "data_dir": settings.data_dir,
        "config_dir": settings.config_dir,
        "log_dir": settings.log_dir,
        "models_dir": settings.models_dir,
        "evidence_dir": settings.evidence_dir,
        "videos_dir": settings.videos_dir,
        "backups_dir": settings.backups_dir,
        "yolo_model_path": settings.yolo_model_path,
    }
    checked: dict[str, Any] = {}
    for name, path in directories.items():
        inside = is_within_workspace(path)
        exists = path.exists() if inside else False
        checked[name] = {"path": str(path), "inside_workspace": inside, "exists": exists}
        if not inside:
            errors.append(
                _issue(
                    "storage",
                    "path_outside_workspace",
                    f"{name} must stay inside {WORKSPACE_ROOT}; got {path}",
                )
            )
    for name in ("data_dir", "config_dir", "log_dir", "models_dir", "evidence_dir", "videos_dir", "backups_dir"):
        path = directories[name]
        if not is_within_workspace(path):
            continue
        if not _writable(path):
            errors.append(_issue("storage", "path_not_writable", f"{name} is not writable: {path}"))
    if errors:
        status = STATUS_ERROR
        detail = f"{len(errors)} storage path problem(s)"
    else:
        status = STATUS_LIVE
        detail = f"all writable paths stay inside workspace {WORKSPACE_ROOT}"
    return _component(status, "storage", detail, paths=checked), errors


def _database_check(db: Any) -> tuple[dict[str, Any], list[dict[str, str]]]:
    if db is None:
        return (
            _component(STATUS_NOT_VERIFIABLE, "database", "database was not opened for the readiness check"),
            [],
        )
    try:
        ok = bool(db.ping())
    except Exception as exc:
        ok = False
        message = f"database ping failed: {type(exc).__name__}: {exc}"
        return (
            _component(STATUS_ERROR, "database", message),
            [_issue("database", "ping_failed", message)],
        )
    if not ok:
        return (
            _component(STATUS_ERROR, "database", "SQLite ping failed"),
            [_issue("database", "ping_failed", "SQLite ping failed")],
        )
    return _component(STATUS_LIVE, "database", f"SQLite reachable at {getattr(db, 'path', 'unknown')}"), []


def _api_security_check(
    settings: Settings, host: str, port: int | None
) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    production = settings.is_production
    loopback = str(host or "").strip().lower() in LOOPBACK_HOSTS
    api_key = settings.api_key or ""
    status = STATUS_LIVE
    detail = f"API key protection enabled; bind host {host}" + (f":{port}" if port else "")

    if not api_key:
        if production:
            errors.append(
                _issue("api_security", "api_key_missing", "STORE_ASSISTANT_API_KEY is required in production")
            )
            status = STATUS_ERROR
            detail = "API key missing in production"
        elif not loopback:
            errors.append(
                _issue(
                    "api_security",
                    "exposure_without_api_key",
                    f"refusing non-loopback host {host} without STORE_ASSISTANT_API_KEY",
                )
            )
            status = STATUS_ERROR
            detail = "non-loopback bind without API key"
        else:
            status = STATUS_NOT_CONFIGURED
            detail = "API key not configured (loopback-only development access)"
            if not production:
                warnings.append(
                    _issue(
                        "api_security",
                        "api_key_not_configured",
                        "STORE_ASSISTANT_API_KEY is not set; /api/* is unauthenticated on loopback",
                    )
                )
    elif production and len(api_key) < MIN_API_KEY_LENGTH:
        errors.append(
            _issue(
                "api_security",
                "api_key_weak",
                f"STORE_ASSISTANT_API_KEY must be at least {MIN_API_KEY_LENGTH} characters in production",
            )
        )
        status = STATUS_ERROR
        detail = "API key too short for production"
    elif len(api_key) < MIN_API_KEY_LENGTH:
        warnings.append(
            _issue(
                "api_security",
                "api_key_short",
                f"STORE_ASSISTANT_API_KEY is shorter than {MIN_API_KEY_LENGTH} characters",
            )
        )
    return (
        _component(
            status,
            "api_security",
            detail,
            bind_host=host,
            bind_port=port,
            loopback_only=loopback,
            api_key_configured=bool(api_key),
        ),
        errors,
        warnings,
    )


def _yolo_check(settings: Settings) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    installed = importlib.util.find_spec("ultralytics") is not None
    weights_ok = False
    weights_detail = ""
    if is_within_workspace(settings.yolo_model_path):
        try:
            weights_ok = settings.yolo_model_path.is_file()
        except OSError:
            weights_ok = False
        weights_detail = str(settings.yolo_model_path)
    else:
        errors.append(
            _issue(
                "yolo",
                "weights_outside_workspace",
                f"YOLO weights path must stay inside {WORKSPACE_ROOT}",
            )
        )
    device = str(settings.yolo_device or "cpu").strip().lower()
    cuda_available: bool | None = None
    if device.startswith("cuda"):
        try:
            import torch

            cuda_available = bool(torch.cuda.is_available())
        except Exception:
            cuda_available = False
        if not cuda_available:
            errors.append(
                _issue(
                    "yolo",
                    "cuda_unavailable",
                    f"STORE_ASSISTANT_YOLO_DEVICE={settings.yolo_device} but torch.cuda.is_available() is false",
                )
            )
    elif device != "cpu":
        warnings.append(
            _issue("yolo", "unusual_device", f"unrecognized YOLO device {settings.yolo_device!r}; expected cpu/cuda")
        )

    if not installed:
        errors.append(_issue("yolo", "ultralytics_missing", "ultralytics package is not installed"))
        return (
            _component(STATUS_ERROR, "yolo", "ultralytics is not installed", weights_present=weights_ok, device=device),
            errors,
            warnings,
        )
    if not weights_ok:
        message = f"YOLO weights not found at {settings.yolo_model_path}"
        if settings.is_production:
            errors.append(_issue("yolo", "weights_missing", message))
        else:
            warnings.append(_issue("yolo", "weights_missing", message))
        status = STATUS_NOT_CONFIGURED
        detail = message
    elif any(e["component"] == "yolo" and e["code"] == "cuda_unavailable" for e in errors):
        status = STATUS_ERROR
        detail = f"device {settings.yolo_device} requested but CUDA is unavailable"
    else:
        status = STATUS_LIVE
        detail = f"ultralytics installed; weights present; device={device}"
    return (
        _component(
            status,
            "yolo",
            detail,
            installed=installed,
            weights_present=weights_ok,
            weights_path=weights_detail,
            device=device,
            cuda_available=cuda_available,
            cuda_claimed=False if device == "cpu" else cuda_available,
        ),
        errors,
        warnings,
    )


def _cameras_check(
    settings: Settings,
    db: Any,
    *,
    probe: bool,
    allow_live: bool,
) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    if db is None:
        return (
            _component(STATUS_NOT_VERIFIABLE, "camera", "database not available; camera config cannot be inspected", items=[]),
            errors,
            warnings,
        )
    try:
        items = camera_items(db, settings, probe=probe, allow_live=allow_live)
    except Exception as exc:
        message = f"camera inspection failed: {type(exc).__name__}: {exc}"
        return (
            _component(STATUS_ERROR, "camera", message, items=[]),
            [_issue("camera", "inspection_failed", message)],
            warnings,
        )
    status = summarize_camera_status(items)
    configured = sum(1 for item in items if item.get("configured"))
    for item in items:
        if item.get("status") == STATUS_ERROR:
            errors.append(
                _issue(
                    "camera",
                    "invalid_camera_source",
                    f"camera {item.get('camera_id')}: {item.get('detail')}",
                )
            )
    if not items:
        detail = "no cameras configured"
        if settings.is_production:
            warnings.append(_issue("camera", "no_cameras_configured", "no cameras configured for production"))
    elif status == STATUS_LIVE:
        detail = f"{configured} camera(s) configured and verified live"
    elif status == STATUS_NOT_VERIFIABLE:
        detail = f"{configured} camera(s) configured; live connection not verified (no probe permission)"
    elif status == STATUS_ERROR:
        detail = "one or more camera sources are invalid"
    else:
        detail = "cameras exist but none has a source_uri configured"
    return (
        _component(
            status,
            "camera",
            detail,
            items=items,
            cameras_total=len(items),
            cameras_configured=configured,
            probe_requested=bool(probe and allow_live),
        ),
        errors,
        warnings,
    )


def _telegram_check(settings: Settings) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    token = (settings.telegram_bot_token or "").strip()
    chat_id = (settings.telegram_chat_id or "").strip()
    if not token and not chat_id:
        return _component(STATUS_NOT_CONFIGURED, "telegram", "Telegram alerts are not configured"), errors, warnings
    if not token or not chat_id:
        missing = "bot token" if not token else "chat id"
        message = f"Telegram configuration is incomplete: missing {missing}"
        errors.append(_issue("telegram", "incomplete_configuration", message))
        return _component(STATUS_ERROR, "telegram", message), errors, warnings
    if not TELEGRAM_TOKEN_RE.match(token):
        message = "Telegram bot token format is invalid (expected <bot_id>:<token>)"
        errors.append(_issue("telegram", "invalid_bot_token", message))
        return _component(STATUS_ERROR, "telegram", message), errors, warnings
    detail = "Telegram bot token and chat id configured; format valid, no test message sent"
    return (
        _component(STATUS_NOT_VERIFIABLE, "telegram", detail, chat_id_configured=True),
        errors,
        warnings,
    )


def _telegram_webhook_check(settings: Settings) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    secret = settings.telegram_webhook_secret or ""
    if not secret:
        message = "incoming Telegram webhook disabled until a webhook secret is configured"
        if settings.is_production and settings.telegram_bot_token:
            errors.append(_issue("telegram_webhook", "webhook_secret_missing", message))
            status = STATUS_ERROR
        else:
            warnings.append(_issue("telegram_webhook", "webhook_secret_missing", message))
            status = STATUS_NOT_CONFIGURED
        return _component(status, "telegram_webhook", message), errors, warnings
    if settings.is_production and len(secret) < MIN_WEBHOOK_SECRET_LENGTH:
        message = f"Telegram webhook secret must be at least {MIN_WEBHOOK_SECRET_LENGTH} characters in production"
        errors.append(_issue("telegram_webhook", "webhook_secret_weak", message))
        return _component(STATUS_ERROR, "telegram_webhook", message), errors, warnings
    return (
        _component(
            STATUS_LIVE,
            "telegram_webhook",
            "incoming Telegram webhook requires X-Telegram-Bot-Api-Secret-Token",
            signing_configured=True,
        ),
        errors,
        warnings,
    )


def _alert_webhook_check(settings: Settings) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    url = (settings.webhook_url or "").strip()
    if not url:
        return _component(STATUS_NOT_CONFIGURED, "alert_webhook", "outbound alert webhook is not configured"), errors, warnings
    try:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        valid = scheme in {"http", "https"} and bool(parts.hostname)
    except ValueError:
        valid = False
        scheme = ""
    if not valid:
        message = "STORE_ASSISTANT_WEBHOOK_URL must be a valid http(s) URL"
        errors.append(_issue("alert_webhook", "invalid_url", message))
        return _component(STATUS_ERROR, "alert_webhook", message), errors, warnings
    if settings.is_production and scheme != "https":
        errors.append(
            _issue("alert_webhook", "insecure_url", "outbound alert webhook must use https in production")
        )
    secret = settings.webhook_secret or ""
    if not secret:
        message = "outbound webhook signing credential is not configured"
        if settings.is_production:
            errors.append(_issue("alert_webhook", "signing_missing", message))
        else:
            warnings.append(_issue("alert_webhook", "signing_missing", message))
    elif settings.is_production and len(secret) < MIN_WEBHOOK_SECRET_LENGTH:
        errors.append(
            _issue(
                "alert_webhook",
                "signing_weak",
                f"outbound webhook signing credential must be at least {MIN_WEBHOOK_SECRET_LENGTH} characters in production",
            )
        )
    status = STATUS_ERROR if any(e["component"] == "alert_webhook" for e in errors) else (
        STATUS_LIVE if secret else STATUS_NOT_VERIFIABLE
    )
    detail = (
        f"outbound webhook configured ({scheme}); HMAC-SHA256 signing enabled"
        if secret
        else f"outbound webhook configured ({scheme}); signing credential not configured"
    )
    return (
        _component(
            status,
            "alert_webhook",
            detail,
            url_host=parts.hostname,
            signing_configured=bool(secret),
        ),
        errors,
        warnings,
    )


def _pos_check(settings: Settings) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    secret = settings.pos_webhook_secret or ""
    if not secret:
        warnings.append(
            _issue("pos_webhook", "pos_webhook_not_configured", "POS webhook is disabled; CSV import remains available")
        )
        webhook = _component(
            STATUS_NOT_CONFIGURED,
            "pos_webhook",
            "POS webhook is not configured (set STORE_ASSISTANT_POS_WEBHOOK_SECRET to enable)",
        )
    elif settings.is_production and len(secret) < MIN_WEBHOOK_SECRET_LENGTH:
        message = f"POS webhook signing credential must be at least {MIN_WEBHOOK_SECRET_LENGTH} characters in production"
        errors.append(_issue("pos_webhook", "pos_webhook_secret_weak", message))
        webhook = _component(STATUS_ERROR, "pos_webhook", message)
    else:
        webhook = _component(
            STATUS_LIVE,
            "pos_webhook",
            "POS webhook enabled at /webhooks/pos with HMAC-SHA256 signature validation",
            signing_configured=True,
        )
    csv_import = _component(STATUS_LIVE, "pos_import", "POS CSV import available at /api/pos/import")
    return {"pos_import": csv_import, "pos_webhook": webhook}, errors, warnings


def _jobs_check(db: Any) -> tuple[dict[str, Any], list[dict[str, str]]]:
    if db is None or not hasattr(db, "job_counts"):
        return _component(STATUS_NOT_VERIFIABLE, "jobs", "persistent job store not available"), []
    try:
        counts = db.job_counts()
    except Exception as exc:
        message = f"job store check failed: {type(exc).__name__}: {exc}"
        return _component(STATUS_ERROR, "jobs", message), [_issue("jobs", "job_store_failed", message)]
    return (
        _component(
            STATUS_LIVE,
            "jobs",
            "background jobs persisted in SQLite; interrupted jobs are not re-run automatically",
            counts=counts,
        ),
        [],
    )


def validate_configuration(
    settings: Settings,
    *,
    db: Any = None,
    host: str = "127.0.0.1",
    port: int | None = None,
    probe_cameras: bool = False,
    allow_live: bool = False,
    include_storage: bool = True,
) -> dict[str, Any]:
    """Validate configuration for the selected environment and report every component.

    Returns a JSON-serializable dict with:
      environment, mode, valid, errors[], warnings[], components{name: {status, kind, detail, ...}}
    Component status is one of LIVE / NOT_CONFIGURED / NOT_VERIFIABLE / ERROR.
    Application mode is DEMO in demo environment, LIVE in production, DEVELOPMENT otherwise.
    """
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    components: dict[str, Any] = {}

    if include_storage:
        storage, storage_errors = _storage_check(settings)
        components["storage"] = storage
        errors.extend(storage_errors)

    database, database_errors = _database_check(db)
    components["database"] = database
    errors.extend(database_errors)

    api_security, api_errors, api_warnings = _api_security_check(settings, host, port)
    components["api_security"] = api_security
    errors.extend(api_errors)
    warnings.extend(api_warnings)

    yolo, yolo_errors, yolo_warnings = _yolo_check(settings)
    components["yolo"] = yolo
    errors.extend(yolo_errors)
    warnings.extend(yolo_warnings)

    camera, camera_errors, camera_warnings = _cameras_check(
        settings, db, probe=probe_cameras, allow_live=allow_live
    )
    components["camera"] = camera
    errors.extend(camera_errors)
    warnings.extend(camera_warnings)

    telegram, telegram_errors, telegram_warnings = _telegram_check(settings)
    components["telegram"] = telegram
    errors.extend(telegram_errors)
    warnings.extend(telegram_warnings)

    telegram_webhook, tw_errors, tw_warnings = _telegram_webhook_check(settings)
    components["telegram_webhook"] = telegram_webhook
    errors.extend(tw_errors)
    warnings.extend(tw_warnings)

    alert_webhook, aw_errors, aw_warnings = _alert_webhook_check(settings)
    components["alert_webhook"] = alert_webhook
    errors.extend(aw_errors)
    warnings.extend(aw_warnings)

    pos_components, pos_errors, pos_warnings = _pos_check(settings)
    components.update(pos_components)
    errors.extend(pos_errors)
    warnings.extend(pos_warnings)

    jobs, jobs_errors = _jobs_check(db)
    components["jobs"] = jobs
    errors.extend(jobs_errors)

    logging_component = _component(
        STATUS_LIVE if is_within_workspace(settings.log_dir) and _writable(settings.log_dir) else STATUS_ERROR,
        "logging",
        f"rotating log file directory: {settings.log_dir}",
    )
    components["logging"] = logging_component
    if logging_component["status"] != STATUS_LIVE:
        errors.append(_issue("logging", "log_dir_unwritable", "log directory is not writable"))

    if settings.environment == "demo":
        mode = STATUS_DEMO
    elif settings.is_production:
        mode = STATUS_LIVE
    else:
        mode = "DEVELOPMENT"

    return {
        "environment": settings.environment,
        "mode": mode,
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "components": components,
        "checks": {
            "events": [],
        },
        "workspace_root": str(WORKSPACE_ROOT),
        "checked_at": iso(utcnow()),
    }


def readiness_summary(report: dict[str, Any]) -> dict[str, str]:
    return {name: comp.get("status", STATUS_ERROR) for name, comp in (report.get("components") or {}).items()}


def component_status(report: dict[str, Any], name: str) -> str:
    return str((report.get("components") or {}).get(name, {}).get("status", STATUS_ERROR))
