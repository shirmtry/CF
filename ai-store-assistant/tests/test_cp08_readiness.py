"""CP08 production configuration, readiness, logging and security tests."""

from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from store_assistant.api.app import ConfigurationError, create_app
from store_assistant.cameras import probe_camera, redact_uri, validate_camera_uri
from store_assistant.config import PROJECT_ROOT, Settings, is_within_workspace
from store_assistant.domain import FramePacket, utcnow
from store_assistant.logging_setup import configure_logging, sanitize_text
from store_assistant.readiness import validate_configuration
from store_assistant.statuses import (
    STATUS_ERROR,
    STATUS_LIVE,
    STATUS_NOT_CONFIGURED,
    STATUS_NOT_VERIFIABLE,
)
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
    return settings


def _fake_weights(settings: Settings) -> None:
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    (settings.models_dir / "yolov8n.pt").write_bytes(b"not-a-real-model-but-present")


class _FakeCaptureSource:
    def __init__(self, *, fail: str | None = None):
        self.fail = fail
        self.opened = False
        self.closed = False

    def open(self) -> None:
        self.opened = True
        if self.fail:
            raise RuntimeError(self.fail)

    def read(self):
        frame = np.zeros((48, 64, 3), dtype=np.uint8)
        return FramePacket(frame_index=0, timestamp=utcnow(), frame=frame, fps=25.0)

    def close(self) -> None:
        self.closed = True


def test_environment_validation_and_public_settings(tmp_path):
    with pytest.raises(ValueError):
        Settings(environment="staging")

    dev = _settings(tmp_path)
    assert dev.environment == "development" and dev.demo_allowed is True
    prod = _settings(tmp_path, environment="production")
    assert prod.is_production and prod.demo_allowed is False
    demo = _settings(tmp_path, environment="demo")
    assert demo.environment == "demo" and demo.demo_allowed is True

    s = _settings(
        tmp_path,
        api_key="super-api-key-value-123456",
        telegram_bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef",
        telegram_chat_id="4242",
        telegram_webhook_secret="telegram-hook-value-123456",
        webhook_url="https://example.invalid/hook",
        webhook_secret="generic-hook-value-123456",
        pos_webhook_secret="pos-hook-value-123456",
    )
    public = s.public_dict()
    text = repr(public)
    for key in (
        "super-api-key-value-123456",
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef",
        "telegram-hook-value-123456",
        "generic-hook-value-123456",
        "pos-hook-value-123456",
    ):
        assert key not in text
    assert "secret" not in text.lower()
    assert public["environment"] == "development"
    assert public["api_key_configured"] is True
    assert public["telegram_configured"] is True
    assert public["pos_webhook_configured"] is True


def test_workspace_guard_rejects_paths_outside_workspace(tmp_path):
    assert is_within_workspace(tmp_path) is True
    assert is_within_workspace(Path("Z:/outside-workspace")) is False
    bad = _settings(tmp_path, data_dir=Path("Z:/outside-workspace/data"))
    with pytest.raises(ValueError):
        bad.ensure_dirs()
    report = validate_configuration(bad, db=None, include_storage=True)
    assert report["valid"] is False
    assert any(e["code"] == "path_outside_workspace" for e in report["errors"])
    with pytest.raises(ConfigurationError):
        create_app(bad)


def test_readiness_reports_all_component_states(settings, db):
    report = validate_configuration(settings, db=db, host="127.0.0.1", port=8000)
    assert report["environment"] == "development"
    assert report["mode"] == "DEVELOPMENT"
    comps = report["components"]
    assert comps["database"]["status"] == STATUS_LIVE
    assert comps["storage"]["status"] == STATUS_LIVE
    assert comps["api_security"]["status"] == STATUS_NOT_CONFIGURED
    assert comps["yolo"]["status"] == STATUS_NOT_CONFIGURED  # tmp models dir has no weights
    assert comps["camera"]["status"] == STATUS_NOT_CONFIGURED
    assert comps["telegram"]["status"] == STATUS_NOT_CONFIGURED
    assert comps["telegram_webhook"]["status"] == STATUS_NOT_CONFIGURED
    assert comps["alert_webhook"]["status"] == STATUS_NOT_CONFIGURED
    assert comps["pos_import"]["status"] == STATUS_LIVE
    assert comps["pos_webhook"]["status"] == STATUS_NOT_CONFIGURED
    assert comps["jobs"]["status"] == STATUS_LIVE
    assert comps["logging"]["status"] == STATUS_LIVE
    assert report["valid"] is True
    codes = {w["code"] for w in report["warnings"]}
    assert "weights_missing" in codes and "api_key_not_configured" in codes

    # Readiness endpoint mirrors the report and never leaks credentials.
    settings.api_key = "api-key-value-for-test-1234"
    settings.telegram_bot_token = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef"
    settings.telegram_chat_id = "99"
    app = create_app(settings, db)
    client = TestClient(app)
    resp = client.get("/api/readiness", headers={"X-API-Key": "api-key-value-for-test-1234"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["statuses"]["database"] == STATUS_LIVE
    assert body["statuses"]["telegram"] == STATUS_NOT_VERIFIABLE
    assert body["statuses"]["api_security"] == STATUS_LIVE
    assert "api-key-value-for-test-1234" not in resp.text
    assert "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef" not in resp.text
    assert client.get("/api/readiness").status_code == 401

    health = client.get("/health").json()
    assert health["environment"] == "development"
    assert health["components"]["database"] == STATUS_LIVE
    assert "api-key-value-for-test-1234" not in str(health["components"])


def test_production_validation_requires_api_key_and_weights(tmp_path):
    prod = _settings(tmp_path, environment="production")
    db = Database(prod.db_path)
    db.init_schema()
    report = validate_configuration(prod, db=db, host="127.0.0.1")
    assert report["valid"] is False
    codes = {e["code"] for e in report["errors"]}
    assert "api_key_missing" in codes and "weights_missing" in codes
    assert report["components"]["api_security"]["status"] == STATUS_ERROR
    with pytest.raises(ConfigurationError):
        create_app(prod, db)

    # Weak API key is rejected in production.
    prod.api_key = "short"
    report = validate_configuration(prod, db=db, host="127.0.0.1")
    assert any(e["code"] == "api_key_weak" for e in report["errors"])

    prod.api_key = "production-api-key-1234567890"
    _fake_weights(prod)
    report = validate_configuration(prod, db=db, host="127.0.0.1")
    assert report["valid"] is True, report["errors"]
    assert report["mode"] == STATUS_LIVE

    app = create_app(prod, db)
    client = TestClient(app)
    assert client.get("/health").json()["mode"] == STATUS_LIVE
    assert client.get("/api/readiness", headers={"X-API-Key": prod.api_key}).status_code == 200
    demo = client.post(
        "/api/demo/run",
        json={"frames": 20},
        headers={"X-API-Key": prod.api_key},
    )
    assert demo.status_code == 403
    assert "production" in demo.json()["detail"].lower()
    no_key = client.get("/api/zones")
    assert no_key.status_code == 401


def test_non_loopback_bind_without_api_key_is_rejected(settings, db):
    report = validate_configuration(settings, db=db, host="0.0.0.0", port=8000)
    assert report["valid"] is False
    assert any(e["code"] == "exposure_without_api_key" for e in report["errors"])
    assert report["components"]["api_security"]["status"] == STATUS_ERROR
    with pytest.raises(ConfigurationError):
        create_app(settings, db, bind_host="0.0.0.0", bind_port=8000)


def test_production_security_component_validation(tmp_path, db):
    prod = _settings(
        tmp_path,
        environment="production",
        api_key="production-api-key-1234567890",
        telegram_bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef",
        telegram_chat_id="42",
        webhook_url="http://example.invalid/hook",
        pos_webhook_secret="short",
    )
    _fake_weights(prod)
    db.upsert_camera("cam-bad", "store-1", source_uri="ftp://bad-host/stream")
    db.upsert_camera("cam-ok", "store-1", source_uri="rtsp://user:pass@camera.local:554/stream")
    report = validate_configuration(prod, db=db, host="127.0.0.1")
    codes = {e["component"] + "." + e["code"] for e in report["errors"]}
    assert "telegram_webhook.webhook_secret_missing" in codes
    assert "alert_webhook.insecure_url" in codes
    assert "alert_webhook.signing_missing" in codes
    assert "pos_webhook.pos_webhook_secret_weak" in codes
    assert "camera.invalid_camera_source" in codes

    bad_tg = _settings(tmp_path, environment="production", api_key="production-api-key-1234567890")
    _fake_weights(bad_tg)
    bad_tg.telegram_bot_token = "not-a-token"
    bad_tg.telegram_chat_id = "42"
    rep2 = validate_configuration(bad_tg, db=db, host="127.0.0.1")
    assert any(e["code"] == "invalid_bot_token" for e in rep2["errors"])
    bad_tg.telegram_chat_id = None
    rep3 = validate_configuration(bad_tg, db=db, host="127.0.0.1")
    assert any(e["code"] == "incomplete_configuration" for e in rep3["errors"])


def test_camera_uri_validation_redaction_and_probe_permission(monkeypatch):
    good = [
        "rtsp://camera.local:554/stream",
        "rtsps://user:pass@camera.local/live",
        "rtmp://camera.local/live",
        "http://camera.local/video",
        "0",
        "1",
    ]
    bad = [
        "",
        "ftp://camera.local/stream",
        "rtsp://",
        "rtsp://cam era/stream",
        "rtsp://camera.local:99999/stream",
        "rtsp://camera.local/bad\nnewline",
        "camera-without-scheme",
        "999",
    ]
    for uri in good:
        valid, reason = validate_camera_uri(uri)
        assert valid, (uri, reason)
    for uri in bad:
        valid, _ = validate_camera_uri(uri)
        assert not valid, uri

    redacted = redact_uri("rtsp://admin:SuperSecretPwd@10.0.0.5:554/h264")
    assert "SuperSecretPwd" not in redacted and "admin" not in redacted
    assert redacted.startswith("rtsp://<REDACTED>@10.0.0.5:554/")
    assert redact_uri("rtsp://camera.local/stream") == "rtsp://camera.local/stream"

    called = {"n": 0}

    def fail_open(uri, timeout_seconds):
        called["n"] += 1
        raise AssertionError("live connection must not be attempted")

    monkeypatch.setattr("store_assistant.cameras._open_source", fail_open)
    result = probe_camera("rtsp://user:secret@camera.local/stream", allow_live=False)
    assert result["status"] == STATUS_NOT_VERIFIABLE
    assert called["n"] == 0
    assert "secret" not in str(result)

    created = {}

    def fake_open(uri, timeout_seconds):
        src = _FakeCaptureSource()
        created["src"] = src
        created["uri"] = uri
        return src

    monkeypatch.setattr("store_assistant.cameras._open_source", fake_open)
    live = probe_camera("rtsp://user:secret@camera.local/stream", allow_live=True)
    assert live["status"] == STATUS_LIVE
    assert live["width"] == 64 and live["height"] == 48
    assert created["src"].opened and created["src"].closed
    assert "secret" not in str(live)

    def failing_open(uri, timeout_seconds):
        return _FakeCaptureSource(fail="cannot open rtsp://user:secret@camera.local/stream")

    monkeypatch.setattr("store_assistant.cameras._open_source", failing_open)
    failed = probe_camera("rtsp://user:secret@camera.local/stream", allow_live=True)
    assert failed["status"] == STATUS_ERROR
    assert "secret" not in str(failed)


def test_camera_api_masks_credentials_and_requires_explicit_probe(settings, db, monkeypatch):
    app = create_app(settings, db)
    client = TestClient(app)
    bad = client.post(
        "/api/cameras",
        json={"camera_id": "cam-bad", "store_id": "store-1", "source_uri": "ftp://nope/x"},
    )
    assert bad.status_code == 422
    bad_id = client.post(
        "/api/cameras",
        json={"camera_id": "bad id!", "store_id": "store-1"},
    )
    assert bad_id.status_code == 422

    created = client.post(
        "/api/cameras",
        json={
            "camera_id": "cam-1",
            "store_id": "store-1",
            "name": "Entrance",
            "source_uri": "rtsp://admin:TopSecret99@10.0.0.5:554/stream",
        },
    )
    assert created.status_code == 201, created.text
    assert "TopSecret99" not in created.text
    listed = client.get("/api/cameras?store_id=store-1")
    assert listed.status_code == 200
    assert "TopSecret99" not in listed.text
    assert "<REDACTED>" in listed.json()["cameras"][0]["source_uri"]

    status = client.get("/api/cameras/cam-1/status").json()["camera"]
    assert status["status"] == STATUS_NOT_VERIFIABLE
    assert "TopSecret99" not in str(status)
    assert client.get("/api/cameras/missing/status").status_code == 404

    called = {"n": 0}

    def fail_open(uri, timeout_seconds):
        called["n"] += 1
        raise AssertionError("must not connect without allow_live")

    monkeypatch.setattr("store_assistant.cameras._open_source", fail_open)
    probe = client.post("/api/cameras/cam-1/probe", json={})
    assert probe.status_code == 200
    assert probe.json()["status"] == STATUS_NOT_VERIFIABLE
    assert called["n"] == 0
    assert "TopSecret99" not in probe.text

    def fake_open(uri, timeout_seconds):
        return _FakeCaptureSource()

    monkeypatch.setattr("store_assistant.cameras._open_source", fake_open)
    live = client.post("/api/cameras/cam-1/probe", json={"allow_live": True, "timeout_seconds": 1.0})
    assert live.status_code == 200 and live.json()["status"] == STATUS_LIVE
    assert "TopSecret99" not in live.text
    assert client.post("/api/cameras/cam-1/probe", json={"allow_live": True, "timeout_seconds": 0}).status_code == 422
    assert client.post("/api/cameras/missing/probe", json={}).status_code == 404

    readiness = client.get("/api/readiness").json()
    camera_comp = readiness["components"]["camera"]
    assert camera_comp["status"] == STATUS_NOT_VERIFIABLE
    assert "TopSecret99" not in str(readiness)


def test_security_headers_limits_and_input_validation(tmp_path, db):
    settings = _settings(tmp_path, max_request_bytes=1024)
    app = create_app(settings, db)
    client = TestClient(app)

    root = client.get("/")
    assert root.status_code == 200
    assert root.headers["x-content-type-options"] == "nosniff"
    assert root.headers["x-frame-options"] == "DENY"
    assert root.headers["referrer-policy"] == "no-referrer"

    assert client.post("/api/stores", json={"store_id": "../evil"}).status_code == 422
    assert client.post("/api/stores", json={"store_id": "a" * 100}).status_code == 422
    assert client.post("/api/stores", json={"store_id": "ok-store"}).status_code == 201
    bad_color = client.post(
        "/api/zones",
        json={
            "store_id": "s1",
            "camera_id": "c1",
            "name": "Zone",
            "zone_type": "checkout",
            "polygon": [[0, 0], [1, 0], [1, 1]],
            "color": "red",
        },
    )
    assert bad_color.status_code == 422
    huge = client.post("/api/stores", json={"store_id": "big-store", "address": "x" * 5000})
    assert huge.status_code == 413

    # Evidence image responses are private and not cacheable.
    demo = client.post(
        "/api/demo/run",
        json={"store_id": "ev-store", "camera_id": "ev-cam", "frames": 20, "fps": 10.0},
    )
    assert demo.status_code == 200, demo.text
    evidence = client.get("/api/evidence?store_id=ev-store").json()["evidence"]
    assert evidence
    image = client.get(f"/api/evidence/{evidence[0]['evidence_id']}/image")
    assert image.status_code == 200
    assert image.headers["cache-control"] == "private, no-store"
    assert image.headers["x-content-type-options"] == "nosniff"


def test_log_sanitizer_and_rotation(tmp_path):
    telegram_token = "bot123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef"
    text = (
        f"url https://api.telegram.org/{telegram_token}/sendMessage "
        "rtsp://admin:Passw0rd@10.0.0.9:554/live api_key=supersecret123 "
        "Authorization: Bearer abcdefghijklmnopqrstuvwxyz token=abcdef123456"
    )
    cleaned = sanitize_text(text)
    for leaked in ("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef", "Passw0rd", "supersecret123", "abcdefghijklmnopqrstuvwxyz", "abcdef123456"):
        assert leaked not in cleaned
    assert "bot<REDACTED>" in cleaned
    assert "<REDACTED>" in cleaned

    settings = _settings(tmp_path, log_max_bytes=512, log_backup_count=2, log_level="INFO")
    settings.ensure_dirs()
    log_path = configure_logging(settings)
    logger = logging.getLogger("store_assistant.test")
    for i in range(40):
        logger.info("entry %d token=secret-value-%d %s", i, i, telegram_token)
    for handler in list(logging.getLogger("store_assistant").handlers):
        handler.flush()
        logging.getLogger("store_assistant").removeHandler(handler)
        handler.close()

    assert log_path.is_file()
    rotated = list(log_path.parent.glob("store_assistant.log.*"))
    assert rotated, "rotating handler should have created a backup file"
    for file in [log_path, *rotated]:
        content = file.read_text(encoding="utf-8", errors="replace")
        assert "secret-value-" not in content
        assert "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef" not in content
