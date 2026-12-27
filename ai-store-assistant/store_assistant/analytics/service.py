"""Aggregated analytics service backed by SQLite."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from store_assistant.config import Settings
from store_assistant.domain import SEVERITY_ORDER, ensure_utc, iso, parse_datetime, utcnow
from store_assistant.pos.audit import extract_checkout_visits
from store_assistant.storage.database import Database

DEFAULT_SEVERITIES = ("info", "low", "medium", "high", "critical")


def _parse(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value)
    try:
        return parse_datetime(str(value))
    except ValueError:
        return None


class AnalyticsService:
    def __init__(self, db: Database, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or Settings()

    def summary(
        self,
        store_id: str,
        *,
        run_id: str | None = None,
        camera_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        window_seconds: float | None = None,
    ) -> dict[str, Any]:
        window = float(
            window_seconds if window_seconds is not None else self.settings.pos_correlation_window_seconds
        )
        tracks = self.db.list_tracks(store_id=store_id, camera_id=camera_id, run_id=run_id, limit=5000)
        if since or until:
            filtered = []
            for track in tracks:
                started = _parse(track.get("started_at"))
                if since and started and started < ensure_utc(since):
                    continue
                if until and started and started > ensure_utc(until):
                    continue
                filtered.append(track)
            tracks = filtered

        events = self.db.list_events(
            store_id=store_id,
            camera_id=camera_id,
            run_id=run_id,
            limit=5000,
            ascending=True,
        )
        if since or until:
            filtered_events = []
            for event in events:
                ts = _parse(event.get("timestamp"))
                if since and ts and ts < ensure_utc(since):
                    continue
                if until and ts and ts > ensure_utc(until):
                    continue
                filtered_events.append(event)
            events = filtered_events

        transactions = self.db.list_pos_transactions(
            store_id=store_id, start=since, end=until, limit=10000
        )
        findings = self.db.list_findings(store_id=store_id, run_id=run_id, limit=5000)
        open_alerts = self.db.list_alerts(store_id=store_id, status="open", limit=2000)
        zones = self.db.list_zones(store_id=store_id, camera_id=camera_id)
        if not zones and camera_id:
            zones = [z for z in self.db.list_zones(store_id=store_id) if z.camera_id == camera_id]

        # ---- visit durations / occupancy
        intervals: list[tuple[datetime, datetime]] = []
        visits_per_hour: dict[str, int] = {}
        total_visit_seconds = 0.0
        for track in tracks:
            started = _parse(track.get("started_at")) or utcnow()
            ended = _parse(track.get("ended_at")) or started
            if ended < started:
                ended = started
            intervals.append((started, started))
            intervals[-1] = (started, ended)
            total_visit_seconds += max(0.0, (ended - started).total_seconds())
            hour = started.strftime("%Y-%m-%d %H:00")
            visits_per_hour[hour] = visits_per_hour.get(hour, 0) + 1
        peak_occupancy = 0
        average_occupancy = 0.0
        if intervals:
            points: list[tuple[datetime, int]] = []
            for started, ended in intervals:
                points.append((started, 1))
                points.append((ended, -1))
            points.sort(key=lambda item: (item[0], item[1]))
            current = 0
            last_time = points[0][0]
            weighted = 0.0
            for ts, delta in points:
                weighted += current * max(0.0, (ts - last_time).total_seconds())
                current += delta
                peak_occupancy = max(peak_occupancy, current)
                last_time = ts
            span = (points[-1][0] - points[0][0]).total_seconds()
            average_occupancy = weighted / span if span > 0 else float(peak_occupancy)
        peak_hour = None
        if visits_per_hour:
            hour_key = max(visits_per_hour, key=lambda k: (visits_per_hour[k], k))
            peak_hour = {"hour": hour_key, "visits": visits_per_hour[hour_key]}

        # ---- zones
        zone_map = {z.zone_id: z for z in zones}
        zone_stats: dict[str, dict[str, Any]] = {}
        for zone in zones:
            zone_stats[zone.zone_id] = {
                "zone_id": zone.zone_id,
                "name": zone.name,
                "zone_type": zone.zone_type,
                "entries": 0,
                "exits": 0,
                "total_dwell_ms": 0.0,
                "visitors": set(),
            }
        for event in events:
            zone_id = event.get("zone_id")
            if not zone_id:
                continue
            stat = zone_stats.get(zone_id)
            if stat is None:
                stat = {
                    "zone_id": zone_id,
                    "name": zone_id,
                    "zone_type": "other",
                    "entries": 0,
                    "exits": 0,
                    "total_dwell_ms": 0.0,
                    "visitors": set(),
                }
                zone_stats[zone_id] = stat
            event_type = event.get("event_type")
            if event_type == "zone_enter":
                stat["entries"] += 1
                if event.get("track_id") is not None:
                    stat["visitors"].add(event["track_id"])
            elif event_type == "zone_exit":
                stat["exits"] += 1
                metadata = event.get("metadata") or {}
                try:
                    stat["total_dwell_ms"] += float(metadata.get("dwell_ms") or 0.0)
                except (TypeError, ValueError):
                    pass
        zones_out = []
        for stat in zone_stats.values():
            exits = int(stat["exits"])
            zones_out.append(
                {
                    "zone_id": stat["zone_id"],
                    "name": stat["name"],
                    "zone_type": stat["zone_type"],
                    "entries": int(stat["entries"]),
                    "exits": exits,
                    "unique_visitors": len(stat["visitors"]),
                    "total_dwell_ms": round(float(stat["total_dwell_ms"]), 2),
                    "avg_dwell_ms": round(float(stat["total_dwell_ms"]) / exits, 2) if exits else 0.0,
                }
            )
        zones_out.sort(key=lambda item: (-item["entries"], item["name"]))
        total_zone_entries = sum(zone["entries"] for zone in zones_out)

        # ---- POS summary
        completed = [tx for tx in transactions if tx.status == "completed"]
        void = [tx for tx in transactions if tx.status == "void"]
        refunded = [tx for tx in transactions if tx.status == "refunded"]
        revenue = sum(float(tx.total) for tx in completed)
        currency = transactions[0].currency if transactions else "VND"
        pos_summary = {
            "transactions": len(transactions),
            "completed": len(completed),
            "void": len(void),
            "refunded": len(refunded),
            "revenue": round(revenue, 2),
            "avg_ticket": round(revenue / len(completed), 2) if completed else 0.0,
            "currency": currency,
        }

        # ---- conversion via checkout zones
        checkout_ids = {z.zone_id for z in zones if z.zone_type == self.settings.checkout_zone_type}
        if checkout_ids:
            visits = extract_checkout_visits(tracks, events, checkout_ids)
            window_delta = timedelta(seconds=window)
            matched_tx: set[str] = set()
            for visit in visits:
                begin = visit["entered_at"] - window_delta
                end = visit["exited_at"] + window_delta
                for tx in completed:
                    if begin <= tx.timestamp <= end:
                        matched_tx.add(tx.transaction_id)
            checkout_visitors = len({v["track_id"] for v in visits})
            conversion_rate = len(matched_tx) / len(tracks) if tracks else 0.0
            conversion = {
                "configured": True,
                "checkout_visitors": checkout_visitors,
                "matched_transactions": len(matched_tx),
                "conversion_rate": round(conversion_rate, 4),
                "window_seconds": window,
            }
        else:
            conversion = {
                "configured": False,
                "checkout_visitors": 0,
                "matched_transactions": 0,
                "conversion_rate": None,
                "window_seconds": window,
            }

        # ---- findings / alerts
        by_severity = {sev: 0 for sev in DEFAULT_SEVERITIES}
        by_rule: dict[str, int] = {}
        for finding in findings:
            severity = finding.get("severity", "info")
            by_severity[severity] = by_severity.get(severity, 0) + 1
            rule = finding.get("rule", "unknown")
            by_rule[rule] = by_rule.get(rule, 0) + 1

        starts = [p[0] for p in intervals]
        ends = [p[1] for p in intervals]
        return {
            "store_id": store_id,
            "camera_id": camera_id,
            "run_id": run_id,
            "generated_at": iso(utcnow()),
            "unique_visitors": len(tracks),
            "total_visits": len(tracks),
            "avg_visit_seconds": round(total_visit_seconds / len(tracks), 3) if tracks else 0.0,
            "total_visit_seconds": round(total_visit_seconds, 3),
            "peak_occupancy": int(peak_occupancy),
            "avg_occupancy": round(average_occupancy, 3),
            "visits_per_hour": dict(sorted(visits_per_hour.items())),
            "peak_hour": peak_hour,
            "zones": zones_out,
            "total_zone_entries": int(total_zone_entries),
            "pos": pos_summary,
            "checkout": conversion,
            "audit": {
                "findings": len(findings),
                "by_severity": by_severity,
                "by_rule": dict(sorted(by_rule.items(), key=lambda kv: (-kv[1], kv[0]))),
            },
            "alerts": {"open": len(open_alerts)},
            "event_count": len(events),
            "events_truncated": self.db.count_events(store_id=store_id, run_id=run_id) > len(events),
            "data_window": {
                "first_visit": iso(min(starts)) if starts else None,
                "last_visit": iso(max(ends)) if ends else None,
            },
            "zones_configured": len(zone_map),
        }
