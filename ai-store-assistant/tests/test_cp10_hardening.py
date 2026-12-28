"""CP10-C Windows deployment hardening tests (all isolated on D: temp dirs)."""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from store_assistant.cli import main
from store_assistant.config import PROJECT_ROOT, Settings
from store_assistant.hardening import PRODUCTION_BASELINE_SHA256, verify_deployment
from store_assistant.logging_setup import configure_logging
from store_assistant.pos.webhook import PosWebhookService, sign_pos_payload
from store_assistant.readiness import validate_configuration
from store_assistant.storage.database import Database


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        project_root=PROJECT_ROOT,
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        log_dir=tmp_path / "logs",
        models_dir=tmp_path / "models",
        environment="development",
    )
    base.update(overrides)
    settings = Settings(**base)
    settings.ensure_dirs()
    return settings


def test_settings_bounds_disk_and_model_hash_controls(settings, db):
    report = validate_configuration(settings, db=db, host="127.0.0.1", port=8000)
    assert report["valid"] is True, report["errors"]
    assert report["components"]["settings"]["status"] == "LIVE"
    disk = report["components"]["disk"]
    assert disk["status"] == "LIVE" and disk["free_percent"] > 0
    assert report["components"]["yolo"]["weights_sha256_matches"] is None

    settings.camera_queue_size = 0
    bad = validate_configuration(settings, db=db, host="127.0.0.1", port=8000)
    assert bad["valid"] is False
    assert any(e["code"] == "invalid_setting" for e in bad["errors"])
    assert bad["components"]["settings"]["status"] == "ERROR"
    settings.camera_queue_size = 8

    settings.disk_min_free_mb = 10**12
    low = validate_configuration(settings, db=db, host="127.0.0.1", port=8000)
    assert low["valid"] is False
    assert any(e["code"] == "disk_space_low" for e in low["errors"])
    assert low["components"]["disk"]["status"] == "ERROR"
    settings.disk_min_free_mb = 512

    weights = settings.models_dir / "yolov8n.pt"
    weights.write_bytes(b"fixture-weights-for-hash-check")
    digest = hashlib.sha256(weights.read_bytes()).hexdigest()
    settings.expected_model_sha256 = digest
    matched = validate_configuration(settings, db=db, host="127.0.0.1", port=8000)
    yolo = matched["components"]["yolo"]
    assert yolo["status"] == "LIVE"
    assert yolo["weights_sha256"] == digest and yolo["weights_sha256_matches"] is True

    settings.expected_model_sha256 = "0" * 64
    mismatch = validate_configuration(settings, db=db, host="127.0.0.1", port=8000)
    assert mismatch["valid"] is False
    assert any(e["code"] == "weights_hash_mismatch" for e in mismatch["errors"])
    assert mismatch["components"]["yolo"]["status"] == "ERROR"

    settings.expected_model_sha256 = "not-a-sha"
    malformed = validate_configuration(settings, db=db, host="127.0.0.1", port=8000)
    assert any(e["code"] == "weights_hash_setting_invalid" for e in malformed["errors"])
    assert malformed["components"]["yolo"]["status"] == "ERROR"


def test_env_float_rejects_non_finite_values(monkeypatch):
    from store_assistant.config import _env_float

    for bad in ("nan", "inf", "-inf", "not-a-number"):
        monkeypatch.setenv("STORE_ASSISTANT_TEST_FLOAT", bad)
        with pytest.raises(ValueError):
            _env_float("STORE_ASSISTANT_TEST_FLOAT", 1.0)
    monkeypatch.setenv("STORE_ASSISTANT_TEST_FLOAT", "2.5")
    assert _env_float("STORE_ASSISTANT_TEST_FLOAT", 1.0) == 2.5


def test_uvicorn_logs_are_sanitized_rotated_and_not_duplicated(tmp_path):
    settings = _settings(tmp_path, log_max_bytes=512, log_backup_count=2, log_level="INFO")
    log_path = configure_logging(settings, level="INFO")
    loggers = [
        logging.getLogger("store_assistant"),
        logging.getLogger("uvicorn"),
        logging.getLogger("uvicorn.error"),
        logging.getLogger("uvicorn.access"),
    ]
    try:
        for target in loggers:
            tagged = [h for h in target.handlers if getattr(h, "_store_assistant_handler", False)]
            assert len(tagged) == 1, target.name
        access = logging.getLogger("uvicorn.access")
        for i in range(30):
            access.info(
                '%s - "GET /api/demo?token=supersecret%d HTTP/1.1" 200',
                "127.0.0.1:12345",
                i,
            )
        logging.getLogger("store_assistant").info("password=TopSecretValue123")
        for target in loggers:
            for handler in target.handlers:
                if getattr(handler, "_store_assistant_handler", False):
                    handler.flush()

        files = [log_path, *sorted(log_path.parent.glob("store_assistant.log.*"))]
        assert len(files) > 1, "uvicorn log lines should rotate the shared handler"
        for file in files:
            content = file.read_text(encoding="utf-8", errors="replace")
            assert "supersecret" not in content
            assert "TopSecretValue123" not in content

        configure_logging(settings, level="INFO")
        for target in loggers:
            tagged = [h for h in target.handlers if getattr(h, "_store_assistant_handler", False)]
            assert len(tagged) == 1, target.name
    finally:
        seen: set[int] = set()
        for target in loggers:
            for handler in list(target.handlers):
                if getattr(handler, "_store_assistant_handler", False):
                    target.removeHandler(handler)
                    if id(handler) not in seen:
                        seen.add(id(handler))
                        handler.close()


def test_database_migrates_legacy_schema_without_data_loss(tmp_path):
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO schema_meta(key, value) VALUES('schema_version', '2');
        CREATE TABLE pipeline_jobs (
            job_id TEXT PRIMARY KEY,
            store_id TEXT NOT NULL,
            camera_id TEXT NOT NULL,
            video_path TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO pipeline_jobs(job_id, store_id, camera_id, video_path, status, created_at)
        VALUES('job_legacy', 'store-1', 'cam-1', 'old.mp4', 'completed', '2026-01-01T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()

    database = Database(db_path)
    database.init_schema()
    with sqlite3.connect(db_path) as check:
        columns = {row[1] for row in check.execute("PRAGMA table_info(pipeline_jobs)")}
        version = check.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]
    assert {"options_json", "started_at", "finished_at", "run_id", "result_json", "error"} <= columns
    assert version == "4"
    job = database.get_job("job_legacy")
    assert job is not None and job["job_id"] == "job_legacy"
    with sqlite3.connect(db_path) as check:
        finding_columns = {row[1] for row in check.execute("PRAGMA table_info(audit_findings)")}
    assert {"review_status", "reviewed_at", "reviewed_by", "review_note"} <= finding_columns
    # New tables from the current schema are created by the migration too.
    assert database.integrity_check() is True

    newer_path = tmp_path / "newer.db"
    with sqlite3.connect(newer_path) as raw:
        raw.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        raw.execute("INSERT INTO schema_meta(key, value) VALUES('schema_version', '99')")
        raw.commit()
    with pytest.raises(RuntimeError, match="newer than supported"):
        Database(newer_path).init_schema()


def test_pos_webhook_receipt_retention_prunes_old_rows(settings, db):
    secret = "pos-secret-value-1234567890"
    settings.pos_webhook_secret = secret
    settings.pos_webhook_receipt_retention_days = 30
    db.save_pos_webhook_receipt(
        "old-key", "0" * 64, "store-1", {"ok": True, "old": True},
        received_at="2020-01-01T00:00:00+00:00",
    )
    assert db.get_pos_webhook_receipt("old-key") is not None
    body = json.dumps(
        {
            "store_id": "store-1",
            "transactions": [
                {
                    "transaction_id": "T-ret-1",
                    "timestamp": "2026-12-28T00:00:05+00:00",
                    "total": 12.5,
                    "items": [],
                }
            ],
        }
    ).encode("utf-8")
    now = datetime(2026, 12, 28, 0, 20, tzinfo=timezone.utc)
    service = PosWebhookService(db, settings)
    result = service.process(
        body,
        signature=sign_pos_payload(secret, body),
        idempotency_key="new-key",
        now=now,
    )
    assert result["ok"] is True
    assert db.get_pos_webhook_receipt("old-key") is None
    assert db.get_pos_webhook_receipt("new-key") is not None


def test_verify_deployment_checks_paths_pins_model_db_and_config(tmp_path):
    settings = _settings(tmp_path)
    database = Database(settings.db_path)
    database.init_schema()

    missing = verify_deployment(settings, require_weights=False)
    assert missing["ok"] is True, missing
    assert missing["checks"]["workspace_paths"]["status"] == "PASS"
    assert missing["checks"]["python_environment"]["status"] == "PASS"
    assert missing["checks"]["dependency_pins"]["status"] == "PASS"
    assert missing["checks"]["database_integrity"]["status"] == "PASS"
    assert missing["checks"]["disk_space"]["status"] == "PASS"
    assert missing["checks"]["log_sanitization"]["status"] == "PASS"
    assert missing["checks"]["config_validation"]["status"] == "PASS"
    assert missing["checks"]["model_weights"]["status"] == "NOT_VERIFIABLE"

    weights = settings.yolo_model_path
    weights.write_bytes(b"fixture-weights")
    digest = hashlib.sha256(weights.read_bytes()).hexdigest()
    settings.expected_model_sha256 = digest
    matched = verify_deployment(settings, require_weights=True)
    assert matched["ok"] is True, matched
    assert matched["checks"]["model_weights"]["status"] == "PASS"
    assert matched["checks"]["model_weights"]["sha256"] == digest

    settings.expected_model_sha256 = "0" * 64
    mismatch = verify_deployment(settings, require_weights=True)
    assert mismatch["ok"] is False
    assert mismatch["checks"]["model_weights"]["status"] == "FAIL"
    assert "model_weights" in mismatch["failed"]

    assert len(PRODUCTION_BASELINE_SHA256) == 64


def test_cli_verify_deployment_and_invalid_env_reporting(tmp_path, capsys, monkeypatch):
    for name, suffix in (
        ("STORE_ASSISTANT_DATA_DIR", "data"),
        ("STORE_ASSISTANT_CONFIG_DIR", "config"),
        ("STORE_ASSISTANT_LOG_DIR", "logs"),
        ("STORE_ASSISTANT_MODELS_DIR", "models"),
    ):
        monkeypatch.setenv(name, str(tmp_path / suffix))
    monkeypatch.setenv("STORE_ASSISTANT_ENV", "development")
    monkeypatch.setenv("STORE_ASSISTANT_API_KEY", "")
    monkeypatch.setenv("STORE_ASSISTANT_DET_CONF", "0.35")

    code = main(["verify-deployment", "--allow-missing-weights"])
    output = json.loads(capsys.readouterr().out)
    assert code == 0
    assert output["ok"] is True and output["checks"]["dependency_pins"]["status"] == "PASS"

    monkeypatch.setenv("STORE_ASSISTANT_DET_CONF", "nan")
    code = main(["validate-config"])
    bad = json.loads(capsys.readouterr().out)
    assert code == 1
    assert bad["valid"] is False
    assert any(e["code"] == "settings_load_failed" for e in bad["errors"])


def test_cp10_windows_scripts_exist_and_encode_safeguards():
    scripts = PROJECT_ROOT / "scripts"
    expected = {
        "install.ps1": ["requirements.lock.txt", "yolov8n.pt", PRODUCTION_BASELINE_SHA256, "verify-deployment.ps1", "AllowMissingWeights", "Assert-InsideWorkspace"],
        "verify-deployment.ps1": ["verify-deployment", "Get-Acl", "Get-NetTCPConnection", "STORE_ASSISTANT_API_KEY"],
        "harden-permissions.ps1": ["icacls.exe", "/inheritance:r"],
        "rollback.ps1": ["stop.ps1", "yolov8n.pt", PRODUCTION_BASELINE_SHA256, "restore"],
        "start.ps1": ["AllowNetworkExposure", "Rotate-LogFile", "validate-config"],
    }
    for name, needles in expected.items():
        path = scripts / name
        assert path.is_file(), name
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            assert needle in text, (name, needle)
        assert "C:\\" not in text, f"{name} must not reference C:"
