"""Domain models shared across ingestion, tracking, analytics, POS and API layers."""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

PERSON_CLASS_ID = 0
PERSON_LABEL = "person"

VALID_ZONE_TYPES = ("entrance", "checkout", "shelf", "aisle", "restricted", "storage", "other")
VALID_SEVERITIES = ("info", "low", "medium", "high", "critical")
SEVERITY_ORDER = {name: idx for idx, name in enumerate(VALID_SEVERITIES)}
REVIEW_STATUSES = ("pending_review", "reviewed", "dismissed", "escalated")
DEFAULT_REVIEW_STATUS = "pending_review"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return ensure_utc(value).isoformat()


def parse_datetime(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value)
    text = value.strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        return ensure_utc(datetime.fromisoformat(normalized))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return ensure_utc(datetime.strptime(text, fmt))
        except ValueError:
            continue
    raise ValueError(f"Unsupported datetime format: {value!r}")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


@dataclass(frozen=True, slots=True)
class BBox:
    """Axis-aligned bounding box in pixel coordinates."""

    x1: float
    y1: float
    x2: float
    y2: float

    def __post_init__(self) -> None:
        values = (float(self.x1), float(self.y1), float(self.x2), float(self.y2))
        if not all(math.isfinite(v) for v in values):
            raise ValueError("BBox coordinates must be finite numbers")
        x1, y1, x2, y2 = values
        if x1 > x2:
            x1, x2 = x2, x1
        if y1 > y2:
            y1, y2 = y2, y1
        object.__setattr__(self, "x1", x1)
        object.__setattr__(self, "y1", y1)
        object.__setattr__(self, "x2", x2)
        object.__setattr__(self, "y2", y2)

    @property
    def width(self) -> float:
        return self.x2 - self.x1

    @property
    def height(self) -> float:
        return self.y2 - self.y1

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2.0

    @property
    def cy(self) -> float:
        return (self.y1 + self.y2) / 2.0

    @property
    def center(self) -> tuple[float, float]:
        return (self.cx, self.cy)

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.x1, self.y1, self.x2, self.y2)

    def to_list(self) -> list[float]:
        return [self.x1, self.y1, self.x2, self.y2]

    def clip(self, width: float, height: float) -> "BBox":
        x1 = min(max(self.x1, 0.0), float(width))
        y1 = min(max(self.y1, 0.0), float(height))
        x2 = min(max(self.x2, 0.0), float(width))
        y2 = min(max(self.y2, 0.0), float(height))
        return BBox(x1, y1, x2, y2)

    def pad(self, ratio: float, width: float | None = None, height: float | None = None) -> "BBox":
        dx = self.width * ratio
        dy = self.height * ratio
        box = BBox(self.x1 - dx, self.y1 - dy, self.x2 + dx, self.y2 + dy)
        if width is not None and height is not None:
            box = box.clip(width, height)
        return box

    def iou(self, other: "BBox") -> float:
        inter_x1 = max(self.x1, other.x1)
        inter_y1 = max(self.y1, other.y1)
        inter_x2 = min(self.x2, other.x2)
        inter_y2 = min(self.y2, other.y2)
        inter_w = max(0.0, inter_x2 - inter_x1)
        inter_h = max(0.0, inter_y2 - inter_y1)
        inter = inter_w * inter_h
        if inter <= 0.0:
            return 0.0
        union = self.area + other.area - inter
        return inter / union if union > 0.0 else 0.0

    def to_dict(self) -> dict[str, float]:
        return {"x1": self.x1, "y1": self.y1, "x2": self.x2, "y2": self.y2}

    @classmethod
    def from_any(cls, value: Any) -> "BBox":
        if isinstance(value, BBox):
            return value
        if isinstance(value, dict):
            return cls(value["x1"], value["y1"], value["x2"], value["y2"])
        if isinstance(value, (list, tuple)) and len(value) == 4:
            return cls(*value)
        raise TypeError(f"Cannot build BBox from {value!r}")


@dataclass(slots=True)
class Detection:
    bbox: BBox
    confidence: float
    class_id: int = PERSON_CLASS_ID
    label: str = PERSON_LABEL

    def to_dict(self) -> dict[str, Any]:
        return {
            "bbox": self.bbox.to_list(),
            "confidence": round(float(self.confidence), 4),
            "class_id": self.class_id,
            "label": self.label,
        }


@dataclass(slots=True)
class TrackedObject:
    track_id: int
    bbox: BBox
    confidence: float
    class_id: int = PERSON_CLASS_ID
    label: str = PERSON_LABEL
    state: str = "tracked"
    age: int = 0
    hits: int = 1
    frames_since_update: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "bbox": self.bbox.to_list(),
            "confidence": round(float(self.confidence), 4),
            "class_id": self.class_id,
            "label": self.label,
            "state": self.state,
            "age": self.age,
            "hits": self.hits,
        }


@dataclass(slots=True)
class Zone:
    zone_id: str
    store_id: str
    camera_id: str
    name: str
    zone_type: str
    polygon: list[tuple[float, float]]
    color: str = "#2563eb"
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "zone_id": self.zone_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "name": self.name,
            "zone_type": self.zone_type,
            "polygon": [[float(x), float(y)] for x, y in self.polygon],
            "color": self.color,
            "created_at": iso(self.created_at),
            "updated_at": iso(self.updated_at),
        }

    @classmethod
    def from_row(cls, row: Any) -> "Zone":
        import json

        polygon = [(float(p[0]), float(p[1])) for p in json.loads(row["polygon_json"])]
        return cls(
            zone_id=row["zone_id"],
            store_id=row["store_id"],
            camera_id=row["camera_id"],
            name=row["name"],
            zone_type=row["zone_type"],
            polygon=polygon,
            color=row["color"] or "#2563eb",
            created_at=parse_datetime(row["created_at"]) or utcnow(),
            updated_at=parse_datetime(row["updated_at"]) or utcnow(),
        )


@dataclass(slots=True)
class Event:
    event_type: str
    store_id: str
    camera_id: str
    timestamp: datetime
    frame_index: int
    track_id: int | None = None
    zone_id: str | None = None
    bbox: BBox | None = None
    confidence: float | None = None
    run_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: new_id("evt"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "timestamp": iso(self.timestamp),
            "frame_index": self.frame_index,
            "track_id": self.track_id,
            "zone_id": self.zone_id,
            "bbox": self.bbox.to_list() if self.bbox else None,
            "confidence": round(float(self.confidence), 4) if self.confidence is not None else None,
            "run_id": self.run_id,
            "metadata": self.metadata,
        }


@dataclass(slots=True)
class VisitorSession:
    run_id: str
    store_id: str
    camera_id: str
    track_id: int
    label: str
    started_at: datetime
    first_frame: int
    last_seen_at: datetime
    last_frame: int
    hits: int = 0
    avg_confidence: float = 0.0
    ended_at: datetime | None = None
    zones_visited: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "track_id": self.track_id,
            "label": self.label,
            "started_at": iso(self.started_at),
            "ended_at": iso(self.ended_at),
            "first_frame": self.first_frame,
            "last_frame": self.last_frame,
            "hits": self.hits,
            "avg_confidence": round(self.avg_confidence, 4),
            "duration_seconds": round(self.duration_seconds, 3),
            "zones_visited": list(self.zones_visited),
            "metadata": self.metadata,
        }

    @property
    def duration_seconds(self) -> float:
        end = self.ended_at or self.last_seen_at
        return max(0.0, (end - self.started_at).total_seconds())


@dataclass(slots=True)
class EvidenceRecord:
    evidence_id: str
    run_id: str | None
    store_id: str
    camera_id: str
    track_id: int | None
    event_type: str
    timestamp: datetime
    frame_index: int
    image_path: str
    sha256: str
    width: int
    height: int
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "run_id": self.run_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "track_id": self.track_id,
            "event_type": self.event_type,
            "timestamp": iso(self.timestamp),
            "frame_index": self.frame_index,
            "image_path": self.image_path,
            "sha256": self.sha256,
            "width": self.width,
            "height": self.height,
            "metadata": self.metadata,
        }


@dataclass(slots=True)
class PosItem:
    sku: str
    name: str
    quantity: float
    unit_price: float
    line_total: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "name": self.name,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "line_total": self.line_total,
        }


@dataclass(slots=True)
class PosTransaction:
    transaction_id: str
    store_id: str
    timestamp: datetime
    total: float
    items: list[PosItem] = field(default_factory=list)
    subtotal: float = 0.0
    discount: float = 0.0
    tax: float = 0.0
    cashier: str = ""
    register: str = ""
    payment_method: str = ""
    status: str = "completed"
    currency: str = "VND"
    raw_hash: str = ""

    @property
    def items_total(self) -> float:
        return round(sum(item.line_total for item in self.items), 6)

    def to_dict(self) -> dict[str, Any]:
        return {
            "transaction_id": self.transaction_id,
            "store_id": self.store_id,
            "timestamp": iso(self.timestamp),
            "subtotal": self.subtotal,
            "discount": self.discount,
            "tax": self.tax,
            "total": self.total,
            "cashier": self.cashier,
            "register": self.register,
            "payment_method": self.payment_method,
            "status": self.status,
            "currency": self.currency,
            "items": [item.to_dict() for item in self.items],
        }


def pos_transaction_hash(tx: PosTransaction) -> str:
    """Deterministic content hash of a POS transaction (used for webhook idempotency)."""
    payload = {
        "transaction_id": tx.transaction_id,
        "store_id": tx.store_id,
        "timestamp": iso(tx.timestamp),
        "subtotal": round(float(tx.subtotal), 6),
        "discount": round(float(tx.discount), 6),
        "tax": round(float(tx.tax), 6),
        "total": round(float(tx.total), 6),
        "cashier": tx.cashier,
        "register": tx.register,
        "payment_method": tx.payment_method,
        "status": tx.status,
        "currency": tx.currency,
        "items": [
            {
                "sku": item.sku,
                "name": item.name,
                "quantity": round(float(item.quantity), 6),
                "unit_price": round(float(item.unit_price), 6),
                "line_total": round(float(item.line_total), 6),
            }
            for item in tx.items
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(slots=True)
class AuditFinding:
    store_id: str
    rule: str
    severity: str
    message: str
    transaction_id: str | None = None
    run_id: str | None = None
    camera_id: str | None = None
    track_id: int | None = None
    evidence_id: str | None = None
    detected_at: datetime = field(default_factory=utcnow)
    metadata: dict[str, Any] = field(default_factory=dict)
    finding_id: str = field(default_factory=lambda: new_id("find"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "store_id": self.store_id,
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "transaction_id": self.transaction_id,
            "run_id": self.run_id,
            "camera_id": self.camera_id,
            "track_id": self.track_id,
            "evidence_id": self.evidence_id,
            "detected_at": iso(self.detected_at),
            "metadata": self.metadata,
        }


@dataclass(slots=True)
class Alert:
    store_id: str
    rule: str
    severity: str
    message: str
    camera_id: str | None = None
    run_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utcnow)
    status: str = "open"
    alert_id: str = field(default_factory=lambda: new_id("alert"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "run_id": self.run_id,
            "metadata": self.metadata,
            "created_at": iso(self.created_at),
            "status": self.status,
        }


@dataclass(slots=True)
class PipelineResult:
    run_id: str
    store_id: str
    camera_id: str
    source: str
    status: str
    frames_processed: int = 0
    detections: int = 0
    tracks: int = 0
    events: int = 0
    evidence_count: int = 0
    alerts_count: int = 0
    findings_count: int = 0
    started_at: datetime = field(default_factory=utcnow)
    finished_at: datetime | None = None
    errors: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_seconds(self) -> float:
        end = self.finished_at or utcnow()
        return max(0.0, (end - self.started_at).total_seconds())

    @property
    def fps_processed(self) -> float:
        duration = self.duration_seconds
        return self.frames_processed / duration if duration > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "source": self.source,
            "status": self.status,
            "frames_processed": self.frames_processed,
            "detections": self.detections,
            "tracks": self.tracks,
            "events": self.events,
            "evidence_count": self.evidence_count,
            "alerts_count": self.alerts_count,
            "findings_count": self.findings_count,
            "started_at": iso(self.started_at),
            "finished_at": iso(self.finished_at),
            "duration_seconds": round(self.duration_seconds, 4),
            "fps_processed": round(self.fps_processed, 3),
            "errors": list(self.errors),
            "metrics": self.metrics,
        }


@dataclass(slots=True)
class FramePacket:
    frame_index: int
    timestamp: datetime
    frame: Any
    fps: float
    source_timestamp: float | None = None


def time_range(start: datetime, end: datetime, fps: float) -> timedelta:
    return timedelta(seconds=(end - start).total_seconds() / fps if fps > 0 else 0.0)
