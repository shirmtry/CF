"""End-to-end integration tests (API flow + optional real YOLO on a sample video)."""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from store_assistant.api.app import create_app
from store_assistant.benchmarks import run_benchmark
from store_assistant.config import PROJECT_ROOT, Settings
from store_assistant.detection import BaseDetector, UltralyticsYoloDetector
from store_assistant.domain import BBox, Detection
from store_assistant.ingestion.frame_source import write_video
from store_assistant.pipeline import SharedPipeline
from store_assistant.storage.database import Database


class MovingDetector(BaseDetector):
    name = "moving-test"

    def __init__(self, frame_count: int):
        self.frame_count = frame_count
        self.calls = 0

    def detect(self, frame):
        index = min(self.calls, self.frame_count - 1)
        self.calls += 1
        x1 = 80 + 20 * index
        y1 = 40 + 20 * index
        return [Detection(bbox=BBox(x1, y1, x1 + 40, y1 + 90), confidence=0.92)]


def test_full_api_flow_video_pos_audit_evidence_and_conversion(db, settings):
    frame_count = 6
    frames = [np.zeros((240, 320, 3), dtype=np.uint8) for _ in range(frame_count)]
    write_video(settings.videos_dir / "walk.avi", frames, fps=10.0)

    def factory():
        return SharedPipeline(settings, db, MovingDetector(frame_count))

    app = create_app(settings, db, pipeline_factory=factory)
    client = TestClient(app)

    # Zones via API: entrance top-left and checkout bottom-right.
    for name, zone_type, polygon in (
        ("Entrance", "entrance", [[0, 0], [0.45, 0], [0.45, 0.45], [0, 0.45]]),
        ("Checkout", "checkout", [[0.5, 0.5], [1, 0.5], [1, 1], [0.5, 1]]),
    ):
        resp = client.post(
            "/api/zones",
            json={
                "store_id": "store-flow",
                "camera_id": "cam-flow",
                "name": name,
                "zone_type": zone_type,
                "polygon": polygon,
            },
        )
        assert resp.status_code == 201, resp.text

    # Run the pipeline with automatic POS audit (no POS yet => unrecorded sale suspect).
    resp = client.post(
        "/api/pipeline/run",
        json={
            "video_path": "walk.avi",
            "store_id": "store-flow",
            "camera_id": "cam-flow",
            "wait": True,
            "auto_pos_audit": True,
        },
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    assert result["status"] == "completed", result["errors"]
    assert result["frames_processed"] == frame_count and result["tracks"] == 1
    run_id = result["run_id"]

    summary = client.get(f"/api/summary?store_id=store-flow&camera_id=cam-flow&run_id={run_id}").json()
    assert summary["unique_visitors"] == 1
    assert summary["zones"] and {z["zone_type"] for z in summary["zones"]} == {"entrance", "checkout"}
    assert summary["checkout"]["configured"] is True
    assert summary["checkout"]["conversion_rate"] == 0.0
    assert summary["audit"]["by_severity"]["high"] == 1

    findings = client.get(f"/api/findings?store_id=store-flow&run_id={run_id}").json()["findings"]
    assert [f["rule"] for f in findings] == ["checkout_without_transaction"]
    evidence_id = findings[0]["evidence_id"]
    assert evidence_id
    assert client.get(f"/api/evidence/{evidence_id}/image").status_code == 200
    assert client.get(f"/api/alerts?store_id=store-flow&status=open").json()["count"] == 1

    # Find the checkout zone_enter timestamp and import a matching POS transaction.
    events = client.get(
        f"/api/events?store_id=store-flow&run_id={run_id}&event_type=zone_enter&ascending=true"
    ).json()["events"]
    checkout_event = [e for e in events if e["zone_id"].endswith("-checkout") or e["metadata"].get("zone_type") == "checkout"][0]
    checkout_ts = checkout_event["timestamp"]
    csv_content = (
        "transaction_id,timestamp,sku,item_name,quantity,unit_price,line_total,subtotal,total,payment_method,status\n"
        f"T-FLOW,{checkout_ts},SKU1,Item,1,100,100,100,100,cash,completed\n"
    )
    imp = client.post(
        "/api/pos/import",
        data={"store_id": "store-flow"},
        files={"file": ("pos.csv", csv_content.encode("utf-8"), "text/csv")},
    )
    assert imp.status_code == 200, imp.text
    assert imp.json()["transactions_imported"] == 1

    # Re-audit the run: the stale unrecorded-sale finding and alert must be cleared.
    audit = client.post(
        "/api/pos/audit",
        json={"store_id": "store-flow", "camera_id": "cam-flow", "run_id": run_id},
    )
    assert audit.status_code == 200, audit.text
    assert audit.json()["findings"] == []
    assert client.get(f"/api/findings?store_id=store-flow&run_id={run_id}").json()["count"] == 0
    assert client.get("/api/alerts?store_id=store-flow&status=open").json()["count"] == 0

    summary2 = client.get(f"/api/summary?store_id=store-flow&camera_id=cam-flow&run_id={run_id}").json()
    assert summary2["checkout"]["matched_transactions"] == 1
    assert summary2["checkout"]["conversion_rate"] == pytest.approx(1.0)
    assert summary2["pos"]["revenue"] == pytest.approx(100.0)
    assert summary2["audit"]["findings"] == 0

    # Evidence gallery endpoint still serves the stored snapshot.
    evidence = client.get(f"/api/evidence?store_id=store-flow&run_id={run_id}").json()
    assert evidence["count"] == 2
    for record in evidence["evidence"]:
        assert client.get(f"/api/evidence/{record['evidence_id']}/image").status_code == 200


def test_real_yolo_pipeline_on_sample_video(tmp_path, settings, db):
    model_path = PROJECT_ROOT / "models" / "yolov8n.pt"
    sample_image = PROJECT_ROOT / ".cache" / "samples" / "bus.jpg"
    if not model_path.exists() or not sample_image.exists():
        pytest.skip("Real YOLO weights or sample image not present (download documented in README)")
    image = cv2.imread(str(sample_image))
    assert image is not None
    image = cv2.resize(image, (480, 640))
    video = write_video(settings.videos_dir / "bus_clip.avi", [image, image, image], fps=5.0)
    detector = UltralyticsYoloDetector(model_path=model_path, settings=settings, device="cpu", imgsz=640)
    pipeline = SharedPipeline(settings, db, detector)
    started = time.perf_counter()
    result = pipeline.run_video(video, "yolo-store", "yolo-cam")
    elapsed = time.perf_counter() - started
    assert result.status == "completed", result.errors
    assert result.frames_processed == 3
    assert result.detections >= 3, "expected YOLO to detect people on the sample image"
    assert result.tracks >= 1
    assert result.evidence_count >= 1
    assert result.metrics["detector"] == "ultralytics-yolo"
    assert elapsed < 60
    run = db.get_run(result.run_id)
    assert run["status"] == "completed"
    assert len(db.list_evidence(run_id=result.run_id)) == result.evidence_count


def test_benchmark_runs_and_cleans_temp(db, settings):
    report = run_benchmark(settings, frames=12, fps=15.0, detector="synthetic")
    assert report["status"] == "completed"
    assert report["frames"] == 12
    assert report["frames_per_second"] > 0
    assert report["frame_ms_p95"] is not None
    assert report["thresholds"]["p95_frame_ms_target"] == 50.0
    assert report["tracks"] == 1
    assert not list((settings.data_dir / "benchmarks").glob("bench_*"))
