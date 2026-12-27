"""CP08 privacy contracts. All inputs are local fixtures, with no external delivery."""

from __future__ import annotations

import logging
import secrets

from fastapi.testclient import TestClient

from store_assistant.api.app import create_app
from store_assistant.demo import DemoPersonDetector
from store_assistant.ingestion import SyntheticFrameSource
from store_assistant.logging_setup import configure_logging
from store_assistant.pipeline import SharedPipeline


def test_health_limits_public_details_and_keeps_authenticated_counts(settings, db):
    settings.api_key = secrets.token_hex(16)
    db.upsert_store("sample-store")
    with TestClient(create_app(settings, db)) as client:
        public = client.get("/health")
        assert public.status_code == 200 and public.json()["db"] is True
        assert public.json()["stats"] == {}
        assert "weights_path" not in public.json()["yolo"]
        assert set(public.json()["settings"]) == {"environment", "demo_allowed"}
        headers = {"X-API-Key": settings.api_key}
        private = client.get("/health", headers=headers)
        assert private.json()["stats"]["stores"] == 1
        readiness = client.get("/api/readiness", headers=headers)
        assert readiness.status_code == 200
        for response in (public, private, readiness):
            assert response.headers["cache-control"] == "private, no-store"
            assert settings.api_key not in response.text


def test_telegram_commands_require_configured_webhook_and_match_selected_chat(settings, db):
    route = "/webhooks/telegram"
    update = {"message": {"text": "/status", "chat": {"id": 42}}}
    with TestClient(create_app(settings, db)) as client:
        disabled = client.post(route, json=update)
        assert disabled.status_code == 503 and "reply" not in disabled.json()
        assert disabled.headers["cache-control"] == "private, no-store"

    settings.telegram_webhook_secret = secrets.token_hex(16)
    settings.telegram_chat_id = "42"
    headers = {"X-Telegram-Bot-Api-Secret-Token": settings.telegram_webhook_secret}
    with TestClient(create_app(settings, db)) as client:
        other = {"message": {"text": "/status", "chat": {"id": 99}}}
        refused = client.post(route, json=other, headers=headers)
        assert refused.status_code == 403 and "reply" not in refused.json()
        allowed = client.post(route, json=update, headers=headers)
        assert allowed.status_code == 200 and allowed.json()["delivery"] is None


def test_camera_permission_is_boolean_and_public_uris_omit_query_and_fragment(settings, db, monkeypatch):
    opened = []
    monkeypatch.setattr("store_assistant.cameras._open_source", lambda *args: opened.append(True))
    uri = "rtsp://camera.invalid/channel?vendor=demo-value#private-fragment"
    db.upsert_camera("cam-test", "sample-store", source_uri=uri)
    with TestClient(create_app(settings, db)) as client:
        route = "/api/cameras/cam-test/probe"
        for value in ("false", "true", 1, None):
            assert client.post(route, json={"allow_live": value}).status_code == 422
        check = client.post(route, json={"allow_live": False})
        assert check.json()["status"] == "NOT_VERIFIABLE" and not opened
        for response in (check, client.get("/api/cameras"), client.get("/api/readiness")):
            assert "rtsp://camera.invalid/channel" in response.text
            assert "demo-value" not in response.text and "private-fragment" not in response.text
    assert db.get_camera("cam-test")["source_uri"] == uri


def test_run_labels_and_errors_are_redacted_before_persistence(settings, db, monkeypatch):
    uri = "rtsp://operator@camera.invalid/live?ticket=sample-ticket"
    source = SyntheticFrameSource(frame_count=1, source_name=uri)

    def fail_read():
        raise RuntimeError(f"fixture {uri} password=sample-password")

    monkeypatch.setattr(source, "read", fail_read)
    detector = DemoPersonDetector(frames=40, width=640, height=360)
    result = SharedPipeline(settings, db, detector).run_source(source, "sample-store", "cam-test")
    assert result.status == "failed" and "RuntimeError" in result.errors[0]
    for record in (result.to_dict(), db.get_run(result.run_id)):
        assert record["source"] == "rtsp://<REDACTED>@camera.invalid/live"
        for marker in ("operator@", "sample-ticket", "sample-password"):
            assert marker not in str(record)


def test_application_log_redacts_exception_tracebacks(settings):
    path = configure_logging(settings)
    logger = logging.getLogger("store_assistant")
    marker = secrets.token_hex(16)
    try:
        try:
            raise RuntimeError(f"token={marker}")
        except RuntimeError:
            logger.exception("Sample source stopped")
    finally:
        for handler in list(logger.handlers):
            if getattr(handler, "_store_assistant_handler", False):
                logger.removeHandler(handler)
                handler.close()
    text = path.read_text(encoding="utf-8")
    assert "RuntimeError" in text and "<REDACTED>" in text
    assert marker not in text
