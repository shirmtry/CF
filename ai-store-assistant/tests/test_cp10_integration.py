"""CP10-D camera and POS integration readiness tests (mock/local only)."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
import psutil
from fastapi.testclient import TestClient

from store_assistant.api.app import create_app
from store_assistant.cameras import probe_camera
from store_assistant.detection import BaseDetector
from store_assistant.domain import AuditFinding, BBox, Detection
from store_assistant.ingestion import OpenCVFrameSource, QueuedFrameSource, SyntheticFrameSource
from store_assistant.pipeline import SharedPipeline
from store_assistant.pos.webhook import sign_pos_payload


class _FakeCapture:
    def __init__(self, frames=None, *, opened: bool = True, fps: float = 25.0):
        self.frames = list(frames or [])
        self.opened = opened
        self.released = False
        self.read_calls = 0
        self.fps = fps

    def isOpened(self) -> bool:
        return self.opened and not self.released

    def get(self, prop):
        if prop == cv2.CAP_PROP_FPS:
            return self.fps
        if prop == cv2.CAP_PROP_POS_MSEC:
            return 0.0
        return 0.0

    def read(self):
        self.read_calls += 1
        if self.frames:
            return True, self.frames.pop(0)
        return False, None

    def release(self):
        self.released = True


class _CountingDetector(BaseDetector):
    name = "counting-test"

    def __init__(self, *args, **kwargs):
        self.calls = 0

    def detect(self, frame):
        self.calls += 1
        return [
            Detection(
                bbox=BBox(10, 10, 40, 40),
                confidence=0.9,
                class_id=0,
                label="person",
            )
        ]


def _frame(w: int = 64, h: int = 48, value: int = 20) -> np.ndarray:
    return np.full((h, w, 3), value, dtype=np.uint8)


def test_live_authentication_failure_is_bounded_and_sanitized(monkeypatch):
    attempts = {"n": 0}

    def fake_videocapture(*args, **kwargs):
        attempts["n"] += 1
        return _FakeCapture([], opened=False)

    monkeypatch.setattr(
        "store_assistant.ingestion.frame_source.cv2.VideoCapture", fake_videocapture
    )
    result = probe_camera(
        "rtsp://operator:AuthSecretPw99@camera.local:554/stream",
        allow_live=True,
        timeout_seconds=1.0,
    )
    assert result["status"] == "ERROR"
    assert attempts["n"] == 1
    text = json.dumps(result)
    assert "AuthSecretPw99" not in text and "operator" not in text


def test_live_frame_timestamps_are_monotonic_and_duplicates_counted(monkeypatch):
    same = _frame(value=10)
    different = _frame(value=200)
    capture = _FakeCapture([same, same.copy(), different])
    monkeypatch.setattr(
        "store_assistant.ingestion.frame_source.cv2.VideoCapture",
        lambda *a, **k: capture,
    )
    t0 = datetime(2026, 12, 28, 1, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(seconds=10)
    t_back = t0 + timedelta(seconds=5)
    t2 = t0 + timedelta(seconds=20)
    times = iter([t0, t1, t_back, t2] + [t2 + timedelta(seconds=i) for i in range(1, 10)])
    monkeypatch.setattr(
        "store_assistant.ingestion.frame_source.utcnow", lambda: next(times)
    )
    source = OpenCVFrameSource("rtsp://user:pw@camera.local/live", reconnect_attempts=0)
    source.open()
    packets = [source.read(), source.read(), source.read()]
    source.close()
    assert all(packet is not None for packet in packets)
    timestamps = [packet.timestamp for packet in packets]
    assert timestamps == sorted(timestamps)
    assert timestamps == [t1, t1, t2]
    assert packets[0].timestamp.tzinfo is not None
    assert [p.frame_index for p in packets] == [0, 1, 2]
    stats = source.stats_dict()
    assert stats["duplicate_frames"] == 1
    assert stats["timestamp_regressions"] == 1
    assert stats["frames_read"] == 3
    assert capture.read_calls == 3


def test_one_decode_and_one_inference_per_processed_frame(settings, db, monkeypatch):
    frames = [_frame(value=30 + i) for i in range(5)]
    created = []

    def factory(*args, **kwargs):
        capture = _FakeCapture(frames)
        created.append(capture)
        return capture

    monkeypatch.setattr(
        "store_assistant.ingestion.frame_source.cv2.VideoCapture", factory
    )
    base = datetime(2026, 12, 28, 2, 0, 0, tzinfo=timezone.utc)
    times = iter([base + timedelta(seconds=i) for i in range(20)])
    monkeypatch.setattr(
        "store_assistant.ingestion.frame_source.utcnow", lambda: next(times)
    )
    source = OpenCVFrameSource(
        "rtsp://camera.local/live", reconnect_attempts=0, max_frames=5
    )
    detector = _CountingDetector()
    pipeline = SharedPipeline(settings, db, detector)
    result = pipeline.run_source(
        source, "store-stream", "cam-stream", source_label="rtsp://camera.local/live"
    )
    assert result.status == "completed", result.errors
    assert result.frames_processed == 5
    assert detector.calls == 5
    assert len(created) == 1 and created[0].read_calls == 5
    assert created[0].released is True
    assert result.metrics["data_mode"] == "LIVE"
    ingestion = result.metrics["ingestion"]
    assert ingestion["frames_read"] == 5
    assert ingestion["duplicate_frames"] == 0
    assert ingestion["timestamp_regressions"] == 0


def test_queued_source_exposes_inner_source_stats():
    inner = SyntheticFrameSource(frame_count=3, fps=10.0, width=32, height=24)
    queued = QueuedFrameSource(inner, maxsize=2, read_timeout=2.0)
    queued.open()
    while queued.read() is not None:
        pass
    queued.close()
    stats = queued.stats_dict()
    assert stats["clean_shutdown"] is True
    assert stats["source_stats"]["frames_read"] == 3
    assert stats["source_stats"]["source_type"] == "synthetic"


def test_multiple_stream_isolation_concurrent(settings, db):
    results: dict[tuple[str, str], object] = {}
    failures: list[BaseException] = []

    def worker(store_id: str, camera_id: str, frame_count: int, value: int):
        try:
            pipeline = SharedPipeline(settings, db, _CountingDetector())
            source = SyntheticFrameSource(
                frame_count=frame_count,
                fps=10.0,
                width=64,
                height=48,
                frame_factory=lambda i: _frame(value=value + i),
            )
            results[(store_id, camera_id)] = pipeline.run_source(source, store_id, camera_id)
        except BaseException as exc:  # pragma: no cover - test failure path
            failures.append(exc)

    threads = [
        threading.Thread(target=worker, args=("iso-store-a", "cam-a", 7, 1)),
        threading.Thread(target=worker, args=("iso-store-b", "cam-b", 11, 100)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive()
    assert failures == []
    run_a = results[("iso-store-a", "cam-a")]
    run_b = results[("iso-store-b", "cam-b")]
    assert run_a.status == "completed" and run_a.frames_processed == 7
    assert run_b.status == "completed" and run_b.frames_processed == 11
    runs_a = db.list_runs(store_id="iso-store-a")
    runs_b = db.list_runs(store_id="iso-store-b")
    assert [r["run_id"] for r in runs_a] == [run_a.run_id]
    assert [r["run_id"] for r in runs_b] == [run_b.run_id]
    assert db.list_runs(store_id="iso-store-a")[0]["camera_id"] == "cam-a"
    assert db.list_runs(store_id="iso-store-b")[0]["camera_id"] == "cam-b"
    assert {e["camera_id"] for e in db.list_events(store_id="iso-store-a")} == {"cam-a"}
    assert {e["camera_id"] for e in db.list_events(store_id="iso-store-b")} == {"cam-b"}
    assert {e.evidence_id for e in db.list_evidence(run_id=run_a.run_id)}.isdisjoint(
        {e.evidence_id for e in db.list_evidence(run_id=run_b.run_id)}
    )
    assert len(db.list_evidence(run_id=run_a.run_id)) >= 1
    assert len(db.list_evidence(run_id=run_b.run_id)) >= 1


def test_repeated_video_open_close_releases_file_handles(tmp_path):
    video = tmp_path / "handles.avi"
    writer = cv2.VideoWriter(
        str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (64, 48)
    )
    assert writer.isOpened()
    for i in range(6):
        writer.write(_frame(value=10 + i))
    writer.release()

    def cycle():
        source = OpenCVFrameSource(str(video), reconnect_attempts=0)
        source.open()
        packet = source.read()
        assert packet is not None and packet.frame.shape == (48, 64, 3)
        source.close()
        assert source.stats_dict()["closed"] is True

    cycle()  # warm up OpenCV codecs
    process = psutil.Process()
    before = process.num_handles()
    for _ in range(8):
        cycle()
    after = process.num_handles()
    assert after - before <= 6, f"file handles grew from {before} to {after}"


def test_pos_finding_review_states_and_audit_trail(settings, db):
    app = create_app(settings, db)
    client = TestClient(app)
    finding = AuditFinding(
        store_id="review-store",
        rule="checkout_without_transaction",
        severity="medium",
        message="Observed checkout visit without a matching transaction within the correlation window",
        run_id="run-review",
    )
    db.insert_findings([finding])
    listed = client.get("/api/findings?store_id=review-store").json()["findings"]
    assert len(listed) == 1
    assert listed[0]["review_status"] == "pending_review"
    assert listed[0]["reviewed_at"] is None
    finding_id = listed[0]["finding_id"]

    assert (
        client.post(f"/api/findings/{finding_id}/review", json={"status": "guilty"}).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/findings/{finding_id}/review",
            json={"status": "reviewed", "reviewer": 123},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/findings/missing-finding/review", json={"status": "reviewed"}
        ).status_code
        == 404
    )

    first = client.post(
        f"/api/findings/{finding_id}/review",
        json={
            "status": "reviewed",
            "reviewer": "Shift lead",
            "note": "Checked against POS export; observed interaction only",
        },
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["finding"]["review_status"] == "reviewed"
    assert body["finding"]["reviewed_by"] == "Shift lead"
    assert body["finding"]["reviewed_at"] is not None
    assert "observed interaction only" in body["finding"]["review_note"]
    assert len(body["reviews"]) == 1
    assert body["reviews"][0]["status"] == "reviewed"

    second = client.post(
        f"/api/findings/{finding_id}/review",
        json={
            "status": "escalated",
            "reviewer": "Store manager",
            "note": "Requires human review with transaction receipt",
        },
    )
    assert second.status_code == 200
    detail = client.get(f"/api/findings/{finding_id}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["finding"]["review_status"] == "escalated"
    assert detail_body["finding"]["reviewed_by"] == "Store manager"
    assert len(detail_body["reviews"]) == 2
    assert {r["status"] for r in detail_body["reviews"]} == {"reviewed", "escalated"}
    reviews = client.get(f"/api/findings/{finding_id}/reviews").json()
    assert reviews["count"] == 2
    assert db.get_finding(finding_id)["review_status"] == "escalated"
    assert (
        client.get("/api/findings/missing-finding/reviews").status_code == 404
    )


def test_pos_out_of_order_arrival_and_reconciliation(settings, db):
    secret = "pos-integration-secret-123456"
    settings.pos_webhook_secret = secret
    app = create_app(settings, db)
    client = TestClient(app)
    demo = client.post(
        "/api/demo/run",
        json={
            "store_id": "order-store",
            "camera_id": "order-cam",
            "frames": 40,
            "fps": 10.0,
            "create_pos": False,
        },
    )
    assert demo.status_code == 200, demo.text
    run_id = demo.json()["run"]["run_id"]
    events = client.get(
        f"/api/events?store_id=order-store&run_id={run_id}&event_type=zone_enter&ascending=true"
    ).json()["events"]
    checkout = [
        e for e in events if (e.get("metadata") or {}).get("zone_type") == "checkout"
    ][0]
    checkout_ts = datetime.fromisoformat(checkout["timestamp"])
    late_ts = checkout_ts + timedelta(seconds=5)
    early_ts = checkout_ts

    def transaction(tx_id: str, timestamp: datetime):
        return {
            "transaction_id": tx_id,
            "timestamp": timestamp.isoformat(),
            "subtotal": 25.0,
            "discount": 0.0,
            "tax": 0.0,
            "total": 25.0,
            "items": [],
            "currency": "VND",
            "status": "completed",
        }

    def post(payload):
        body = json.dumps(payload).encode("utf-8")
        return client.post(
            "/webhooks/pos",
            content=body,
            headers={
                "X-POS-Signature": sign_pos_payload(secret, body),
                "Content-Type": "application/json",
            },
        )

    # Newer transaction arrives before the earlier one.
    first = post(
        {
            "store_id": "order-store",
            "transactions": [transaction("T-LATE", late_ts)],
        }
    )
    second = post(
        {
            "store_id": "order-store",
            "transactions": [transaction("T-EARLY", early_ts)],
        }
    )
    assert first.status_code == 200 and first.json()["inserted"] == 1
    assert second.status_code == 200 and second.json()["inserted"] == 1
    stored = db.list_pos_transactions(store_id="order-store")
    assert {t.transaction_id for t in stored} == {"T-LATE", "T-EARLY"}
    assert {t.transaction_id: t.timestamp for t in stored} == {
        "T-LATE": late_ts,
        "T-EARLY": early_ts,
    }
    # Duplicate delivery of the earlier transaction is a no-op.
    replay = post(
        {
            "store_id": "order-store",
            "transactions": [transaction("T-EARLY", early_ts)],
        }
    )
    assert replay.status_code == 200
    assert replay.json()["unchanged"] == 1 and replay.json()["inserted"] == 0
    assert db.count_pos_transactions("order-store") == 2

    audit = client.post(
        "/api/pos/audit",
        json={"store_id": "order-store", "run_id": run_id, "dispatch_alerts": False},
    )
    assert audit.status_code == 200, audit.text
    audit_body = audit.json()
    assert audit_body["verifiability"]["status"] == "VERIFIABLE"
    assert audit_body["verifiability"]["pos_data_available"] is True
    assert audit_body["verifiability"]["matched_transactions"] >= 1
    assert "observational" in audit_body["verifiability"]["note"].lower()
    assert "fraud" in audit_body["verifiability"]["note"].lower()
