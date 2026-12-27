"""Evidence Manager: JPEG snapshots with SHA-256 metadata and retention cleanup."""

from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from store_assistant.config import Settings
from store_assistant.domain import BBox, EvidenceRecord, ensure_utc, iso, new_id, utcnow
from store_assistant.storage.database import Database


class EvidenceError(RuntimeError):
    """Raised when evidence cannot be stored or read safely."""


def _safe_segment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "")).strip("._")
    return cleaned or "unknown"


class EvidenceManager:
    def __init__(
        self,
        db: Database,
        settings: Settings | None = None,
        *,
        root: str | Path | None = None,
        jpeg_quality: int | None = None,
        retention_days: int | None = None,
        max_per_track: int | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or Settings()
        self.root = Path(root if root is not None else self.settings.evidence_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        self.jpeg_quality = int(
            jpeg_quality if jpeg_quality is not None else self.settings.evidence_jpeg_quality
        )
        self.jpeg_quality = max(1, min(100, self.jpeg_quality))
        self.retention_days = int(
            retention_days if retention_days is not None else self.settings.evidence_retention_days
        )
        self.max_per_track = int(
            max_per_track if max_per_track is not None else self.settings.evidence_max_per_track
        )

    def save_snapshot(
        self,
        frame: np.ndarray,
        *,
        store_id: str,
        camera_id: str,
        run_id: str | None = None,
        track_id: int | None = None,
        event_type: str = "snapshot",
        timestamp: datetime | None = None,
        frame_index: int = 0,
        bbox: BBox | None = None,
        metadata: dict[str, Any] | None = None,
        crop_padding: float = 0.15,
    ) -> EvidenceRecord:
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
            raise EvidenceError("Evidence frame must be a BGR HxWx3 numpy array")
        if frame.shape[0] == 0 or frame.shape[1] == 0:
            raise EvidenceError("Evidence frame is empty")
        if frame.dtype != np.uint8:
            frame = np.clip(frame, 0, 255).astype(np.uint8)
        frame_height, frame_width = frame.shape[:2]
        image = frame
        crop_box: list[int] | None = None
        if bbox is not None:
            padded = bbox.pad(crop_padding, frame_width, frame_height)
            x1 = int(math.floor(padded.x1))
            y1 = int(math.floor(padded.y1))
            x2 = int(math.ceil(padded.x2))
            y2 = int(math.ceil(padded.y2))
            x1, x2 = max(0, min(x1, frame_width)), max(0, min(x2, frame_width))
            y1, y2 = max(0, min(y1, frame_height)), max(0, min(y2, frame_height))
            if x2 - x1 >= 1 and y2 - y1 >= 1:
                image = frame[y1:y2, x1:x2]
                crop_box = [x1, y1, x2, y2]
        ok, encoded = cv2.imencode(
            ".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), int(self.jpeg_quality)]
        )
        if not ok:
            raise EvidenceError("Failed to encode evidence snapshot as JPEG")
        data = encoded.tobytes()
        digest = hashlib.sha256(data).hexdigest()
        evidence_id = new_id("ev")
        ts = ensure_utc(timestamp or utcnow())
        relative_dir = Path(_safe_segment(store_id)) / ts.strftime("%Y%m%d")
        absolute_dir = self.root / relative_dir
        absolute_dir.mkdir(parents=True, exist_ok=True)
        relative_path = relative_dir / f"{evidence_id}.jpg"
        absolute_path = self.root / relative_path
        try:
            absolute_path.write_bytes(data)
        except OSError as exc:
            raise EvidenceError(f"Failed to write evidence file: {exc}") from exc
        meta = dict(metadata or {})
        meta["frame_size"] = [int(frame_width), int(frame_height)]
        meta["jpeg_quality"] = self.jpeg_quality
        if bbox is not None:
            meta["bbox"] = bbox.to_list()
        if crop_box is not None:
            meta["crop"] = crop_box
        record = EvidenceRecord(
            evidence_id=evidence_id,
            run_id=run_id,
            store_id=store_id,
            camera_id=camera_id,
            track_id=track_id,
            event_type=event_type,
            timestamp=ts,
            frame_index=int(frame_index),
            image_path=relative_path.as_posix(),
            sha256=digest,
            width=int(image.shape[1]),
            height=int(image.shape[0]),
            metadata=meta,
        )
        self.db.insert_evidence(record)
        return record

    def resolve_path(self, image_path: str) -> Path:
        root = self.root.resolve()
        candidate = (self.root / image_path).resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise EvidenceError("Evidence path escapes evidence root") from exc
        return candidate

    def read_image(self, evidence_id: str) -> tuple[bytes, EvidenceRecord]:
        record = self.db.get_evidence(evidence_id)
        if record is None:
            raise KeyError(evidence_id)
        path = self.resolve_path(record.image_path)
        if not path.is_file():
            raise EvidenceError(f"Evidence file missing on disk: {record.evidence_id}")
        return path.read_bytes(), record

    def count_for_track(
        self,
        run_id: str | None,
        camera_id: str | None,
        track_id: int | None,
        event_type: str | None = None,
    ) -> int:
        return self.db.count_evidence(
            run_id=run_id, camera_id=camera_id, track_id=track_id, event_type=event_type
        )

    def cleanup(self, retention_days: int | None = None, now: datetime | None = None) -> dict[str, Any]:
        days = int(retention_days if retention_days is not None else self.retention_days)
        if days < 0:
            raise ValueError("retention_days must be >= 0")
        reference = ensure_utc(now or utcnow())
        cutoff = reference - timedelta(days=days)
        records = self.db.list_evidence_before(cutoff, limit=50000)
        removed = 0
        bytes_freed = 0
        errors = 0
        for record in records:
            try:
                path = self.resolve_path(record.image_path)
                if path.is_file():
                    bytes_freed += path.stat().st_size
                    path.unlink()
                    self._prune_empty_dirs(path.parent)
            except (EvidenceError, OSError):
                errors += 1
            if self.db.delete_evidence(record.evidence_id):
                removed += 1
        return {
            "removed": removed,
            "bytes_freed": bytes_freed,
            "errors": errors,
            "cutoff": iso(cutoff),
            "retention_days": days,
        }

    def _prune_empty_dirs(self, directory: Path) -> None:
        root = self.root.resolve()
        current = directory.resolve()
        while current != root and current.is_relative_to(root):
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent
