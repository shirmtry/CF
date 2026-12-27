from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from store_assistant.analytics import AnalyticsEngine, AnalyticsService
from store_assistant.config import Settings
from store_assistant.domain import (
    Alert,
    AuditFinding,
    BBox,
    Event,
    PosItem,
    PosTransaction,
    TrackedObject,
    VisitorSession,
    Zone,
)

BASE = datetime(2026, 12, 27, 6, 0, 0, tzinfo=timezone.utc)


def _zone(zone_id: str, name: str, zone_type: str, polygon):
    return Zone(
        zone_id=zone_id,
        store_id="s1",
        camera_id="c1",
        name=name,
        zone_type=zone_type,
        polygon=polygon,
    )


def _track(track_id: int, bbox: BBox, conf: float = 0.9) -> TrackedObject:
    return TrackedObject(track_id=track_id, bbox=bbox, confidence=conf, age=1, hits=1)


def test_analytics_engine_zone_visits_and_finalize():
    zones = [
        _zone("z-entrance", "Entrance", "entrance", [(0, 0), (0.45, 0), (0.45, 0.45), (0, 0.45)]),
        _zone("z-checkout", "Checkout", "checkout", [(0.5, 0.5), (1, 0.5), (1, 1), (0.5, 1)]),
    ]
    engine = AnalyticsEngine(
        run_id="run-1", store_id="s1", camera_id="c1", zones=zones, session_timeout_seconds=5.0
    )
    entrance_bbox = BBox(10, 10, 30, 50)
    checkout_bbox = BBox(180, 130, 220, 220)

    events0 = engine.update([_track(1, entrance_bbox)], 0, BASE, 320, 240)
    assert [e.event_type for e in events0] == ["visit_start", "zone_enter"]
    assert events0[1].zone_id == "z-entrance"

    assert engine.update([_track(1, entrance_bbox)], 1, BASE + timedelta(seconds=0.1), 320, 240) == []

    events2 = engine.update([_track(1, checkout_bbox)], 2, BASE + timedelta(seconds=0.2), 320, 240)
    by_type = {e.event_type: e for e in events2}
    assert set(by_type) == {"zone_enter", "zone_exit"}
    assert by_type["zone_enter"].zone_id == "z-checkout"
    assert by_type["zone_exit"].zone_id == "z-entrance"
    assert by_type["zone_exit"].metadata["dwell_ms"] == pytest.approx(200.0)

    assert engine.update([_track(1, checkout_bbox)], 3, BASE + timedelta(seconds=0.3), 320, 240) == []
    final = engine.finalize()
    final_by_type = {e.event_type: e for e in final}
    assert set(final_by_type) == {"zone_exit", "visit_end"}
    assert final_by_type["zone_exit"].zone_id == "z-checkout"
    assert final_by_type["zone_exit"].metadata["dwell_ms"] == pytest.approx(100.0)
    assert final_by_type["visit_end"].metadata["duration_seconds"] == pytest.approx(0.3)

    sessions = engine.all_sessions()
    assert len(sessions) == 1
    session = sessions[0]
    assert session.ended_at == BASE + timedelta(seconds=0.3)
    assert session.duration_seconds == pytest.approx(0.3)
    assert session.zones_visited == ["z-entrance", "z-checkout"]
    assert session.hits == 4
    assert session.avg_confidence == pytest.approx(0.9)
    assert engine.finalize() == []
    assert engine.summary()["unique_visitors"] == 1


def test_analytics_engine_session_timeout_and_resume():
    engine = AnalyticsEngine(
        run_id="run-1",
        store_id="s1",
        camera_id="c1",
        zones=[],
        session_timeout_seconds=0.25,
    )
    bbox = BBox(10, 10, 30, 50)
    first = engine.update([_track(7, bbox)], 0, BASE, 320, 240)
    assert [e.event_type for e in first] == ["visit_start"]
    timed_out = engine.update([], 1, BASE + timedelta(seconds=0.3), 320, 240)
    assert [e.event_type for e in timed_out] == ["visit_end"]
    assert timed_out[0].timestamp == BASE
    assert engine.active_track_ids == set()

    resumed = engine.update([_track(7, bbox)], 2, BASE + timedelta(seconds=0.4), 320, 240)
    assert [e.event_type for e in resumed] == ["visit_start"]
    assert resumed[0].metadata["resumed"] is True
    final = engine.finalize()
    assert [e.event_type for e in final] == ["visit_end"]
    assert len(engine.all_sessions()) == 1


def test_analytics_engine_multiple_tracks_and_zone_exit_on_timeout():
    zone = _zone("z1", "Shelf", "shelf", [(0, 0), (1, 0), (1, 1), (0, 1)])
    engine = AnalyticsEngine(
        run_id="run-1", store_id="s1", camera_id="c1", zones=[zone], session_timeout_seconds=0.5
    )
    bbox = BBox(20, 20, 60, 80)
    events = engine.update([_track(1, bbox), _track(2, bbox)], 0, BASE, 320, 240)
    assert sum(1 for e in events if e.event_type == "visit_start") == 2
    assert sum(1 for e in events if e.event_type == "zone_enter") == 2
    timeout_events = engine.update([], 1, BASE + timedelta(seconds=1.0), 320, 240)
    assert sum(1 for e in timeout_events if e.event_type == "zone_exit") == 2
    assert sum(1 for e in timeout_events if e.event_type == "visit_end") == 2
    assert all(e.metadata["dwell_ms"] == 0.0 for e in timeout_events if e.event_type == "zone_exit")


def test_analytics_service_summary(db, settings):
    db.upsert_zone(
        Zone(
            zone_id="z-checkout",
            store_id="s1",
            camera_id="c1",
            name="Checkout",
            zone_type="checkout",
            polygon=[(0.5, 0.5), (1, 0.5), (1, 1), (0.5, 1)],
        )
    )
    db.upsert_tracks(
        [
            VisitorSession(
                run_id="run-1",
                store_id="s1",
                camera_id="c1",
                track_id=1,
                label="person",
                started_at=BASE,
                first_frame=0,
                last_seen_at=BASE + timedelta(seconds=10),
                last_frame=100,
                hits=50,
                avg_confidence=0.9,
                ended_at=BASE + timedelta(seconds=10),
                zones_visited=["z-checkout"],
            ),
            VisitorSession(
                run_id="run-1",
                store_id="s1",
                camera_id="c1",
                track_id=2,
                label="person",
                started_at=BASE + timedelta(seconds=5),
                first_frame=50,
                last_seen_at=BASE + timedelta(seconds=15),
                last_frame=150,
                hits=50,
                avg_confidence=0.8,
                ended_at=BASE + timedelta(seconds=15),
                zones_visited=["z-checkout"],
            ),
        ]
    )
    db.insert_events(
        [
            Event("zone_enter", "s1", "c1", BASE + timedelta(seconds=5), 50, track_id=1, zone_id="z-checkout", run_id="run-1"),
            Event("zone_exit", "s1", "c1", BASE + timedelta(seconds=10), 100, track_id=1, zone_id="z-checkout", run_id="run-1", metadata={"dwell_ms": 5000.0}),
            Event("zone_enter", "s1", "c1", BASE + timedelta(seconds=6), 60, track_id=2, zone_id="z-checkout", run_id="run-1"),
            Event("zone_exit", "s1", "c1", BASE + timedelta(seconds=14), 140, track_id=2, zone_id="z-checkout", run_id="run-1", metadata={"dwell_ms": 8000.0}),
        ]
    )
    db.upsert_pos_transactions(
        [
            PosTransaction("T1", "s1", BASE + timedelta(seconds=9), total=100.0, subtotal=100.0, items=[PosItem("A", "A", 1, 100, 100)]),
            PosTransaction("T2", "s1", BASE + timedelta(seconds=20), total=50.0, subtotal=50.0, items=[PosItem("B", "B", 1, 50, 50)]),
            PosTransaction("T3", "s1", BASE + timedelta(seconds=12), total=30.0, subtotal=30.0, status="refunded", items=[PosItem("C", "C", 1, 30, 30)]),
        ]
    )
    db.insert_findings(
        [
            AuditFinding(store_id="s1", rule="receipt_total_mismatch", severity="high", message="x", run_id="run-1"),
            AuditFinding(store_id="s1", rule="void_or_refund", severity="medium", message="y", run_id="run-1"),
        ]
    )
    db.insert_alert(Alert(store_id="s1", rule="restricted_zone_intrusion", severity="high", message="z", camera_id="c1", run_id="run-1"))

    service = AnalyticsService(db, settings)
    summary = service.summary("s1", run_id="run-1", window_seconds=1.0)
    assert summary["unique_visitors"] == 2
    assert summary["avg_visit_seconds"] == pytest.approx(10.0)
    assert summary["peak_occupancy"] == 2
    assert summary["avg_occupancy"] == pytest.approx(20.0 / 15.0, abs=1e-3)
    assert summary["total_zone_entries"] == 2
    zone = summary["zones"][0]
    assert zone["zone_id"] == "z-checkout" and zone["entries"] == 2 and zone["exits"] == 2
    assert zone["total_dwell_ms"] == pytest.approx(13000.0)
    assert zone["avg_dwell_ms"] == pytest.approx(6500.0)
    assert zone["unique_visitors"] == 2
    assert summary["visits_per_hour"] == {"2026-12-27 06:00": 2}
    assert summary["peak_hour"] == {"hour": "2026-12-27 06:00", "visits": 2}
    assert summary["pos"] == {
        "transactions": 3,
        "completed": 2,
        "void": 0,
        "refunded": 1,
        "revenue": 150.0,
        "avg_ticket": 75.0,
        "currency": "VND",
    }
    assert summary["checkout"]["configured"] is True
    assert summary["checkout"]["checkout_visitors"] == 2
    assert summary["checkout"]["matched_transactions"] == 1
    assert summary["checkout"]["conversion_rate"] == pytest.approx(0.5)
    assert summary["audit"]["findings"] == 2
    assert summary["audit"]["by_severity"]["high"] == 1
    assert summary["audit"]["by_severity"]["medium"] == 1
    assert summary["alerts"]["open"] == 1
    assert summary["data_window"]["first_visit"] == BASE.isoformat()
    assert summary["data_window"]["last_visit"] == (BASE + timedelta(seconds=15)).isoformat()
    assert summary["events_truncated"] is False

    empty = service.summary("no-such-store")
    assert empty["unique_visitors"] == 0
    assert empty["checkout"]["configured"] is False
    assert empty["checkout"]["conversion_rate"] is None
    assert empty["peak_hour"] is None
    assert empty["zones"] == []
