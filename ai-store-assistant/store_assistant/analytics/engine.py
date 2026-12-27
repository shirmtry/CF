"""Customer analytics engine: turns tracked people into visits and zone events."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from store_assistant.domain import Event, TrackedObject, VisitorSession, Zone, iso
from store_assistant.zones.geometry import zones_for_bbox


class AnalyticsEngine:
    """Stateful per-run analytics.

    Feed `update()` once per video frame with tracks returned by ByteTrack, then
    call `finalize()` once at the end of the run. Events are returned, not stored.
    """

    def __init__(
        self,
        *,
        run_id: str,
        store_id: str,
        camera_id: str,
        zones: Sequence[Zone] = (),
        session_timeout_seconds: float = 5.0,
    ) -> None:
        self.run_id = run_id
        self.store_id = store_id
        self.camera_id = camera_id
        self.zones = list(zones)
        self.zone_by_id = {zone.zone_id: zone for zone in self.zones}
        self.session_timeout_seconds = float(session_timeout_seconds)
        self.sessions: dict[int, VisitorSession] = {}
        self.active_track_ids: set[int] = set()
        self._active_zones: dict[int, set[str]] = {}
        self._zone_entered_at: dict[tuple[int, str], datetime] = {}
        self._conf_sum: dict[int, float] = {}
        self._conf_count: dict[int, int] = {}
        self._last_bbox: dict[int, object] = {}
        self._last_confidence: dict[int, float] = {}

    @property
    def active_sessions(self) -> list[VisitorSession]:
        return [self.sessions[tid] for tid in sorted(self.active_track_ids) if tid in self.sessions]

    def all_sessions(self) -> list[VisitorSession]:
        return [self.sessions[tid] for tid in sorted(self.sessions)]

    def _start_visit(
        self,
        track: TrackedObject,
        frame_index: int,
        timestamp: datetime,
        events: list[Event],
        *,
        resumed: bool = False,
    ) -> VisitorSession:
        session = VisitorSession(
            run_id=self.run_id,
            store_id=self.store_id,
            camera_id=self.camera_id,
            track_id=track.track_id,
            label=track.label,
            started_at=timestamp,
            first_frame=frame_index,
            last_seen_at=timestamp,
            last_frame=frame_index,
            hits=0,
            avg_confidence=0.0,
            metadata={"resumed": resumed} if resumed else {},
        )
        self.sessions[track.track_id] = session
        self._conf_sum[track.track_id] = 0.0
        self._conf_count[track.track_id] = 0
        self._active_zones[track.track_id] = set()
        events.append(
            Event(
                event_type="visit_start",
                store_id=self.store_id,
                camera_id=self.camera_id,
                timestamp=timestamp,
                frame_index=frame_index,
                track_id=track.track_id,
                bbox=track.bbox,
                confidence=track.confidence,
                run_id=self.run_id,
                metadata={"label": track.label, "resumed": resumed, "started_at": iso(timestamp)},
            )
        )
        return session

    def _close_zone(
        self,
        session: VisitorSession,
        zone_id: str,
        end_time: datetime,
        frame_index: int,
        events: list[Event],
    ) -> None:
        zone = self.zone_by_id.get(zone_id)
        entered = self._zone_entered_at.get((session.track_id, zone_id))
        if entered is None:
            return
        dwell_ms = max(0.0, (end_time - entered).total_seconds() * 1000.0)
        active = self._active_zones.get(session.track_id, set())
        active.discard(zone_id)
        self._zone_entered_at.pop((session.track_id, zone_id), None)
        dwell_map = session.metadata.setdefault("zone_dwell_ms", {})
        dwell_map[zone_id] = round(float(dwell_map.get(zone_id, 0.0)) + dwell_ms, 2)
        events.append(
            Event(
                event_type="zone_exit",
                store_id=self.store_id,
                camera_id=self.camera_id,
                timestamp=end_time,
                frame_index=frame_index,
                track_id=session.track_id,
                zone_id=zone_id,
                bbox=self._last_bbox.get(session.track_id),  # type: ignore[arg-type]
                confidence=self._last_confidence.get(session.track_id),
                run_id=self.run_id,
                metadata={
                    "zone_name": zone.name if zone else zone_id,
                    "zone_type": zone.zone_type if zone else "other",
                    "entered_at": iso(entered),
                    "exited_at": iso(end_time),
                    "dwell_ms": round(dwell_ms, 2),
                },
            )
        )

    def _end_visit(
        self,
        session: VisitorSession,
        end_time: datetime,
        frame_index: int,
        events: list[Event],
    ) -> None:
        for zone_id in sorted(self._active_zones.get(session.track_id, set())):
            self._close_zone(session, zone_id, end_time, frame_index, events)
        session.ended_at = end_time
        duration = max(0.0, (end_time - session.started_at).total_seconds())
        events.append(
            Event(
                event_type="visit_end",
                store_id=self.store_id,
                camera_id=self.camera_id,
                timestamp=end_time,
                frame_index=frame_index,
                track_id=session.track_id,
                bbox=self._last_bbox.get(session.track_id),  # type: ignore[arg-type]
                confidence=self._last_confidence.get(session.track_id),
                run_id=self.run_id,
                metadata={
                    "duration_seconds": round(duration, 3),
                    "hits": session.hits,
                    "zones_visited": list(session.zones_visited),
                },
            )
        )
        self.active_track_ids.discard(session.track_id)

    def update(
        self,
        tracks: Sequence[TrackedObject],
        frame_index: int,
        timestamp: datetime,
        frame_width: int,
        frame_height: int,
    ) -> list[Event]:
        if frame_width <= 0 or frame_height <= 0:
            raise ValueError("frame dimensions must be positive")
        events: list[Event] = []
        seen: set[int] = set()
        for track in sorted(tracks, key=lambda t: t.track_id):
            tid = track.track_id
            seen.add(tid)
            session = self.sessions.get(tid)
            if session is None:
                session = self._start_visit(track, frame_index, timestamp, events)
            else:
                if session.ended_at is not None:
                    session.ended_at = None
                    session.metadata["resumed"] = True
                    events.append(
                        Event(
                            event_type="visit_start",
                            store_id=self.store_id,
                            camera_id=self.camera_id,
                            timestamp=timestamp,
                            frame_index=frame_index,
                            track_id=tid,
                            bbox=track.bbox,
                            confidence=track.confidence,
                            run_id=self.run_id,
                            metadata={"label": track.label, "resumed": True},
                        )
                    )
                session.last_seen_at = timestamp
                session.last_frame = frame_index
            session.hits += 1
            self._conf_sum[tid] = self._conf_sum.get(tid, 0.0) + float(track.confidence)
            self._conf_count[tid] = self._conf_count.get(tid, 0) + 1
            session.avg_confidence = self._conf_sum[tid] / self._conf_count[tid]
            self._last_bbox[tid] = track.bbox
            self._last_confidence[tid] = float(track.confidence)
            self.active_track_ids.add(tid)

            current_zones = zones_for_bbox(self.zones, track.bbox, frame_width, frame_height)
            current_ids = {zone.zone_id for zone in current_zones}
            active = self._active_zones.setdefault(tid, set())
            for zone in sorted(current_zones, key=lambda z: z.zone_id):
                if zone.zone_id not in active:
                    active.add(zone.zone_id)
                    self._zone_entered_at[(tid, zone.zone_id)] = timestamp
                    if zone.zone_id not in session.zones_visited:
                        session.zones_visited.append(zone.zone_id)
                    events.append(
                        Event(
                            event_type="zone_enter",
                            store_id=self.store_id,
                            camera_id=self.camera_id,
                            timestamp=timestamp,
                            frame_index=frame_index,
                            track_id=tid,
                            zone_id=zone.zone_id,
                            bbox=track.bbox,
                            confidence=track.confidence,
                            run_id=self.run_id,
                            metadata={
                                "zone_name": zone.name,
                                "zone_type": zone.zone_type,
                                "entered_at": iso(timestamp),
                            },
                        )
                    )
            for zone_id in sorted(active - current_ids):
                self._close_zone(session, zone_id, timestamp, frame_index, events)

        # Close sessions that were not seen for longer than the timeout.
        if self.session_timeout_seconds > 0:
            for tid in list(self.active_track_ids):
                if tid in seen:
                    continue
                session = self.sessions.get(tid)
                if session is None:
                    self.active_track_ids.discard(tid)
                    continue
                gap = (timestamp - session.last_seen_at).total_seconds()
                if gap > self.session_timeout_seconds:
                    self._end_visit(session, session.last_seen_at, session.last_frame, events)
        return events

    def finalize(self) -> list[Event]:
        events: list[Event] = []
        for tid in sorted(list(self.active_track_ids)):
            session = self.sessions.get(tid)
            if session is None:
                self.active_track_ids.discard(tid)
                continue
            self._end_visit(session, session.last_seen_at, session.last_frame, events)
        return events

    def summary(self) -> dict[str, object]:
        sessions = self.all_sessions()
        completed = [s for s in sessions if s.ended_at is not None]
        total_seconds = sum(s.duration_seconds for s in completed)
        zone_entries = 0
        for s in sessions:
            zone_entries += int(s.metadata.get("_zone_entries", 0))
        return {
            "unique_visitors": len(sessions),
            "completed_visits": len(completed),
            "avg_visit_seconds": round(total_seconds / len(completed), 3) if completed else 0.0,
            "active_visits": len(self.active_track_ids),
            "zones_configured": len(self.zones),
        }
