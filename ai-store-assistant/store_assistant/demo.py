"""Synthetic demo mode (explicitly simulated, does not use YOLO or real cameras)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import cv2
import numpy as np

from store_assistant.alerts.notifier import AlertDispatcher
from store_assistant.analytics.service import AnalyticsService
from store_assistant.config import Settings
from store_assistant.detection.base import BaseDetector
from store_assistant.domain import BBox, Detection, Zone, iso, utcnow
from store_assistant.ingestion.frame_source import SyntheticFrameSource
from store_assistant.pipeline.shared import SharedPipeline
from store_assistant.pos.service import PosService
from store_assistant.storage.database import Database

DEMO_WIDTH = 640
DEMO_HEIGHT = 360


def demo_bbox(index: int, frames: int = 40, width: int = DEMO_WIDTH, height: int = DEMO_HEIGHT) -> BBox:
    progress = min(1.0, max(0.0, index / max(1, frames - 1)))
    cx = width * (70.0 / DEMO_WIDTH) + (width * 450.0 / DEMO_WIDTH) * progress
    cy = height * (130.0 / DEMO_HEIGHT) + (height * 100.0 / DEMO_HEIGHT) * progress
    box_w = width * (60.0 / DEMO_WIDTH)
    box_h = height * (140.0 / DEMO_HEIGHT)
    return BBox(cx - box_w / 2.0, cy - box_h / 2.0, cx + box_w / 2.0, cy + box_h / 2.0)


class DemoPersonDetector(BaseDetector):
    """Deterministic synthetic 'person' detector for demo and benchmarks."""

    name = "synthetic-demo"

    def __init__(self, frames: int = 40, width: int = DEMO_WIDTH, height: int = DEMO_HEIGHT) -> None:
        self.frames = max(1, int(frames))
        self.width = int(width)
        self.height = int(height)
        self.calls = 0

    def reset(self) -> None:
        self.calls = 0

    def detect(self, frame: np.ndarray) -> list[Detection]:
        index = self.calls
        self.calls += 1
        return [Detection(bbox=demo_bbox(index, self.frames, self.width, self.height), confidence=0.92)]


def demo_frame_factory(frames: int = 40, width: int = DEMO_WIDTH, height: int = DEMO_HEIGHT):
    def factory(index: int) -> np.ndarray:
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[:, :] = (22, 26, 34)
        # floor grid
        for x in range(0, width, max(1, width // 16)):
            cv2.line(frame, (x, 0), (x, height), (38, 44, 56), 1)
        for y in range(0, height, max(1, height // 9)):
            cv2.line(frame, (0, y), (width, y), (38, 44, 56), 1)
        bbox = demo_bbox(index, frames, width, height)
        p1 = (int(bbox.x1), int(bbox.y1))
        p2 = (int(bbox.x2), int(bbox.y2))
        cv2.rectangle(frame, p1, p2, (196, 142, 70), -1)
        head_r = max(4, int(bbox.width / 4))
        cv2.circle(frame, (int(bbox.cx), int(bbox.y1 + head_r)), head_r, (230, 190, 140), -1)
        cv2.putText(
            frame,
            "SYNTHETIC DEMO - NOT A REAL CAMERA",
            (12, height - 14),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (180, 180, 180),
            1,
            cv2.LINE_AA,
        )
        return frame

    return factory


def demo_zones(store_id: str, camera_id: str, *, create_restricted: bool = False) -> list[Zone]:
    prefix = f"{store_id}-{camera_id}"
    zones = [
        Zone(
            zone_id=f"{prefix}-entrance",
            store_id=store_id,
            camera_id=camera_id,
            name="Entrance",
            zone_type="entrance",
            polygon=[(0.02, 0.15), (0.30, 0.15), (0.30, 0.85), (0.02, 0.85)],
            color="#0ea5e9",
        ),
        Zone(
            zone_id=f"{prefix}-checkout",
            store_id=store_id,
            camera_id=camera_id,
            name="Checkout",
            zone_type="checkout",
            polygon=[(0.66, 0.45), (0.99, 0.45), (0.99, 0.99), (0.66, 0.99)],
            color="#22c55e",
        ),
    ]
    if create_restricted:
        zones.append(
            Zone(
                zone_id=f"{prefix}-restricted",
                store_id=store_id,
                camera_id=camera_id,
                name="Staff Only",
                zone_type="restricted",
                polygon=[(0.30, 0.42), (0.66, 0.42), (0.66, 0.95), (0.30, 0.95)],
                color="#ef4444",
            )
        )
    return zones


def _demo_pos_csv(checkout_ts: datetime, store_id: str) -> str:
    match_ts = iso(checkout_ts + timedelta(seconds=0.1))
    bad_ts = iso(checkout_ts + timedelta(seconds=0.2))
    return (
        "transaction_id,timestamp,store_id,sku,item_name,quantity,unit_price,line_total,subtotal,total,payment_method,status\n"
        f"M-DEMO,{match_ts},{store_id},SKU1,Demo Item,1,100,100,100,100,cash,completed\n"
        f"M-BAD,{bad_ts},{store_id},SKU2,Demo Item 2,1,50,50,50,999,cash,completed\n"
    )


def run_demo(
    settings: Settings,
    db: Database,
    *,
    store_id: str = "store-1",
    camera_id: str = "cam-1",
    frames: int = 40,
    fps: float = 10.0,
    create_pos: bool = True,
    create_restricted_zone: bool = False,
    start_time: datetime | None = None,
) -> dict[str, Any]:
    """Run a self-contained synthetic demo through the real shared pipeline.

    The detector and frames are synthetic; tracking, analytics, SQLite, evidence,
    alerts and POS audit are the production code paths.
    """
    settings.ensure_dirs()
    db.ensure_camera(camera_id, store_id)
    zones = demo_zones(store_id, camera_id, create_restricted=create_restricted_zone)
    for zone in zones:
        db.upsert_zone(zone)
    start = start_time or utcnow()
    detector = DemoPersonDetector(frames=frames, width=DEMO_WIDTH, height=DEMO_HEIGHT)
    source = SyntheticFrameSource(
        frame_count=frames,
        fps=fps,
        width=DEMO_WIDTH,
        height=DEMO_HEIGHT,
        frame_factory=demo_frame_factory(frames, DEMO_WIDTH, DEMO_HEIGHT),
        start_time=start,
        source_name="synthetic-demo",
    )
    pipeline = SharedPipeline(
        settings,
        db,
        detector,
        dispatcher=AlertDispatcher.from_settings(settings),
    )
    result = pipeline.run_source(
        source,
        store_id,
        camera_id,
        auto_pos_audit=not create_pos,
        pos_audit_window_seconds=settings.pos_correlation_window_seconds,
    )
    if create_pos and result.status != "failed":
        checkout_zone_id = f"{store_id}-{camera_id}-checkout"
        checkout_events = db.list_events(
            store_id=store_id,
            camera_id=camera_id,
            run_id=result.run_id,
            event_type="zone_enter",
            limit=100,
            ascending=True,
        )
        checkout_events = [e for e in checkout_events if e["zone_id"] == checkout_zone_id]
        timestamp = start
        if checkout_events:
            from store_assistant.domain import parse_datetime

            timestamp = parse_datetime(checkout_events[0]["timestamp"]) or start
        service = PosService(db, settings)
        service.import_csv(_demo_pos_csv(timestamp, store_id), store_id)
        findings = pipeline.audit_pos(store_id, camera_id, run_id=result.run_id)
        result.findings_count = len(findings)
        db.upsert_run(result)
    summary = AnalyticsService(db, settings).summary(store_id, run_id=result.run_id, camera_id=camera_id)
    findings_rows = db.list_findings(store_id=store_id, run_id=result.run_id, limit=200)
    alert_rows = [
        alert
        for alert in db.list_alerts(store_id=store_id, limit=500)
        if alert.get("run_id") == result.run_id
    ]
    return {
        "simulation": True,
        "note": "Synthetic frames and a scripted detector; production pipeline, SQLite, evidence, alerts and POS audit code paths are used.",
        "run": result.to_dict(),
        "summary": summary,
        "findings": findings_rows,
        "alerts": alert_rows,
    }
