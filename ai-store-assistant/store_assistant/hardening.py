"""Windows deployment verification helpers (workspace, pins, model hash, DB, disk)."""

from __future__ import annotations

import hashlib
import importlib.metadata as metadata
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from store_assistant.config import PROJECT_ROOT, WORKSPACE_ROOT, Settings, is_within_workspace
from store_assistant.domain import iso, utcnow
from store_assistant.logging_setup import sanitize_text
from store_assistant.readiness import validate_configuration
from store_assistant.storage.database import Database

PRODUCTION_BASELINE_SHA256 = (
    "f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36"
)
DEFAULT_LOCK_FILE = PROJECT_ROOT / "requirements.lock.txt"


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_lock_file(path: str | Path | None = None) -> list[tuple[str, str]]:
    lock_path = Path(path or DEFAULT_LOCK_FILE)
    requirements: list[tuple[str, str]] = []
    if not lock_path.is_file():
        raise FileNotFoundError(f"Dependency lock file not found: {lock_path}")
    for raw in lock_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)==([^\s;#]+)", line)
        if match:
            requirements.append((match.group(1), match.group(2)))
    return requirements


def check_dependency_pins(lock_path: str | Path | None = None) -> dict[str, Any]:
    requirements = parse_lock_file(lock_path)
    missing: list[str] = []
    mismatched: list[dict[str, str]] = []
    for name, expected in requirements:
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            missing.append(name)
            continue
        if installed != expected:
            mismatched.append({"package": name, "expected": expected, "installed": installed})
    ok = not missing and not mismatched
    return {
        "status": "PASS" if ok else "FAIL",
        "detail": (
            f"{len(requirements)} pinned packages match installed versions"
            if ok
            else f"{len(missing)} missing, {len(mismatched)} mismatched pinned packages"
        ),
        "checked": len(requirements),
        "missing": missing,
        "mismatched": mismatched,
    }


def _disk_check(settings: Settings) -> dict[str, Any]:
    try:
        import psutil

        usage = psutil.disk_usage(str(WORKSPACE_ROOT))
        total, free = int(usage.total), int(usage.free)
    except Exception:
        try:
            usage = shutil.disk_usage(str(WORKSPACE_ROOT))
            total, free = int(usage.total), int(usage.free)
        except Exception as exc:
            return {"status": "NOT_VERIFIABLE", "detail": f"disk usage unavailable: {type(exc).__name__}"}
    free_percent = round((free / total) * 100.0, 2) if total > 0 else 0.0
    low = (
        free < int(settings.disk_min_free_mb) * 1024 * 1024
        or free_percent < float(settings.disk_min_free_percent)
    )
    return {
        "status": "FAIL" if low else "PASS",
        "detail": f"{free_percent}% free ({free // (1024 * 1024)} MiB free)",
        "free_bytes": free,
        "total_bytes": total,
        "free_percent": free_percent,
    }


def verify_deployment(
    settings: Settings,
    *,
    lock_path: str | Path | None = None,
    require_weights: bool = True,
    check_config: bool = True,
) -> dict[str, Any]:
    """Run read-only deployment checks and return a JSON-serializable report."""
    checks: dict[str, dict[str, Any]] = {}

    paths = {
        "project_root": settings.project_root,
        "data_dir": settings.data_dir,
        "config_dir": settings.config_dir,
        "log_dir": settings.log_dir,
        "models_dir": settings.models_dir,
        "evidence_dir": settings.evidence_dir,
        "db_path": settings.db_path,
        "yolo_model_path": settings.yolo_model_path,
    }
    outside = [name for name, path in paths.items() if not is_within_workspace(path)]
    checks["workspace_paths"] = {
        "status": "PASS" if not outside else "FAIL",
        "detail": (
            f"all {len(paths)} paths stay inside {WORKSPACE_ROOT}"
            if not outside
            else f"paths outside workspace: {', '.join(outside)}"
        ),
    }

    executable = Path(sys.executable)
    prefix = Path(sys.prefix)
    python_ok = is_within_workspace(executable) and is_within_workspace(prefix)
    checks["python_environment"] = {
        "status": "PASS" if python_ok else "FAIL",
        "detail": (
            f"Python {sys.version.split()[0]} venv at {prefix}"
            if python_ok
            else f"interpreter/venv must stay inside {WORKSPACE_ROOT}"
        ),
        "executable": str(executable),
        "prefix": str(prefix),
        "version": sys.version.split()[0],
    }

    try:
        checks["dependency_pins"] = check_dependency_pins(lock_path)
    except FileNotFoundError as exc:
        checks["dependency_pins"] = {"status": "FAIL", "detail": str(exc)}
    except Exception as exc:
        checks["dependency_pins"] = {
            "status": "NOT_VERIFIABLE",
            "detail": f"dependency check failed: {type(exc).__name__}",
        }

    weights_path = Path(settings.yolo_model_path)
    expected_sha = settings.expected_model_sha256
    if expected_sha is None and weights_path.name.lower() == "yolov8n.pt":
        expected_sha = PRODUCTION_BASELINE_SHA256
    model_check: dict[str, Any]
    if not weights_path.is_file():
        model_check = {
            "status": "FAIL" if require_weights else "NOT_VERIFIABLE",
            "detail": f"YOLO weights not found at {weights_path}",
            "path": str(weights_path),
        }
    else:
        try:
            actual_sha = sha256_file(weights_path)
        except OSError as exc:
            model_check = {
                "status": "FAIL",
                "detail": f"cannot read YOLO weights: {type(exc).__name__}",
                "path": str(weights_path),
            }
        else:
            model_check = {
                "status": "NOT_VERIFIABLE" if expected_sha is None else (
                    "PASS" if actual_sha == expected_sha else "FAIL"
                ),
                "detail": (
                    "no expected SHA-256 configured for custom model path"
                    if expected_sha is None
                    else (
                        "weights SHA-256 matches expected hash"
                        if actual_sha == expected_sha
                        else "weights SHA-256 does not match expected hash"
                    )
                ),
                "path": str(weights_path),
                "bytes": weights_path.stat().st_size,
                "sha256": actual_sha,
                "expected_sha256": expected_sha,
            }
    checks["model_weights"] = model_check

    if settings.db_path.is_file():
        try:
            db = Database(settings.db_path)
            integrity = db.integrity_check()
            info = Database.inspect_sqlite_file(settings.db_path)
            db_ok = bool(integrity and info.get("ok"))
            checks["database_integrity"] = {
                "status": "PASS" if db_ok else "FAIL",
                "detail": (
                    "SQLite integrity_check ok with required tables"
                    if db_ok
                    else f"SQLite check failed: integrity={info.get('integrity')}, missing={info.get('missing_tables')}"
                ),
                "path": str(settings.db_path),
                "missing_tables": info.get("missing_tables", []),
            }
        except Exception as exc:
            checks["database_integrity"] = {
                "status": "FAIL",
                "detail": f"database verification failed: {type(exc).__name__}: {sanitize_text(exc)}",
                "path": str(settings.db_path),
            }
        db_for_config: Database | None = Database(settings.db_path)
    else:
        checks["database_integrity"] = {
            "status": "NOT_VERIFIABLE",
            "detail": "database not initialized yet",
            "path": str(settings.db_path),
        }
        db_for_config = None

    checks["disk_space"] = _disk_check(settings)

    sample = (
        "rtsp://user:SuperSecretPass@10.0.0.5/live?token=abc123 "
        "bot123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef api_key=supersecret"
    )
    cleaned = sanitize_text(sample)
    leaked = any(marker in cleaned for marker in ("SuperSecretPass", "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef", "supersecret", "abc123"))
    checks["log_sanitization"] = {
        "status": "FAIL" if leaked else "PASS",
        "detail": "credential patterns redacted" if not leaked else "credential pattern was not redacted",
    }

    if check_config:
        report = validate_configuration(settings, db=db_for_config, host="127.0.0.1", port=8000)
        checks["config_validation"] = {
            "status": "PASS" if report.get("valid") else "FAIL",
            "detail": (
                "configuration valid for current environment"
                if report.get("valid")
                else "configuration invalid: "
                + ", ".join(f"{e.get('component')}.{e.get('code')}" for e in report.get("errors", []))
            ),
            "errors": [f"{e.get('component')}.{e.get('code')}" for e in report.get("errors", [])],
            "warnings": [f"{w.get('component')}.{w.get('code')}" for w in report.get("warnings", [])],
        }

    failed = sorted(name for name, item in checks.items() if item.get("status") == "FAIL")
    unverified = sorted(name for name, item in checks.items() if item.get("status") == "NOT_VERIFIABLE")
    return {
        "ok": not failed,
        "environment": settings.environment,
        "checks": checks,
        "failed": failed,
        "not_verifiable": unverified,
        "checked_at": iso(utcnow()),
    }
