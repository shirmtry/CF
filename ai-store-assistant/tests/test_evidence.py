from __future__ import annotations

from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
import pytest

from store_assistant.domain import BBox, EvidenceRecord
from store_assistant.evidence import EvidenceError, EvidenceManager

BASE = datetime(2026, 12, 27, 6, 0, 0, tzinfo=timezone.utc)


def test_save_snapshot_crop_and_full(db, settings, frame_bgr):
    manager = EvidenceManager(db, settings)
    frame_bgr[:, :] = (10, 20, 30)
    frame_bgr[50:180, 100:180] = (200, 100, 50)
    record = manager.save_snapshot(
        frame_bgr,
        store_id="store-1",
        camera_id="cam-1",
        run_id="run-1",
        track_id=3,
        event_type="visit_start",
        timestamp=BASE,
        frame_index=7,
        bbox=BBox(100, 50, 180, 180),
        metadata={"zone_id": "z1"},
    )
    assert record.evidence_id.startswith("ev_")
    assert record.width == 104 and record.height == 170
    assert record.metadata["frame_size"] == [320, 240]
    assert record.metadata["bbox"] == [100.0, 50.0, 180.0, 180.0]
    assert record.metadata["crop"] == [88, 30, 192, 200]
    assert record.metadata["zone_id"] == "z1"
    assert record.image_path.startswith("store-1/20261227/")
    stored = db.get_evidence(record.evidence_id)
    assert stored is not None and stored.sha256 == record.sha256
    data, loaded = manager.read_image(record.evidence_id)
    assert loaded.evidence_id == record.evidence_id
    import hashlib

    assert hashlib.sha256(data).hexdigest() == record.sha256
    decoded = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded.shape == (170, 104, 3)
    assert manager.count_for_track("run-1", "cam-1", 3, "visit_start") == 1
    assert manager.count_for_track("run-1", "cam-1", 3) == 1

    full = manager.save_snapshot(
        frame_bgr,
        store_id="store-1",
        camera_id="cam-1",
        run_id="run-1",
        track_id=4,
        event_type="zone_enter",
        timestamp=BASE,
        frame_index=8,
    )
    assert full.width == 320 and full.height == 240
    assert "crop" not in full.metadata and "bbox" not in full.metadata
    assert full.metadata["frame_size"] == [320, 240]


def test_evidence_rejects_invalid_frame_and_path_traversal(db, settings, frame_bgr):
    manager = EvidenceManager(db, settings)
    with pytest.raises(EvidenceError):
        manager.save_snapshot(np.zeros((10, 10), dtype=np.uint8), store_id="s", camera_id="c")
    with pytest.raises(EvidenceError):
        manager.resolve_path("../outside.jpg")
    record = EvidenceRecord(
        evidence_id="ev-evil",
        run_id=None,
        store_id="s",
        camera_id="c",
        track_id=None,
        event_type="x",
        timestamp=BASE,
        frame_index=0,
        image_path="../escape.jpg",
        sha256="x",
        width=1,
        height=1,
    )
    db.insert_evidence(record)
    with pytest.raises(EvidenceError):
        manager.resolve_path(record.image_path)
    with pytest.raises(EvidenceError):
        manager.read_image("ev-evil")
    with pytest.raises(KeyError):
        manager.read_image("ev-missing")


def test_evidence_cleanup_retention(db, settings, frame_bgr):
    manager = EvidenceManager(db, settings, retention_days=30)
    old_ts = BASE - timedelta(days=40)
    old = manager.save_snapshot(
        frame_bgr, store_id="s1", camera_id="c1", run_id="r1", track_id=1,
        event_type="visit_start", timestamp=old_ts,
    )
    new = manager.save_snapshot(
        frame_bgr, store_id="s1", camera_id="c1", run_id="r1", track_id=2,
        event_type="visit_start", timestamp=BASE,
    )
    old_path = manager.resolve_path(old.image_path)
    assert old_path.is_file()
    old_size = old_path.stat().st_size
    result = manager.cleanup(retention_days=30, now=BASE)
    assert result["removed"] == 1
    assert result["bytes_freed"] == old_size
    assert result["errors"] == 0
    assert not old_path.exists()
    assert db.get_evidence(old.evidence_id) is None
    assert db.get_evidence(new.evidence_id) is not None
    assert manager.resolve_path(new.image_path).is_file()
    # second cleanup is a no-op
    assert manager.cleanup(retention_days=30, now=BASE)["removed"] == 0
    with pytest.raises(ValueError):
        manager.cleanup(retention_days=-1)
