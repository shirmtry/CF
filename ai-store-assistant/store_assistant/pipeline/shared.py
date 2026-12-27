"""Shared vision pipeline: frame source -> YOLO -> ByteTrack -> analytics -> DB/evidence/alerts."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from store_assistant.alerts.notifier import AlertDispatcher
from store_assistant.analytics.engine import AnalyticsEngine
from store_assistant.cameras import redact_uri, validate_camera_uri
from store_assistant.config import Settings
from store_assistant.detection.base import BaseDetector
from store_assistant.domain import Alert, AuditFinding, Event, PipelineResult, TrackedObject, iso, new_id, utcnow
from store_assistant.evidence.manager import EvidenceError, EvidenceManager
from store_assistant.ingestion.frame_source import FrameSource, OpenCVFrameSource, QueuedFrameSource
from store_assistant.logging_setup import sanitize_text
from store_assistant.pos.audit import PosAuditor
from store_assistant.pos.service import PosService
from store_assistant.statuses import source_data_mode
from store_assistant.storage.database import Database
from store_assistant.tracking.byte_track import ByteTrack

TrackerFactory = Callable[[float], ByteTrack]


class SharedPipeline:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        detector: BaseDetector,
        *,
        evidence: EvidenceManager | None = None,
        dispatcher: AlertDispatcher | None = None,
        tracker_factory: TrackerFactory | None = None,
        auditor: PosAuditor | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.detector = detector
        self.evidence = evidence or EvidenceManager(db, settings)
        self.dispatcher = dispatcher or AlertDispatcher()
        self._tracker_factory = tracker_factory or self._default_tracker
        self.auditor = auditor or PosAuditor(settings)
        self._last_crowd_alert_at: datetime | None = None
        self.record_frame_timings = False
        self._data_mode = "RECORDED"

    def _default_tracker(self, fps: float) -> ByteTrack:
        return ByteTrack(
            track_thresh=self.settings.tracker_track_thresh,
            low_thresh=self.settings.tracker_low_thresh,
            match_thresh=self.settings.tracker_match_thresh,
            second_match_thresh=self.settings.tracker_second_match_thresh,
            track_buffer=self.settings.tracker_buffer,
            min_box_area=self.settings.tracker_min_box_area,
            frame_rate=fps or self.settings.default_fps,
        )

    # ------------------------------------------------------------------ evidence
    def _maybe_attach_evidence(
        self,
        event: Event,
        frame: Any,
        *,
        store_id: str,
        camera_id: str,
        run_id: str,
        counts: dict[int, int],
        evidence_by_track: dict[int, str],
        errors: list[str],
    ) -> None:
        if event.track_id is None or event.bbox is None:
            return
        zone_type = event.metadata.get("zone_type")
        eligible = event.event_type == "visit_start" or (
            event.event_type == "zone_enter" and zone_type in {"checkout", "restricted"}
        )
        if not eligible:
            return
        track_id = event.track_id
        if counts.get(track_id, 0) >= self.evidence.max_per_track:
            return
        try:
            record = self.evidence.save_snapshot(
                frame,
                store_id=store_id,
                camera_id=camera_id,
                run_id=run_id,
                track_id=track_id,
                event_type=event.event_type,
                timestamp=event.timestamp,
                frame_index=event.frame_index,
                bbox=event.bbox,
                metadata={
                    "zone_id": event.zone_id,
                    "zone_type": zone_type,
                    "event_id": event.event_id,
                    "data_mode": self._data_mode,
                },
            )
        except EvidenceError as exc:
            errors.append(sanitize_text(f"EvidenceError: {exc}"))
            return
        counts[track_id] = counts.get(track_id, 0) + 1
        evidence_by_track[track_id] = record.evidence_id
        event.metadata["evidence_id"] = record.evidence_id
        event.metadata["evidence_event_type"] = event.event_type

    # -------------------------------------------------------------------- alerts
    def _emit_alert(self, alert: Alert, result: PipelineResult, alert_counts: Counter[str]) -> None:
        existing = self.db.get_alert(alert.alert_id)
        self.db.insert_alert(alert)
        result.alerts_count += 1
        alert_counts[alert.rule] += 1
        if existing is None and self.dispatcher.notifiers:
            self.dispatcher.dispatch(alert)

    def _handle_alerts(
        self,
        events: list[Event],
        tracks: list[TrackedObject],
        *,
        store_id: str,
        camera_id: str,
        run_id: str,
        frame_timestamp: datetime,
        result: PipelineResult,
        alert_counts: Counter[str],
        seen_keys: set[tuple[Any, ...]],
    ) -> None:
        restricted_type = self.settings.restricted_zone_type
        for event in events:
            if event.event_type != "zone_enter" or event.track_id is None:
                continue
            if event.metadata.get("zone_type") != restricted_type:
                continue
            key = ("restricted", event.track_id, event.zone_id)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            alert = Alert(
                store_id=store_id,
                camera_id=camera_id,
                run_id=run_id,
                rule="restricted_zone_intrusion",
                severity="high",
                message=(
                    f"Track {event.track_id} entered restricted zone "
                    f"'{event.metadata.get('zone_name', event.zone_id)}'"
                ),
                metadata={
                    "zone_id": event.zone_id,
                    "zone_name": event.metadata.get("zone_name"),
                    "track_id": event.track_id,
                    "frame_index": event.frame_index,
                    "event_timestamp": iso(event.timestamp),
                    "evidence_id": event.metadata.get("evidence_id"),
                },
            )
            self._emit_alert(alert, result, alert_counts)

        threshold = int(self.settings.crowd_threshold)
        if threshold > 0 and len(tracks) > threshold:
            timestamp = frame_timestamp
            allow = True
            if self._last_crowd_alert_at is not None:
                if (timestamp - self._last_crowd_alert_at).total_seconds() < 30.0:
                    allow = False
            if allow:
                self._last_crowd_alert_at = timestamp
                alert = Alert(
                    store_id=store_id,
                    camera_id=camera_id,
                    run_id=run_id,
                    rule="crowd_threshold_exceeded",
                    severity="medium",
                    message=f"Occupancy {len(tracks)} exceeds configured threshold {threshold}",
                    metadata={"occupancy": len(tracks), "threshold": threshold},
                )
                self._emit_alert(alert, result, alert_counts)

    # ----------------------------------------------------------------- run source
    def run_source(
        self,
        source: FrameSource,
        store_id: str,
        camera_id: str,
        *,
        max_frames: int | None = None,
        auto_pos_audit: bool = False,
        pos_audit_window_seconds: float | None = None,
        source_label: str | None = None,
    ) -> PipelineResult:
        if not store_id or not store_id.strip():
            raise ValueError("store_id is required")
        if not camera_id or not camera_id.strip():
            raise ValueError("camera_id is required")
        self.settings.ensure_dirs()
        self.db.ensure_camera(camera_id, store_id)
        zones = self.db.list_zones(store_id=store_id, camera_id=camera_id)
        run_id = new_id("run")
        source_label_value = source_label or getattr(source, "source_name", "source")
        if "://" in source_label_value:
            source_label_value = redact_uri(source_label_value)
        self._data_mode = source_data_mode(source_label_value)
        result = PipelineResult(
            run_id=run_id,
            store_id=store_id,
            camera_id=camera_id,
            source=source_label_value,
            status="running",
            started_at=utcnow(),
        )
        self.db.upsert_run(result)

        analytics: AnalyticsEngine | None = None
        opened = False
        evidence_counts: dict[int, int] = {}
        evidence_by_track: dict[int, str] = {}
        alert_counts: Counter[str] = Counter()
        event_counts: Counter[str] = Counter()
        seen_alert_keys: set[tuple[Any, ...]] = set()
        detect_ms_total = 0.0
        track_ms_total = 0.0
        analytics_ms_total = 0.0
        frame_ms_total = 0.0
        frame_timings: list[float] = []
        self._last_crowd_alert_at = None

        try:
            source.open()
            opened = True
            fps = float(source.fps or self.settings.default_fps)
            tracker = self._tracker_factory(fps)
            analytics = AnalyticsEngine(
                run_id=run_id,
                store_id=store_id,
                camera_id=camera_id,
                zones=zones,
                session_timeout_seconds=self.settings.session_timeout_seconds,
            )
            while True:
                if max_frames is not None and result.frames_processed >= max_frames:
                    break
                frame_start = time.perf_counter()
                packet = source.read()
                if packet is None:
                    break
                frame = packet.frame
                frame_height, frame_width = frame.shape[:2]
                detect_start = time.perf_counter()
                detections = self.detector.detect(frame)
                detect_end = time.perf_counter()
                tracks = tracker.update(detections, frame_rate=packet.fps or fps)
                track_end = time.perf_counter()
                events = analytics.update(
                    tracks,
                    packet.frame_index,
                    packet.timestamp,
                    frame_width,
                    frame_height,
                )
                analytics_end = time.perf_counter()
                for event in events:
                    self._maybe_attach_evidence(
                        event,
                        frame,
                        store_id=store_id,
                        camera_id=camera_id,
                        run_id=run_id,
                        counts=evidence_counts,
                        evidence_by_track=evidence_by_track,
                        errors=result.errors,
                    )
                    event_counts[event.event_type] += 1
                self._handle_alerts(
                    events,
                    tracks,
                    store_id=store_id,
                    camera_id=camera_id,
                    run_id=run_id,
                    frame_timestamp=packet.timestamp,
                    result=result,
                    alert_counts=alert_counts,
                    seen_keys=seen_alert_keys,
                )
                result.events += self.db.insert_events(events)
                result.detections += len(detections)
                result.frames_processed += 1
                result.evidence_count = sum(evidence_counts.values())
                detect_ms_total += (detect_end - detect_start) * 1000.0
                track_ms_total += (track_end - detect_end) * 1000.0
                analytics_ms_total += (analytics_end - track_end) * 1000.0
                frame_ms = (analytics_end - frame_start) * 1000.0
                frame_ms_total += frame_ms
                if self.record_frame_timings:
                    frame_timings.append(frame_ms)
                if result.frames_processed % 50 == 0:
                    self.db.upsert_run(result)
        except Exception as exc:
            result.errors.append(sanitize_text(f"{type(exc).__name__}: {exc}"))
            result.status = "failed"
        finally:
            if analytics is not None:
                try:
                    final_events = analytics.finalize()
                    for event in final_events:
                        event_counts[event.event_type] += 1
                    result.events += self.db.insert_events(final_events)
                    sessions = analytics.all_sessions()
                    self.db.upsert_tracks(sessions)
                    result.tracks = len(sessions)
                    result.metrics.update(analytics.summary())
                except Exception as exc:
                    result.errors.append(sanitize_text(f"FinalizeError: {type(exc).__name__}: {exc}"))
                    if result.status == "running":
                        result.status = "failed"
            if opened:
                try:
                    source.close()
                except Exception as exc:
                    result.errors.append(sanitize_text(f"CloseError: {type(exc).__name__}: {exc}"))
            ingestion_stats = None
            stats_fn = getattr(source, "stats_dict", None)
            if callable(stats_fn):
                try:
                    ingestion_stats = stats_fn()
                except Exception:
                    ingestion_stats = None
            if ingestion_stats is not None:
                result.metrics["ingestion"] = ingestion_stats
            result.metrics["data_mode"] = self._data_mode
            result.finished_at = utcnow()
            if result.status == "running":
                result.status = "completed"
            frames = result.frames_processed
            result.metrics.update(
                {
                    "fps_processed": round(result.fps_processed, 3),
                    "duration_seconds": round(result.duration_seconds, 4),
                    "avg_frame_ms": round(frame_ms_total / frames, 3) if frames else 0.0,
                    "detect_ms_total": round(detect_ms_total, 3),
                    "track_ms_total": round(track_ms_total, 3),
                    "analytics_ms_total": round(analytics_ms_total, 3),
                    "evidence_count": result.evidence_count,
                    "alerts_by_rule": dict(alert_counts),
                    "events_by_type": dict(event_counts),
                    "tracker": "bytetrack",
                    "detector": self.detector.name,
                    "evidence_max_per_track": self.evidence.max_per_track,
                    "zones_configured": len(zones),
                }
            )
            if frame_timings:
                ordered = sorted(frame_timings)
                def _pct(p: float) -> float:
                    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * p))))
                    return round(ordered[index], 3)

                result.metrics.update(
                    {
                        "frame_ms_p50": _pct(0.50),
                        "frame_ms_p95": _pct(0.95),
                        "frame_ms_max": round(ordered[-1], 3),
                    }
                )
            self.db.upsert_run(result)

        if auto_pos_audit and result.status != "failed":
            findings = self.audit_pos(
                store_id,
                camera_id,
                run_id=result.run_id,
                window_seconds=pos_audit_window_seconds,
            )
            result.findings_count = len(findings)
            self.db.upsert_run(result)
        return result

    def run_video(
        self,
        video_path: str | Path,
        store_id: str,
        camera_id: str,
        *,
        start_time: datetime | None = None,
        max_frames: int | None = None,
        fps_override: float | None = None,
        auto_pos_audit: bool = False,
        pos_audit_window_seconds: float | None = None,
    ) -> PipelineResult:
        path = Path(video_path)
        if not path.exists():
            raise FileNotFoundError(f"Video file not found: {path}")
        source = OpenCVFrameSource(
            str(path),
            fps_override=fps_override,
            start_time=start_time or utcnow(),
            max_frames=max_frames,
            reconnect_attempts=0,
        )
        return self.run_source(
            source,
            store_id,
            camera_id,
            max_frames=max_frames,
            auto_pos_audit=auto_pos_audit,
            pos_audit_window_seconds=pos_audit_window_seconds,
            source_label=str(path),
        )

    def run_camera(
        self,
        source_uri: str | int,
        store_id: str,
        camera_id: str,
        *,
        allow_live: bool = False,
        max_frames: int | None = None,
        auto_pos_audit: bool = False,
        pos_audit_window_seconds: float | None = None,
        queue_size: int | None = None,
    ) -> PipelineResult:
        """Run the pipeline on a live camera/RTSP source.

        A live connection is only attempted when ``allow_live=True`` is passed
        explicitly. The source URI is validated first and credentials are
        redacted from the stored source label and error messages.
        """
        uri_text = str(source_uri)
        valid, reason = validate_camera_uri(uri_text)
        if not valid:
            raise ValueError(f"Invalid camera source: {reason}")
        if allow_live is not True:
            raise PermissionError("Live camera connection requires explicit allow_live=True")
        source_value: int | str = int(uri_text) if uri_text.strip().isdigit() else uri_text
        inner = OpenCVFrameSource(
            source_value,
            reconnect_attempts=self.settings.camera_reconnect_attempts,
            reconnect_base_delay=self.settings.camera_reconnect_base_delay,
            reconnect_max_delay=self.settings.camera_reconnect_max_delay,
            open_timeout_seconds=self.settings.camera_open_timeout_seconds,
            read_timeout_seconds=self.settings.camera_read_timeout_seconds,
            max_consecutive_failures=self.settings.camera_max_consecutive_failures,
        )
        queued = QueuedFrameSource(
            inner,
            maxsize=int(queue_size or self.settings.camera_queue_size),
            drop_oldest=True,
            read_timeout=max(float(self.settings.camera_read_timeout_seconds), 1.0),
        )
        return self.run_source(
            queued,
            store_id,
            camera_id,
            max_frames=max_frames,
            auto_pos_audit=auto_pos_audit,
            pos_audit_window_seconds=pos_audit_window_seconds,
            source_label=redact_uri(uri_text),
        )

    def audit_pos(
        self,
        store_id: str,
        camera_id: str | None,
        *,
        run_id: str | None = None,
        window_seconds: float | None = None,
        dispatcher: AlertDispatcher | None = None,
        dispatch_alerts: bool = True,
    ) -> list[AuditFinding]:
        service = PosService(self.db, self.settings, auditor=self.auditor)
        return service.audit_store(
            store_id,
            run_id=run_id,
            camera_id=camera_id,
            window_seconds=window_seconds,
            dispatcher=dispatcher if dispatcher is not None else self.dispatcher,
            dispatch_alerts=dispatch_alerts,
        )
