from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from store_assistant.alerts import AlertDispatcher, BaseNotifier, NotifierResult
from store_assistant.config import Settings
from store_assistant.detection import BaseDetector, DetectorError
from store_assistant.domain import BBox, Detection, Zone
from store_assistant.evidence import EvidenceManager
from store_assistant.ingestion.frame_source import SyntheticFrameSource, write_video
from store_assistant.pipeline import SharedPipeline
from store_assistant.pos import PosService

BASE = datetime(2026, 12, 27, 6, 0, 0, tzinfo=timezone.utc)


class ScriptedDetector(BaseDetector):
    name = "scripted"

    def __init__(self, script, fail_at: int | None = None):
        self.script = list(script)
        self.calls = 0
        self.fail_at = fail_at

    def detect(self, frame):
        idx = self.calls
        self.calls += 1
        if self.fail_at is not None and idx == self.fail_at:
            raise DetectorError("scripted detector failure")
        if idx < len(self.script):
            return self.script[idx]
        return self.script[-1] if self.script else []


class RecordingNotifier(BaseNotifier):
    channel = "recording"

    def __init__(self):
        self.alerts = []

    @property
    def enabled(self) -> bool:
        return True

    def send(self, alert):
        self.alerts.append(alert)
        return NotifierResult(self.channel, True, 200, 1)


def _empty_frame_factory(width=320, height=240):
    def factory(index: int):
        return np.zeros((height, width, 3), dtype=np.uint8)

    return factory


def _moving_detections():
    dets = []
    for i in range(6):
        x1 = 80 + 20 * i
        y1 = 40 + 20 * i
        dets.append([Detection(bbox=BBox(x1, y1, x1 + 40, y1 + 90), confidence=0.9)])
    return dets


def _checkout_zones(settings: Settings, db, store_id="store-1", camera_id="cam-1"):
    entrance = Zone(
        zone_id="z-entrance", store_id=store_id, camera_id=camera_id, name="Entrance",
        zone_type="entrance", polygon=[(0, 0), (0.45, 0), (0.45, 0.45), (0, 0.45)],
    )
    checkout = Zone(
        zone_id="z-checkout", store_id=store_id, camera_id=camera_id, name="Checkout",
        zone_type="checkout", polygon=[(0.5, 0.5), (1, 0.5), (1, 1), (0.5, 1)],
    )
    db.upsert_zone(entrance)
    db.upsert_zone(checkout)
    return entrance, checkout


def test_shared_pipeline_end_to_end_with_synthetic_source(db, settings):
    _checkout_zones(settings, db)
    detector = ScriptedDetector(_moving_detections())
    source = SyntheticFrameSource(
        frame_count=6, fps=10.0, width=320, height=240,
        frame_factory=_empty_frame_factory(), start_time=BASE,
    )
    pipeline = SharedPipeline(settings, db, detector)
    result = pipeline.run_source(source, "store-1", "cam-1")

    assert result.status == "completed", result.errors
    assert result.frames_processed == 6
    assert result.detections == 6
    assert result.tracks == 1
    assert result.evidence_count == 2
    assert result.events == 6
    assert result.alerts_count == 0
    assert result.errors == []
    assert detector.calls == 6
    assert result.metrics["detector"] == "scripted" and result.metrics["tracker"] == "bytetrack"
    assert result.metrics["unique_visitors"] == 1
    assert result.metrics["events_by_type"]["zone_enter"] == 2
    assert result.metrics["events_by_type"]["zone_exit"] == 2
    assert result.metrics["events_by_type"]["visit_start"] == 1
    assert result.metrics["events_by_type"]["visit_end"] == 1

    run = db.get_run(result.run_id)
    assert run is not None and run["status"] == "completed" and run["frames_processed"] == 6
    tracks = db.list_tracks(run_id=result.run_id)
    assert len(tracks) == 1
    assert tracks[0]["track_id"] == 1
    assert tracks[0]["hits"] == 6
    assert tracks[0]["zones_visited"] == ["z-entrance", "z-checkout"]

    events = db.list_events(run_id=result.run_id, ascending=True)
    by_type = {}
    for event in events:
        by_type.setdefault(event["event_type"], []).append(event)
    assert len(by_type["zone_enter"]) == 2
    checkout_enter = [e for e in by_type["zone_enter"] if e["zone_id"] == "z-checkout"][0]
    assert checkout_enter["metadata"]["zone_type"] == "checkout"
    assert "evidence_id" in checkout_enter["metadata"]
    entrance_exit = [e for e in by_type["zone_exit"] if e["zone_id"] == "z-entrance"][0]
    assert entrance_exit["metadata"]["dwell_ms"] == pytest.approx(200.0)
    checkout_exit = [e for e in by_type["zone_exit"] if e["zone_id"] == "z-checkout"][0]
    from store_assistant.domain import parse_datetime

    entered = parse_datetime(checkout_enter["timestamp"])
    exited = parse_datetime(checkout_exit["timestamp"])
    expected_dwell_ms = (exited - entered).total_seconds() * 1000.0
    assert expected_dwell_ms > 0
    assert checkout_exit["metadata"]["dwell_ms"] == pytest.approx(expected_dwell_ms)

    evidence = db.list_evidence(run_id=result.run_id)
    assert len(evidence) == 2
    assert {e.event_type for e in evidence} == {"visit_start", "zone_enter"}
    manager = EvidenceManager(db, settings)
    for record in evidence:
        data, _ = manager.read_image(record.evidence_id)
        assert len(data) > 0
        assert manager.resolve_path(record.image_path).is_file()


def test_shared_pipeline_restricted_zone_alert_with_dispatcher(db, settings):
    db.upsert_zone(
        Zone(
            zone_id="z-restricted", store_id="store-1", camera_id="cam-1", name="Staff Only",
            zone_type="restricted", polygon=[(0, 0), (0.45, 0), (0.45, 0.45), (0, 0.45)],
        )
    )
    bbox = BBox(20, 20, 60, 100)
    detector = ScriptedDetector([[Detection(bbox=bbox, confidence=0.95)]] * 3)
    notifier = RecordingNotifier()
    pipeline = SharedPipeline(settings, db, detector, dispatcher=AlertDispatcher([notifier]))
    source = SyntheticFrameSource(frame_count=3, fps=10.0, width=320, height=240,
                                  frame_factory=_empty_frame_factory(), start_time=BASE)
    result = pipeline.run_source(source, "store-1", "cam-1")
    assert result.status == "completed"
    assert result.alerts_count == 1
    alerts = db.list_alerts(store_id="store-1")
    assert len(alerts) == 1
    assert alerts[0]["rule"] == "restricted_zone_intrusion" and alerts[0]["severity"] == "high"
    assert alerts[0]["metadata"]["track_id"] == 1
    assert len(notifier.alerts) == 1 and notifier.alerts[0].rule == "restricted_zone_intrusion"
    # visit_start + restricted zone_enter evidence snapshots
    assert result.evidence_count == 2


def test_shared_pipeline_crowd_threshold_alert_is_throttled(db, settings):
    settings.crowd_threshold = 1
    detector = ScriptedDetector(
        [[Detection(BBox(10, 10, 50, 100), 0.9), Detection(BBox(250, 10, 290, 100), 0.9)]] * 4
    )
    pipeline = SharedPipeline(settings, db, detector)
    source = SyntheticFrameSource(frame_count=4, fps=10.0, width=320, height=240,
                                  frame_factory=_empty_frame_factory(), start_time=BASE)
    result = pipeline.run_source(source, "store-1", "cam-1")
    assert result.status == "completed"
    assert result.tracks == 2
    assert result.alerts_count == 1
    alerts = db.list_alerts(store_id="store-1")
    assert len(alerts) == 1
    assert alerts[0]["rule"] == "crowd_threshold_exceeded"
    assert alerts[0]["metadata"] == {"occupancy": 2, "threshold": 1}


def test_shared_pipeline_failure_persists_partial_run(db, settings):
    detector = ScriptedDetector(_moving_detections(), fail_at=2)
    pipeline = SharedPipeline(settings, db, detector)
    source = SyntheticFrameSource(frame_count=6, fps=10.0, width=320, height=240,
                                  frame_factory=_empty_frame_factory(), start_time=BASE)
    result = pipeline.run_source(source, "store-1", "cam-1")
    assert result.status == "failed"
    assert result.frames_processed == 2
    assert result.errors and "DetectorError" in result.errors[0]
    assert result.tracks == 1  # finalized partial analytics
    run = db.get_run(result.run_id)
    assert run["status"] == "failed"
    assert run["frames_processed"] == 2
    assert source._opened is False


def test_shared_pipeline_auto_pos_audit_and_reconciliation(db, settings):
    settings.pos_correlation_window_seconds = 2.0
    _checkout_zones(settings, db)
    detector = ScriptedDetector(_moving_detections())
    pipeline = SharedPipeline(settings, db, detector)
    source = SyntheticFrameSource(frame_count=6, fps=10.0, width=320, height=240,
                                  frame_factory=_empty_frame_factory(), start_time=BASE)
    result = pipeline.run_source(source, "store-1", "cam-1", auto_pos_audit=True)
    assert result.status == "completed"
    assert result.findings_count == 1
    findings = db.list_findings(store_id="store-1", run_id=result.run_id)
    assert [f["rule"] for f in findings] == ["checkout_without_transaction"]
    assert findings[0]["severity"] == "high"
    assert findings[0]["evidence_id"] is not None
    assert len(db.list_alerts(store_id="store-1")) == 1

    # Import a matching POS transaction for the checkout visit (frame 3..5 => 0.3..0.5s).
    service = PosService(db, settings)
    service.import_csv(
        "transaction_id,timestamp,total,payment_method,status\n"
        "T-MATCH,2026-12-27 06:00:00.4,50,cash,completed\n",
        "store-1",
    )
    # Re-audit the run: the stale correlation finding and alert must disappear.
    remaining = pipeline.audit_pos("store-1", "cam-1", run_id=result.run_id)
    assert remaining == []
    assert db.list_findings(store_id="store-1", run_id=result.run_id) == []
    assert db.list_alerts(store_id="store-1") == []


def test_shared_pipeline_run_video(tmp_path, db, settings):
    frames = [np.zeros((240, 320, 3), dtype=np.uint8) for _ in range(3)]
    video = write_video(tmp_path / "clip.avi", frames, fps=5.0)
    bbox = BBox(100, 100, 140, 200)
    detector = ScriptedDetector([[Detection(bbox=bbox, confidence=0.9)]] * 3)
    pipeline = SharedPipeline(settings, db, detector)
    result = pipeline.run_video(video, "store-1", "cam-1", start_time=BASE)
    assert result.status == "completed", result.errors
    assert result.frames_processed == 3
    assert result.tracks == 1
    assert db.get_run(result.run_id)["status"] == "completed"
