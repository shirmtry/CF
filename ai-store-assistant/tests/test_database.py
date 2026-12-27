from __future__ import annotations

from datetime import timedelta

import pytest

from store_assistant.domain import (
    Alert,
    AuditFinding,
    BBox,
    Event,
    EvidenceRecord,
    PipelineResult,
    PosItem,
    PosTransaction,
    VisitorSession,
    Zone,
    utcnow,
)
from store_assistant.storage.database import Database


def _zone(zone_id="zone-1", name="Checkout", zone_type="checkout"):
    return Zone(
        zone_id=zone_id,
        store_id="store-1",
        camera_id="cam-1",
        name=name,
        zone_type=zone_type,
        polygon=[(0.5, 0.5), (1.0, 0.5), (1.0, 1.0), (0.5, 1.0)],
    )


def test_db_init_and_ping(tmp_path):
    database = Database(tmp_path / "nested" / "test.db")
    database.init_schema()
    assert database.ping() is True
    stats = database.stats()
    assert stats["events"] == 0 and stats["zones"] == 0
    # idempotent
    database.init_schema()


def test_stores_cameras_and_zones_crud(db):
    store = db.upsert_store("store-1", "Store One", "123 Main", "Asia/Ho_Chi_Minh")
    assert store["store_id"] == "store-1"
    assert db.get_store("store-1")["name"] == "Store One"
    cam = db.upsert_camera("cam-1", "store-1", "Entrance", "0", "front")
    assert cam["store_id"] == "store-1"
    assert db.list_cameras("store-1")[0]["camera_id"] == "cam-1"

    zone = db.upsert_zone(_zone())
    assert zone.zone_id == "zone-1"
    assert zone.polygon[0] == (0.5, 0.5)
    assert db.get_zone("zone-1").name == "Checkout"
    assert len(db.list_zones("store-1", "cam-1")) == 1
    assert db.list_zones(store_id="other") == []

    updated = _zone()
    updated.name = "Checkout 2"
    updated.polygon = [(0.1, 0.1), (0.4, 0.1), (0.4, 0.4), (0.1, 0.4)]
    assert db.upsert_zone(updated).name == "Checkout 2"
    assert db.get_zone("zone-1").polygon[0] == (0.1, 0.1)

    assert db.delete_zone("zone-1") is True
    assert db.delete_zone("zone-1") is False
    assert db.get_zone("zone-1") is None


def test_runs_tracks_events(db):
    db.ensure_camera("cam-1", "store-1")
    now = utcnow()
    run = PipelineResult(run_id="run-1", store_id="store-1", camera_id="cam-1", source="synthetic", status="running")
    db.upsert_run(run)
    saved = db.get_run("run-1")
    assert saved["status"] == "running" and saved["metrics"] == {}

    run.status = "completed"
    run.frames_processed = 10
    run.finished_at = now
    run.metrics = {"fps": 12.5}
    run.errors = ["none"]
    db.upsert_run(run)
    saved = db.get_run("run-1")
    assert saved["status"] == "completed" and saved["frames_processed"] == 10
    assert saved["metrics"] == {"fps": 12.5} and saved["errors"] == ["none"]
    assert len(db.list_runs("store-1")) == 1

    session = VisitorSession(
        run_id="run-1",
        store_id="store-1",
        camera_id="cam-1",
        track_id=1,
        label="person",
        started_at=now,
        first_frame=0,
        last_seen_at=now + timedelta(seconds=4),
        last_frame=40,
        hits=20,
        avg_confidence=0.9,
        ended_at=now + timedelta(seconds=4),
        zones_visited=["zone-1"],
    )
    assert db.upsert_tracks([session]) == 1
    tracks = db.list_tracks(run_id="run-1")
    assert tracks[0]["track_id"] == 1 and tracks[0]["zones_visited"] == ["zone-1"]

    events = [
        Event("visit_start", "store-1", "cam-1", now, 0, track_id=1, run_id="run-1", confidence=0.9),
        Event("zone_enter", "store-1", "cam-1", now + timedelta(seconds=1), 10, track_id=1, zone_id="zone-1", run_id="run-1", bbox=BBox(1, 2, 3, 4), metadata={"x": 1}),
        Event("zone_exit", "store-1", "cam-1", now + timedelta(seconds=3), 30, track_id=1, zone_id="zone-1", run_id="run-1", metadata={"dwell_ms": 2000}),
    ]
    assert db.insert_events(events) == 3
    assert db.insert_events(events) == 0  # duplicate event ids ignored
    assert db.count_events(store_id="store-1") == 3
    assert db.count_events(run_id="run-1", event_type="zone_enter") == 1
    assert db.event_type_counts(run_id="run-1") == {"visit_start": 1, "zone_enter": 1, "zone_exit": 1}
    listed = db.list_events(store_id="store-1", ascending=True)
    assert [e["event_type"] for e in listed] == ["visit_start", "zone_enter", "zone_exit"]
    assert listed[1]["bbox"] == [1.0, 2.0, 3.0, 4.0]
    assert listed[1]["metadata"] == {"x": 1}
    filtered = db.list_events(store_id="store-1", event_type="zone_enter", start=now + timedelta(seconds=0.5), end=now + timedelta(seconds=2))
    assert len(filtered) == 1


def test_pos_upsert_and_listing(db):
    now = utcnow()
    tx1 = PosTransaction(
        transaction_id="T1",
        store_id="store-1",
        timestamp=now,
        total=25.0,
        subtotal=25.0,
        cashier="Alice",
        register="R1",
        payment_method="cash",
        items=[PosItem("SKU1", "Milk", 2, 10.0, 20.0), PosItem("SKU2", "Bread", 1, 5.0, 5.0)],
    )
    tx2 = PosTransaction(
        transaction_id="T2",
        store_id="store-1",
        timestamp=now + timedelta(minutes=5),
        total=9.0,
        subtotal=10.0,
        discount=1.0,
        status="refunded",
        items=[PosItem("SKU3", "Tea", 1, 10.0, 10.0)],
    )
    assert db.upsert_pos_transactions([tx1, tx2]) == 2
    loaded = db.list_pos_transactions(store_id="store-1")
    assert [t.transaction_id for t in loaded] == ["T1", "T2"]
    assert loaded[0].items_total == 25.0 and len(loaded[0].items) == 2
    assert loaded[1].status == "refunded"

    # upsert replaces items
    tx1.items = [PosItem("SKU1", "Milk", 3, 10.0, 30.0)]
    tx1.subtotal = tx1.total = 30.0
    db.upsert_pos_transactions([tx1])
    loaded = db.list_pos_transactions(store_id="store-1", status="completed")
    assert len(loaded) == 1 and loaded[0].items[0].quantity == 3.0
    assert db.list_pos_transactions(store_id="store-1", start=now + timedelta(minutes=1))[0].transaction_id == "T2"


def test_findings_evidence_alerts(db):
    now = utcnow()
    f1 = AuditFinding(store_id="store-1", rule="receipt_total_mismatch", severity="high", message="mismatch", transaction_id="T1")
    f2 = AuditFinding(store_id="store-1", rule="void_or_refund", severity="medium", message="refund", transaction_id="T2")
    assert db.insert_findings([f1, f2]) == 2
    assert db.insert_findings([f1]) == 0
    assert len(db.list_findings(store_id="store-1")) == 2
    assert [f["rule"] for f in db.list_findings(store_id="store-1", min_severity="high")] == ["receipt_total_mismatch"]

    ev = EvidenceRecord(
        evidence_id="ev-1",
        run_id="run-1",
        store_id="store-1",
        camera_id="cam-1",
        track_id=1,
        event_type="zone_enter",
        timestamp=now,
        frame_index=5,
        image_path="evidence/store-1/20261227/ev-1.jpg",
        sha256="abc",
        width=100,
        height=80,
        metadata={"zone_id": "zone-1"},
    )
    db.insert_evidence(ev)
    loaded = db.get_evidence("ev-1")
    assert loaded.sha256 == "abc" and loaded.metadata["zone_id"] == "zone-1"
    assert len(db.list_evidence(store_id="store-1", track_id=1)) == 1
    assert db.delete_evidence("ev-1") is True

    alert = Alert(store_id="store-1", rule="restricted_zone_intrusion", severity="high", message="intrusion", camera_id="cam-1", run_id="run-1")
    db.insert_alert(alert)
    assert db.get_alert(alert.alert_id)["status"] == "open"
    assert len(db.list_alerts(status="open")) == 1
    assert db.ack_alert(alert.alert_id) is True
    assert db.ack_alert(alert.alert_id) is False
    assert db.get_alert(alert.alert_id)["status"] == "acknowledged"
    assert db.list_alerts(status="open") == []
