from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from store_assistant.config import Settings
from store_assistant.domain import (
    BBox,
    Detection,
    Event,
    PosItem,
    PosTransaction,
    Zone,
    ensure_utc,
    iso,
    parse_datetime,
    utcnow,
)
from store_assistant.zones.geometry import (
    bbox_center_normalized,
    is_self_intersecting,
    point_in_polygon,
    polygon_area,
    validate_polygon,
    validate_zone_type,
    zones_for_bbox,
)


def test_bbox_geometry_and_iou():
    box = BBox(20, 10, 10, 30)  # normalized to x1<=x2, y1<=y2
    assert (box.x1, box.y1, box.x2, box.y2) == (10.0, 10.0, 20.0, 30.0)
    assert box.width == 10.0 and box.height == 20.0
    assert box.area == 200.0
    assert box.center == (15.0, 20.0)
    assert box.iou(BBox(10, 10, 20, 30)) == pytest.approx(1.0)
    assert box.iou(BBox(30, 30, 40, 40)) == 0.0
    half = BBox(10, 10, 20, 20)
    assert box.iou(half) == pytest.approx(100.0 / 200.0)
    assert box.clip(15, 15) == BBox(10, 10, 15, 15)
    assert box.pad(0.5, 50, 50).x1 >= 0


def test_bbox_rejects_non_finite():
    with pytest.raises(ValueError):
        BBox(float("nan"), 0, 1, 1)


def test_datetime_helpers():
    now = utcnow()
    assert parse_datetime(iso(now)) == now
    naive = datetime(2026, 1, 2, 3, 4, 5)
    assert ensure_utc(naive).tzinfo == timezone.utc
    assert parse_datetime("2026-01-02 03:04:05").year == 2026
    with pytest.raises(ValueError):
        parse_datetime("not-a-date")


def test_polygon_validation_and_geometry():
    square = validate_polygon([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])
    assert polygon_area(square) == pytest.approx(0.64)
    assert point_in_polygon(0.5, 0.5, square)
    assert not point_in_polygon(0.05, 0.05, square)
    assert point_in_polygon(0.1, 0.5, square)  # on edge
    assert not is_self_intersecting(square)

    with pytest.raises(ValueError):
        validate_polygon([[0, 0], [1, 1]])
    with pytest.raises(ValueError):
        validate_polygon([[0, 0], [1, 0], [1, 1], [0, 1.5]])
    with pytest.raises(ValueError):
        validate_polygon([[0, 0], [0, 0], [0, 0]])
    bowtie = [[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]]
    assert is_self_intersecting(bowtie)
    with pytest.raises(ValueError):
        validate_polygon(bowtie)


def test_zone_type_validation():
    assert validate_zone_type("Checkout") == "checkout"
    with pytest.raises(ValueError):
        validate_zone_type("unknown")


def test_zone_contains_bbox_center():
    zone = Zone(
        zone_id="z1",
        store_id="s1",
        camera_id="c1",
        name="Checkout",
        zone_type="checkout",
        polygon=[(0.5, 0.5), (1.0, 0.5), (1.0, 1.0), (0.5, 1.0)],
    )
    assert bbox_center_normalized(BBox(200, 150, 260, 220), 320, 240) == (pytest.approx(0.71875), pytest.approx(0.7708333))
    assert zones_for_bbox([zone], BBox(200, 150, 260, 220), 320, 240) == [zone]
    assert zones_for_bbox([zone], BBox(0, 0, 20, 20), 320, 240) == []


def test_settings_defaults_are_d_safe_and_hide_secrets(tmp_path):
    s = Settings(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        log_dir=tmp_path / "logs",
        models_dir=tmp_path / "models",
        api_key="secret-api",
        telegram_bot_token="secret-token",
        telegram_chat_id="123",
        webhook_secret="secret-hook",
    )
    public = s.public_dict()
    assert "secret" not in repr(public)
    assert public["telegram_configured"] is True
    assert public["api_key_configured"] is True
    assert s.yolo_model_path == tmp_path / "models" / "yolov8n.pt"


def test_domain_serialization():
    now = utcnow()
    event = Event(
        event_type="zone_enter",
        store_id="s1",
        camera_id="c1",
        timestamp=now,
        frame_index=3,
        track_id=7,
        zone_id="z1",
        bbox=BBox(1, 2, 3, 4),
        confidence=0.81234,
        metadata={"dwell_ms": 0},
    )
    data = event.to_dict()
    assert data["event_type"] == "zone_enter"
    assert data["bbox"] == [1.0, 2.0, 3.0, 4.0]
    assert data["confidence"] == 0.8123

    tx = PosTransaction(
        transaction_id="T1",
        store_id="s1",
        timestamp=now,
        total=25.0,
        subtotal=25.0,
        items=[PosItem("SKU1", "Milk", 2, 10.0, 20.0), PosItem("SKU2", "Bread", 1, 5.0, 5.0)],
    )
    assert tx.items_total == 25.0
    assert tx.to_dict()["items"][0]["sku"] == "SKU1"

    later = now + timedelta(seconds=5)
    assert later > now
