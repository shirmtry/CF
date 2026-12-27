from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from store_assistant.api.app import create_app, handle_telegram_text
from store_assistant.config import Settings
from store_assistant.detection import BaseDetector
from store_assistant.domain import BBox, Detection
from store_assistant.ingestion.frame_source import write_video
from store_assistant.pipeline import SharedPipeline
from store_assistant.storage.database import Database


class StaticDetector(BaseDetector):
    name = "static-test"

    def __init__(self, detections):
        self.detections = list(detections)
        self.calls = 0

    def detect(self, frame):
        self.calls += 1
        return list(self.detections)


def _make_video(path: Path, frame_count: int = 3, width: int = 320, height: int = 240) -> Path:
    frames = [np.zeros((height, width, 3), dtype=np.uint8) for _ in range(frame_count)]
    return write_video(path, frames, fps=5.0)


def _pipeline_factory(settings, db, detections):
    def factory():
        detector = StaticDetector(detections)
        return SharedPipeline(settings, db, detector)

    return factory


def _create_checkout_zone(client, store_id="store-1", camera_id="cam-1"):
    resp = client.post(
        "/api/zones",
        json={
            "store_id": store_id,
            "camera_id": camera_id,
            "name": "Checkout",
            "zone_type": "checkout",
            "polygon": [[0.5, 0.5], [1.0, 0.5], [1.0, 1.0], [0.5, 1.0]],
            "color": "#22c55e",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["zone"]


def test_health_dashboard_and_static_assets(settings, db):
    app = create_app(settings, db)
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok" and body["db"] is True
    assert body["yolo"]["installed"] is True
    assert "secret" not in str(body["settings"]).lower()
    assert body["version"] == "0.1.0"

    root = client.get("/")
    assert root.status_code == 200
    assert "AI Store Assistant" in root.text and "zoneCanvas" in root.text
    js = client.get("/assets/app.js")
    assert js.status_code == 200 and "loadZones" in js.text
    css = client.get("/assets/styles.css")
    assert css.status_code == 200 and ".canvas-wrap" in css.text


def test_zones_crud_and_validation(settings, db):
    app = create_app(settings, db)
    client = TestClient(app)
    assert client.get("/api/zones?store_id=s1&camera_id=c1").json()["zones"] == []

    bad = client.post(
        "/api/zones",
        json={"store_id": "s1", "camera_id": "c1", "name": "Bad", "zone_type": "checkout", "polygon": [[0, 0], [1, 1]]},
    )
    assert bad.status_code == 422
    bowtie = client.post(
        "/api/zones",
        json={
            "store_id": "s1", "camera_id": "c1", "name": "Bow", "zone_type": "checkout",
            "polygon": [[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]],
        },
    )
    assert bowtie.status_code == 422
    bad_type = client.post(
        "/api/zones",
        json={"store_id": "s1", "camera_id": "c1", "name": "X", "zone_type": "nope", "polygon": [[0, 0], [1, 0], [1, 1]]},
    )
    assert bad_type.status_code == 422

    zone = _create_checkout_zone(client, "s1", "c1")
    assert zone["zone_id"].startswith("zone_")
    listed = client.get("/api/zones?store_id=s1&camera_id=c1").json()
    assert listed["count"] == 1 and listed["zones"][0]["name"] == "Checkout"
    assert client.get("/api/zones?store_id=other").json()["count"] == 0

    updated = client.put(
        f"/api/zones/{zone['zone_id']}",
        json={"name": "Checkout 2", "color": "#ef4444", "polygon": [[0.4, 0.4], [0.9, 0.4], [0.9, 0.9], [0.4, 0.9]]},
    )
    assert updated.status_code == 200
    assert updated.json()["zone"]["name"] == "Checkout 2"
    assert updated.json()["zone"]["color"] == "#ef4444"
    assert updated.json()["zone"]["polygon"][0] == [0.4, 0.4]
    assert client.put(f"/api/zones/{zone['zone_id']}", json={"polygon": [[0, 0], [1, 1]]}).status_code == 422
    assert client.put("/api/zones/missing", json={"name": "x"}).status_code == 404

    deleted = client.delete(f"/api/zones/{zone['zone_id']}")
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True
    assert client.delete(f"/api/zones/{zone['zone_id']}").status_code == 404
    assert client.get("/api/zones?store_id=s1&camera_id=c1").json()["count"] == 0


def test_pos_import_and_audit_endpoints(settings, db):
    app = create_app(settings, db)
    client = TestClient(app)
    csv_content = (
        "transaction_id,timestamp,sku,item_name,quantity,unit_price,line_total,subtotal,total,payment_method,status\n"
        "T1,2026-12-27 06:00:00,SKU1,Milk,1,100,100,100,100,cash,completed\n"
        "T2,2026-12-27 06:00:05,SKU2,Bread,1,50,50,50,999,cash,completed\n"
        "T2,2026-12-27 06:00:05,SKU2,Bread,1,50,50,50,999,cash,completed\n"
    )
    resp = client.post(
        "/api/pos/import",
        data={"store_id": "store-x"},
        files={"file": ("pos.csv", csv_content.encode("utf-8"), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["transactions_imported"] == 2
    assert body["duplicates"] == ["T2"]
    assert body["findings_created"] >= 2
    assert body["store_id"] == "store-x"

    txs = client.get("/api/pos/transactions?store_id=store-x").json()
    assert txs["count"] == 2
    assert txs["transactions"][0]["transaction_id"] == "T1"

    audit = client.post("/api/pos/audit", json={"store_id": "store-x", "dispatch_alerts": False})
    assert audit.status_code == 200, audit.text
    rules = {f["rule"] for f in audit.json()["findings"]}
    assert "receipt_total_mismatch" in rules
    assert "checkout_without_transaction" not in rules  # no zones configured

    findings = client.get("/api/findings?store_id=store-x").json()
    assert findings["count"] >= 2
    high = client.get("/api/findings?store_id=store-x&min_severity=high").json()
    assert all(f["severity"] in ("high", "critical") for f in high["findings"])
    assert client.post("/api/pos/audit", json={}).status_code == 422
    assert client.post("/api/pos/audit", json={"store_id": "store-x", "window_seconds": -1}).status_code == 422


def test_pipeline_run_api_evidence_findings_alerts(settings, db, tmp_path):
    video = _make_video(settings.videos_dir / "clip.avi", frame_count=3)
    detections = [Detection(BBox(200, 130, 260, 230), 0.92)]
    app = create_app(settings, db, pipeline_factory=_pipeline_factory(settings, db, detections))
    client = TestClient(app)
    _create_checkout_zone(client)

    resp = client.post(
        "/api/pipeline/run",
        json={"video_path": "clip.avi", "store_id": "store-1", "camera_id": "cam-1", "wait": True},
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    assert result["status"] == "completed" and result["frames_processed"] == 3
    assert result["tracks"] == 1
    run_id = result["run_id"]

    run = client.get(f"/api/runs/{run_id}").json()["run"]
    assert run["status"] == "completed"
    assert client.get("/api/runs?store_id=store-1").json()["count"] == 1
    assert client.get("/api/runs/missing").status_code == 404

    summary = client.get("/api/summary?store_id=store-1&run_id=" + run_id).json()
    assert summary["unique_visitors"] == 1
    assert summary["checkout"]["configured"] is True
    assert summary["run"]["run_id"] == run_id
    assert summary["zones"][0]["entries"] == 1

    findings = client.get(f"/api/findings?store_id=store-1&run_id={run_id}").json()
    assert [f["rule"] for f in findings["findings"]] == ["checkout_without_transaction"]

    alerts = client.get("/api/alerts?store_id=store-1&status=open").json()
    assert alerts["count"] == 1
    alert = alerts["alerts"][0]
    assert alert["rule"] == "checkout_without_transaction"
    ack = client.post(f"/api/alerts/{alert['alert_id']}/ack")
    assert ack.status_code == 200 and ack.json()["acknowledged"] is True
    assert ack.json()["status"] == "acknowledged"
    assert client.post(f"/api/alerts/{alert['alert_id']}/ack").json()["acknowledged"] is False
    assert client.post("/api/alerts/missing/ack").status_code == 404
    assert client.get("/api/alerts?store_id=store-1&status=open").json()["count"] == 0

    events = client.get(f"/api/events?store_id=store-1&run_id={run_id}").json()
    assert events["count"] == 4
    assert {e["event_type"] for e in events["events"]} == {"visit_start", "zone_enter", "zone_exit", "visit_end"}
    tracks = client.get(f"/api/tracks?store_id=store-1&run_id={run_id}").json()
    assert tracks["count"] == 1

    evidence = client.get(f"/api/evidence?store_id=store-1&run_id={run_id}").json()
    assert evidence["count"] == 2
    ev_id = evidence["evidence"][0]["evidence_id"]
    meta = client.get(f"/api/evidence/{ev_id}").json()["evidence"]
    assert meta["sha256"] == evidence["evidence"][0]["sha256"]
    image = client.get(f"/api/evidence/{ev_id}/image")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/jpeg"
    assert image.content[:2] == b"\xff\xd8"
    assert client.get("/api/evidence/missing").status_code == 404
    assert client.get("/api/evidence/missing/image").status_code == 404
    cleanup = client.post("/api/evidence/cleanup?retention_days=3650").json()
    assert cleanup["removed"] == 0

    # Background job path
    job_resp = client.post(
        "/api/pipeline/run",
        json={"video_path": "clip.avi", "store_id": "store-1", "camera_id": "cam-1"},
    )
    assert job_resp.status_code == 202, job_resp.text
    job = job_resp.json()["job"]
    assert job["status"] in ("queued", "running", "completed")
    deadline = time.time() + 15
    final_job = job
    while time.time() < deadline:
        final_job = client.get(f"/api/pipeline/jobs/{job['job_id']}").json()["job"]
        if final_job["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)
    assert final_job["status"] == "completed", final_job
    assert final_job["run_id"]
    assert any(j["job_id"] == job["job_id"] for j in client.get("/api/pipeline/jobs").json()["jobs"])
    assert client.get("/api/pipeline/jobs/missing").status_code == 404


def test_pipeline_path_validation(settings, db):
    _make_video(settings.videos_dir / "clip.avi", frame_count=1)
    app = create_app(settings, db, pipeline_factory=_pipeline_factory(settings, db, []))
    client = TestClient(app)
    resp = client.post("/api/pipeline/run", json={"video_path": "Z:/evil.mp4", "wait": True})
    assert resp.status_code == 400
    resp2 = client.post("/api/pipeline/run", json={"video_path": "missing.mp4", "wait": True})
    assert resp2.status_code == 404
    bad_ext = settings.videos_dir / "notes.txt"
    bad_ext.write_text("x", encoding="utf-8")
    resp3 = client.post("/api/pipeline/run", json={"video_path": str(bad_ext), "wait": True})
    assert resp3.status_code == 400
    assert client.post("/api/pipeline/run", json={"video_path": "clip.avi", "max_frames": 0}).status_code == 422


def test_demo_endpoint_simulation(settings, db):
    app = create_app(settings, db)
    client = TestClient(app)
    resp = client.post(
        "/api/demo/run",
        json={"store_id": "demo-store", "camera_id": "cam-d", "frames": 40, "fps": 10.0, "create_pos": True},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["simulation"] is True
    assert body["run"]["status"] == "completed"
    assert body["run"]["frames_processed"] == 40
    assert body["summary"]["unique_visitors"] == 1
    assert body["summary"]["checkout"]["configured"] is True
    assert body["summary"]["checkout"]["matched_transactions"] >= 1
    assert "receipt_total_mismatch" in {f["rule"] for f in body["findings"]}
    assert body["summary"]["zones"][0]["entries"] >= 1
    assert client.get("/api/zones?store_id=demo-store&camera_id=cam-d").json()["count"] == 2

    resp2 = client.post(
        "/api/demo/run",
        json={"store_id": "demo-no-pos", "camera_id": "cam-d", "frames": 30, "create_pos": False, "create_restricted_zone": True},
    )
    assert resp2.status_code == 200, resp2.text
    rules = {f["rule"] for f in resp2.json()["findings"]}
    assert "checkout_without_transaction" in rules
    alerts = client.get("/api/alerts?store_id=demo-no-pos").json()
    assert alerts["count"] >= 2
    alert_rules = {a["rule"] for a in alerts["alerts"]}
    assert "restricted_zone_intrusion" in alert_rules
    assert "checkout_without_transaction" in alert_rules
    assert any(a["rule"] == "restricted_zone_intrusion" for a in resp2.json()["alerts"])
    assert client.post("/api/demo/run", json={"frames": 2}).status_code == 422


def test_api_key_protection(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        log_dir=tmp_path / "logs",
        models_dir=tmp_path / "models",
        api_key="secret-key-123",
    )
    db = Database(settings.db_path)
    db.init_schema()
    app = create_app(settings, db, pipeline_factory=_pipeline_factory(settings, db, []))
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/api/zones").status_code == 401
    assert client.get("/api/zones", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/zones", headers={"X-API-Key": "secret-key-123"}).status_code == 200
    assert "secret-key-123" not in str(client.get("/health").json())


def test_telegram_webhook_commands_and_secret(settings, db):
    settings.telegram_webhook_secret = "hook-secret"
    app = create_app(settings, db)
    client = TestClient(app)
    update = {"message": {"text": "/status", "chat": {"id": 12345}}}
    assert client.post("/webhooks/telegram", json=update).status_code == 401
    assert (
        client.post(
            "/webhooks/telegram",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        ).status_code
        == 401
    )
    headers = {"X-Telegram-Bot-Api-Secret-Token": "hook-secret"}
    resp = client.post("/webhooks/telegram", json=update, headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["chat_id"] == 12345
    assert "Status: OK" in body["reply"]
    assert body["delivery"] is None

    help_resp = client.post("/webhooks/telegram", json={"message": {"text": "/help", "chat": {"id": 1}}}, headers=headers).json()
    assert "/summary" in help_resp["reply"] and "/alerts" in help_resp["reply"]
    unknown = client.post("/webhooks/telegram", json={"message": {"text": "/nope", "chat": {"id": 1}}}, headers=headers).json()
    assert "Unknown command" in unknown["reply"]

    # create data + alert via demo
    demo = client.post(
        "/api/demo/run",
        json={"store_id": "tg-store", "camera_id": "tg-cam", "frames": 30, "create_pos": True},
    )
    assert demo.status_code == 200, demo.text
    alerts = client.get("/api/alerts?store_id=tg-store").json()["alerts"]
    assert alerts
    alert_id = alerts[0]["alert_id"]

    summary_resp = client.post(
        "/webhooks/telegram",
        json={"message": {"text": "/summary tg-store", "chat": {"id": 1}}},
        headers=headers,
    ).json()
    assert "Summary for tg-store" in summary_resp["reply"]
    alerts_resp = client.post(
        "/webhooks/telegram",
        json={"message": {"text": "/alerts 5", "chat": {"id": 1}}},
        headers=headers,
    ).json()
    assert alert_id in alerts_resp["reply"]
    ack_resp = client.post(
        "/webhooks/telegram",
        json={"message": {"text": f"/ack {alert_id}", "chat": {"id": 1}}},
        headers=headers,
    ).json()
    assert "acknowledged" in ack_resp["reply"].lower()
    missing_ack = client.post(
        "/webhooks/telegram",
        json={"message": {"text": "/ack missing-alert", "chat": {"id": 1}}},
        headers=headers,
    ).json()
    assert "not found" in missing_ack["reply"].lower()
    zones_resp = client.post(
        "/webhooks/telegram",
        json={"message": {"text": "/zones tg-store", "chat": {"id": 1}}},
        headers=headers,
    ).json()
    assert "Entrance" in zones_resp["reply"] and "Checkout" in zones_resp["reply"]
    assert client.post("/webhooks/telegram", json=[], headers=headers).status_code == 400
    assert client.post("/webhooks/telegram", content=b"{bad", headers=headers).status_code == 400


def test_handle_telegram_text_direct(db, settings):
    assert "/summary" in handle_telegram_text("/start", db, settings)
    assert "Status: OK" in handle_telegram_text("/status", db, settings)
    assert "No open alerts" in handle_telegram_text("/alerts", db, settings)
    assert "Usage: /ack" in handle_telegram_text("/ack", db, settings)
    assert "No zones configured" in handle_telegram_text("/zones unknown-store", db, settings)
