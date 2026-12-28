"""SQLite persistence layer (stdlib sqlite3, WAL, repository methods)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from store_assistant.domain import (
    SEVERITY_ORDER,
    Alert,
    AuditFinding,
    Event,
    EvidenceRecord,
    PipelineResult,
    PosItem,
    PosTransaction,
    VisitorSession,
    Zone,
    ensure_utc,
    iso,
    new_id,
    pos_transaction_hash,
    utcnow,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stores (
    store_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    address TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cameras (
    camera_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    source_uri TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS zones (
    zone_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id) ON DELETE CASCADE,
    camera_id TEXT NOT NULL REFERENCES cameras(camera_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    zone_type TEXT NOT NULL,
    polygon_json TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '#2563eb',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL,
    camera_id TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    frames_processed INTEGER NOT NULL DEFAULT 0,
    detections INTEGER NOT NULL DEFAULT 0,
    tracks INTEGER NOT NULL DEFAULT 0,
    events INTEGER NOT NULL DEFAULT 0,
    evidence_count INTEGER NOT NULL DEFAULT 0,
    alerts_count INTEGER NOT NULL DEFAULT 0,
    findings_count INTEGER NOT NULL DEFAULT 0,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    errors_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS visitor_tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    store_id TEXT NOT NULL,
    camera_id TEXT NOT NULL,
    track_id INTEGER NOT NULL,
    label TEXT NOT NULL DEFAULT 'person',
    started_at TEXT NOT NULL,
    ended_at TEXT,
    first_frame INTEGER NOT NULL,
    last_frame INTEGER NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0,
    avg_confidence REAL NOT NULL DEFAULT 0,
    zones_json TEXT NOT NULL DEFAULT '[]',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(run_id, camera_id, track_id)
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE NOT NULL,
    run_id TEXT,
    store_id TEXT NOT NULL,
    camera_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    frame_index INTEGER NOT NULL,
    track_id INTEGER,
    zone_id TEXT,
    bbox_json TEXT,
    confidence REAL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evidence_id TEXT UNIQUE NOT NULL,
    run_id TEXT,
    store_id TEXT NOT NULL,
    camera_id TEXT NOT NULL,
    track_id INTEGER,
    event_type TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    frame_index INTEGER NOT NULL,
    image_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS pos_transactions (
    store_id TEXT NOT NULL,
    transaction_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    cashier TEXT NOT NULL DEFAULT '',
    register TEXT NOT NULL DEFAULT '',
    payment_method TEXT NOT NULL DEFAULT '',
    subtotal REAL NOT NULL DEFAULT 0,
    discount REAL NOT NULL DEFAULT 0,
    tax REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'completed',
    currency TEXT NOT NULL DEFAULT 'VND',
    raw_hash TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (store_id, transaction_id)
);

CREATE TABLE IF NOT EXISTS pos_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    store_id TEXT NOT NULL,
    transaction_id TEXT NOT NULL,
    sku TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    quantity REAL NOT NULL DEFAULT 0,
    unit_price REAL NOT NULL DEFAULT 0,
    line_total REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (store_id, transaction_id)
        REFERENCES pos_transactions(store_id, transaction_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    finding_id TEXT UNIQUE NOT NULL,
    store_id TEXT NOT NULL,
    rule TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    transaction_id TEXT,
    run_id TEXT,
    camera_id TEXT,
    track_id INTEGER,
    evidence_id TEXT,
    detected_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    review_status TEXT NOT NULL DEFAULT 'pending_review',
    reviewed_at TEXT,
    reviewed_by TEXT,
    review_note TEXT
);

CREATE TABLE IF NOT EXISTS finding_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    finding_id TEXT NOT NULL,
    status TEXT NOT NULL,
    reviewer TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (finding_id) REFERENCES audit_findings(finding_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id TEXT UNIQUE NOT NULL,
    store_id TEXT NOT NULL,
    camera_id TEXT,
    run_id TEXT,
    rule TEXT NOT NULL,
    severity TEXT NOT NULL,
    message TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    acknowledged_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_store_time ON events(store_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id);
CREATE INDEX IF NOT EXISTS idx_events_track ON events(track_id);
CREATE INDEX IF NOT EXISTS idx_tracks_run ON visitor_tracks(run_id);
CREATE INDEX IF NOT EXISTS idx_tracks_store ON visitor_tracks(store_id, started_at);
CREATE INDEX IF NOT EXISTS idx_evidence_store_time ON evidence(store_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_findings_store ON audit_findings(store_id, detected_at);
CREATE INDEX IF NOT EXISTS idx_finding_reviews_finding ON finding_reviews(finding_id, created_at);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status, created_at);
CREATE INDEX IF NOT EXISTS idx_pos_store_time ON pos_transactions(store_id, timestamp);

CREATE TABLE IF NOT EXISTS pipeline_jobs (
    job_id TEXT PRIMARY KEY,
    store_id TEXT NOT NULL,
    camera_id TEXT NOT NULL,
    video_path TEXT NOT NULL,
    status TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    run_id TEXT,
    result_json TEXT,
    error TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status ON pipeline_jobs(status, created_at);

CREATE TABLE IF NOT EXISTS pos_webhook_receipts (
    idempotency_key TEXT PRIMARY KEY,
    body_sha256 TEXT NOT NULL,
    store_id TEXT NOT NULL,
    received_at TEXT NOT NULL,
    response_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pos_webhook_received ON pos_webhook_receipts(received_at);
"""

SCHEMA_VERSION = 4
# Additive migrations for databases created by earlier checkpoints. Each entry
# is (table, column, SQL column definition) and is applied idempotently.
COLUMN_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("pipeline_runs", "metrics_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("pipeline_runs", "errors_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("visitor_tracks", "metadata_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("events", "metadata_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("evidence", "metadata_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("audit_findings", "review_status", "TEXT NOT NULL DEFAULT 'pending_review'"),
    ("audit_findings", "reviewed_at", "TEXT"),
    ("audit_findings", "reviewed_by", "TEXT"),
    ("audit_findings", "review_note", "TEXT"),
    ("pipeline_jobs", "options_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("pipeline_jobs", "started_at", "TEXT"),
    ("pipeline_jobs", "finished_at", "TEXT"),
    ("pipeline_jobs", "run_id", "TEXT"),
    ("pipeline_jobs", "result_json", "TEXT"),
    ("pipeline_jobs", "error", "TEXT"),
)


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA temp_store = MEMORY")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _migrate_columns(conn: sqlite3.Connection) -> list[str]:
        applied: list[str] = []
        for table, column, ddl in COLUMN_MIGRATIONS:
            existing = {
                row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
            }
            if not existing:
                continue
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
                applied.append(f"{table}.{column}")
        return applied

    def init_schema(self) -> None:
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA_SQL)
            row = conn.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
            if row is not None:
                try:
                    existing_version = int(str(row["value"]))
                except (TypeError, ValueError):
                    existing_version = 0
                if existing_version > SCHEMA_VERSION:
                    raise RuntimeError(
                        f"Database schema version {existing_version} is newer than supported "
                        f"version {SCHEMA_VERSION}"
                    )
            self._migrate_columns(conn)
            conn.execute(
                "INSERT INTO schema_meta(key, value) VALUES('schema_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(SCHEMA_VERSION),),
            )

    # ------------------------------------------------------------------ stores/cameras
    def upsert_store(
        self,
        store_id: str,
        name: str | None = None,
        address: str = "",
        timezone_name: str = "Asia/Ho_Chi_Minh",
    ) -> dict[str, Any]:
        if not store_id or not store_id.strip():
            raise ValueError("store_id must not be empty")
        store_id = store_id.strip()
        now = iso(utcnow())
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO stores(store_id, name, address, timezone, created_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(store_id) DO UPDATE SET "
                "name = COALESCE(?, stores.name), "
                "address = CASE WHEN excluded.address != '' THEN excluded.address ELSE stores.address END, "
                "timezone = excluded.timezone",
                (store_id, name or store_id, address, timezone_name, now, name),
            )
            row = conn.execute("SELECT * FROM stores WHERE store_id=?", (store_id,)).fetchone()
            return dict(row)

    def ensure_store(self, store_id: str, name: str | None = None) -> dict[str, Any]:
        if not store_id or not store_id.strip():
            raise ValueError("store_id must not be empty")
        store_id = store_id.strip()
        with self.connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO stores(store_id, name, address, timezone, created_at) VALUES(?,?,?,?,?)",
                (store_id, name or store_id, "", "Asia/Ho_Chi_Minh", iso(utcnow())),
            )
            row = conn.execute("SELECT * FROM stores WHERE store_id=?", (store_id,)).fetchone()
            return dict(row)

    def get_store(self, store_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM stores WHERE store_id=?", (store_id,)).fetchone()
            return dict(row) if row else None

    def list_stores(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM stores ORDER BY store_id").fetchall()
            return [dict(r) for r in rows]

    def upsert_camera(
        self,
        camera_id: str,
        store_id: str,
        name: str | None = None,
        source_uri: str = "",
        location: str = "",
    ) -> dict[str, Any]:
        if not camera_id or not camera_id.strip():
            raise ValueError("camera_id must not be empty")
        camera_id = camera_id.strip()
        self.ensure_store(store_id)
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO cameras(camera_id, store_id, name, source_uri, location, created_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(camera_id) DO UPDATE SET "
                "store_id = excluded.store_id, "
                "name = COALESCE(excluded.name, cameras.name), "
                "source_uri = CASE WHEN excluded.source_uri != '' THEN excluded.source_uri ELSE cameras.source_uri END, "
                "location = CASE WHEN excluded.location != '' THEN excluded.location ELSE cameras.location END",
                (camera_id, store_id, name or camera_id, source_uri, location, iso(utcnow())),
            )
            row = conn.execute("SELECT * FROM cameras WHERE camera_id=?", (camera_id,)).fetchone()
            return dict(row)

    def ensure_camera(self, camera_id: str, store_id: str, name: str | None = None) -> dict[str, Any]:
        self.ensure_store(store_id)
        with self.connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO cameras(camera_id, store_id, name, source_uri, location, created_at) "
                "VALUES(?,?,?,?,?,?)",
                (camera_id, store_id, name or camera_id, "", "", iso(utcnow())),
            )
            row = conn.execute("SELECT * FROM cameras WHERE camera_id=?", (camera_id,)).fetchone()
            return dict(row)

    def get_camera(self, camera_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM cameras WHERE camera_id=?", (camera_id,)).fetchone()
            return dict(row) if row else None

    def list_cameras(self, store_id: str | None = None) -> list[dict[str, Any]]:
        with self.connection() as conn:
            if store_id:
                rows = conn.execute(
                    "SELECT * FROM cameras WHERE store_id=? ORDER BY camera_id", (store_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM cameras ORDER BY store_id, camera_id").fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------------ zones
    def upsert_zone(self, zone: Zone) -> Zone:
        self.ensure_store(zone.store_id)
        self.ensure_camera(zone.camera_id, zone.store_id)
        now = utcnow()
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO zones(zone_id, store_id, camera_id, name, zone_type, polygon_json, color, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(zone_id) DO UPDATE SET store_id=excluded.store_id, camera_id=excluded.camera_id, "
                "name=excluded.name, zone_type=excluded.zone_type, polygon_json=excluded.polygon_json, "
                "color=excluded.color, updated_at=excluded.updated_at",
                (
                    zone.zone_id,
                    zone.store_id,
                    zone.camera_id,
                    zone.name,
                    zone.zone_type,
                    _dumps([[float(x), float(y)] for x, y in zone.polygon]),
                    zone.color,
                    iso(zone.created_at or now),
                    iso(now),
                ),
            )
            row = conn.execute("SELECT * FROM zones WHERE zone_id=?", (zone.zone_id,)).fetchone()
        return Zone.from_row(row)

    def get_zone(self, zone_id: str) -> Zone | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM zones WHERE zone_id=?", (zone_id,)).fetchone()
            return Zone.from_row(row) if row else None

    def list_zones(self, store_id: str | None = None, camera_id: str | None = None) -> list[Zone]:
        clauses: list[str] = []
        params: list[Any] = []
        if store_id:
            clauses.append("store_id=?")
            params.append(store_id)
        if camera_id:
            clauses.append("camera_id=?")
            params.append(camera_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connection() as conn:
            rows = conn.execute(f"SELECT * FROM zones {where} ORDER BY store_id, camera_id, name", params).fetchall()
            return [Zone.from_row(r) for r in rows]

    def delete_zone(self, zone_id: str) -> bool:
        with self.connection() as conn:
            cur = conn.execute("DELETE FROM zones WHERE zone_id=?", (zone_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------------- runs
    def upsert_run(self, result: PipelineResult) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO pipeline_runs(run_id, store_id, camera_id, source, status, started_at, finished_at, "
                "frames_processed, detections, tracks, events, evidence_count, alerts_count, findings_count, "
                "metrics_json, errors_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(run_id) DO UPDATE SET status=excluded.status, finished_at=excluded.finished_at, "
                "frames_processed=excluded.frames_processed, detections=excluded.detections, tracks=excluded.tracks, "
                "events=excluded.events, evidence_count=excluded.evidence_count, alerts_count=excluded.alerts_count, "
                "findings_count=excluded.findings_count, metrics_json=excluded.metrics_json, errors_json=excluded.errors_json",
                (
                    result.run_id,
                    result.store_id,
                    result.camera_id,
                    result.source,
                    result.status,
                    iso(result.started_at),
                    iso(result.finished_at),
                    result.frames_processed,
                    result.detections,
                    result.tracks,
                    result.events,
                    result.evidence_count,
                    result.alerts_count,
                    result.findings_count,
                    _dumps(result.metrics),
                    _dumps(result.errors),
                ),
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM pipeline_runs WHERE run_id=?", (run_id,)).fetchone()
            return self._run_row(row) if row else None

    def list_runs(self, store_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 500))
        with self.connection() as conn:
            if store_id:
                rows = conn.execute(
                    "SELECT * FROM pipeline_runs WHERE store_id=? ORDER BY started_at DESC, rowid DESC LIMIT ?",
                    (store_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM pipeline_runs ORDER BY started_at DESC, rowid DESC LIMIT ?", (limit,)
                ).fetchall()
            return [self._run_row(r) for r in rows]

    @staticmethod
    def _run_row(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["metrics"] = json.loads(data.pop("metrics_json") or "{}")
        data["errors"] = json.loads(data.pop("errors_json") or "[]")
        return data

    # ----------------------------------------------------------------------- tracks
    def upsert_tracks(self, sessions: Iterable[VisitorSession]) -> int:
        rows = []
        for s in sessions:
            rows.append(
                (
                    s.run_id,
                    s.store_id,
                    s.camera_id,
                    s.track_id,
                    s.label,
                    iso(s.started_at),
                    iso(s.ended_at),
                    s.first_frame,
                    s.last_frame,
                    s.hits,
                    float(s.avg_confidence),
                    _dumps(s.zones_visited),
                    _dumps(s.metadata),
                )
            )
        if not rows:
            return 0
        with self.connection() as conn:
            conn.executemany(
                "INSERT INTO visitor_tracks(run_id, store_id, camera_id, track_id, label, started_at, ended_at, "
                "first_frame, last_frame, hits, avg_confidence, zones_json, metadata_json) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(run_id, camera_id, track_id) DO UPDATE SET started_at=excluded.started_at, "
                "ended_at=excluded.ended_at, last_frame=excluded.last_frame, hits=excluded.hits, "
                "avg_confidence=excluded.avg_confidence, zones_json=excluded.zones_json, metadata_json=excluded.metadata_json",
                rows,
            )
        return len(rows)

    def list_tracks(
        self,
        store_id: str | None = None,
        camera_id: str | None = None,
        run_id: str | None = None,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (("store_id", store_id), ("camera_id", camera_id), ("run_id", run_id)):
            if value:
                clauses.append(f"{column}=?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit = max(1, min(int(limit), 5000))
        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM visitor_tracks {where} ORDER BY started_at, track_id LIMIT ?",
                (*params, limit),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["zones_visited"] = json.loads(item.pop("zones_json") or "[]")
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            result.append(item)
        return result

    # ----------------------------------------------------------------------- events
    def insert_events(self, events: Iterable[Event]) -> int:
        rows = []
        for e in events:
            rows.append(
                (
                    e.event_id,
                    e.run_id,
                    e.store_id,
                    e.camera_id,
                    e.event_type,
                    iso(e.timestamp),
                    e.frame_index,
                    e.track_id,
                    e.zone_id,
                    _dumps(e.bbox.to_list()) if e.bbox else None,
                    e.confidence,
                    _dumps(e.metadata),
                )
            )
        if not rows:
            return 0
        with self.connection() as conn:
            before = conn.total_changes
            conn.executemany(
                "INSERT OR IGNORE INTO events(event_id, run_id, store_id, camera_id, event_type, timestamp, "
                "frame_index, track_id, zone_id, bbox_json, confidence, metadata_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                rows,
            )
            return conn.total_changes - before

    def list_events(
        self,
        store_id: str | None = None,
        camera_id: str | None = None,
        run_id: str | None = None,
        event_type: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
        offset: int = 0,
        ascending: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (
            ("store_id", store_id),
            ("camera_id", camera_id),
            ("run_id", run_id),
            ("event_type", event_type),
        ):
            if value:
                clauses.append(f"{column}=?")
                params.append(value)
        if start:
            clauses.append("timestamp >= ?")
            params.append(iso(ensure_utc(start)))
        if end:
            clauses.append("timestamp <= ?")
            params.append(iso(ensure_utc(end)))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order = "ASC" if ascending else "DESC"
        limit = max(1, min(int(limit), 5000))
        offset = max(0, int(offset))
        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM events {where} ORDER BY timestamp {order}, id {order} LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return [self._event_row(r) for r in rows]

    @staticmethod
    def _event_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["bbox"] = json.loads(item.pop("bbox_json")) if item.get("bbox_json") else None
        item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
        return item

    def count_events(
        self,
        store_id: str | None = None,
        run_id: str | None = None,
        event_type: str | None = None,
    ) -> int:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (("store_id", store_id), ("run_id", run_id), ("event_type", event_type)):
            if value:
                clauses.append(f"{column}=?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connection() as conn:
            row = conn.execute(f"SELECT COUNT(*) AS c FROM events {where}", params).fetchone()
            return int(row["c"])

    def event_type_counts(self, store_id: str | None = None, run_id: str | None = None) -> dict[str, int]:
        clauses: list[str] = []
        params: list[Any] = []
        if store_id:
            clauses.append("store_id=?")
            params.append(store_id)
        if run_id:
            clauses.append("run_id=?")
            params.append(run_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT event_type, COUNT(*) AS c FROM events {where} GROUP BY event_type", params
            ).fetchall()
        return {row["event_type"]: int(row["c"]) for row in rows}

    # -------------------------------------------------------------------------- POS
    def upsert_pos_transactions(self, transactions: Iterable[PosTransaction]) -> int:
        items_rows: list[tuple[Any, ...]] = []
        tx_rows: list[tuple[Any, ...]] = []
        keys: list[tuple[str, str]] = []
        for tx in transactions:
            key = (tx.store_id, tx.transaction_id)
            keys.append(key)
            tx_rows.append(
                (
                    tx.store_id,
                    tx.transaction_id,
                    iso(tx.timestamp),
                    tx.cashier,
                    tx.register,
                    tx.payment_method,
                    float(tx.subtotal),
                    float(tx.discount),
                    float(tx.tax),
                    float(tx.total),
                    tx.status,
                    tx.currency,
                    tx.raw_hash or pos_transaction_hash(tx),
                )
            )
            for item in tx.items:
                items_rows.append(
                    (
                        tx.store_id,
                        tx.transaction_id,
                        item.sku,
                        item.name,
                        float(item.quantity),
                        float(item.unit_price),
                        float(item.line_total),
                    )
                )
        if not tx_rows:
            return 0
        with self.connection() as conn:
            conn.executemany(
                "INSERT INTO pos_transactions(store_id, transaction_id, timestamp, cashier, register, payment_method, "
                "subtotal, discount, tax, total, status, currency, raw_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(store_id, transaction_id) DO UPDATE SET timestamp=excluded.timestamp, "
                "cashier=excluded.cashier, register=excluded.register, payment_method=excluded.payment_method, "
                "subtotal=excluded.subtotal, discount=excluded.discount, tax=excluded.tax, total=excluded.total, "
                "status=excluded.status, currency=excluded.currency",
                tx_rows,
            )
            for store_id, transaction_id in keys:
                conn.execute(
                    "DELETE FROM pos_items WHERE store_id=? AND transaction_id=?",
                    (store_id, transaction_id),
                )
            conn.executemany(
                "INSERT INTO pos_items(store_id, transaction_id, sku, name, quantity, unit_price, line_total) "
                "VALUES(?,?,?,?,?,?,?)",
                items_rows,
            )
        return len(tx_rows)

    def _load_pos_items(self, conn: sqlite3.Connection, store_id: str | None, tx_keys: list[tuple[str, str]] | None = None) -> dict[tuple[str, str], list[PosItem]]:
        if store_id:
            rows = conn.execute(
                "SELECT * FROM pos_items WHERE store_id=? ORDER BY id", (store_id,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM pos_items ORDER BY id").fetchall()
        wanted = set(tx_keys) if tx_keys is not None else None
        result: dict[tuple[str, str], list[PosItem]] = {}
        for row in rows:
            key = (row["store_id"], row["transaction_id"])
            if wanted is not None and key not in wanted:
                continue
            result.setdefault(key, []).append(
                PosItem(
                    sku=row["sku"],
                    name=row["name"],
                    quantity=float(row["quantity"]),
                    unit_price=float(row["unit_price"]),
                    line_total=float(row["line_total"]),
                )
            )
        return result

    def list_pos_transactions(
        self,
        store_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        status: str | None = None,
        limit: int = 2000,
    ) -> list[PosTransaction]:
        clauses: list[str] = []
        params: list[Any] = []
        if store_id:
            clauses.append("store_id=?")
            params.append(store_id)
        if start:
            clauses.append("timestamp >= ?")
            params.append(iso(ensure_utc(start)))
        if end:
            clauses.append("timestamp <= ?")
            params.append(iso(ensure_utc(end)))
        if status:
            clauses.append("status=?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit = max(1, min(int(limit), 10000))
        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM pos_transactions {where} ORDER BY timestamp, transaction_id LIMIT ?",
                (*params, limit),
            ).fetchall()
            keys = [(r["store_id"], r["transaction_id"]) for r in rows]
            items_map = self._load_pos_items(conn, store_id, keys)
        from store_assistant.domain import parse_datetime

        out: list[PosTransaction] = []
        for row in rows:
            key = (row["store_id"], row["transaction_id"])
            out.append(
                PosTransaction(
                    transaction_id=row["transaction_id"],
                    store_id=row["store_id"],
                    timestamp=parse_datetime(row["timestamp"]) or utcnow(),
                    items=items_map.get(key, []),
                    subtotal=float(row["subtotal"]),
                    discount=float(row["discount"]),
                    tax=float(row["tax"]),
                    total=float(row["total"]),
                    cashier=row["cashier"],
                    register=row["register"],
                    payment_method=row["payment_method"],
                    status=row["status"],
                    currency=row["currency"],
                )
            )
        return out

    def get_pos_transaction(self, store_id: str, transaction_id: str) -> PosTransaction | None:
        txs = self.list_pos_transactions(store_id=store_id, limit=10000)
        for tx in txs:
            if tx.transaction_id == transaction_id:
                return tx
        return None

    def count_pos_transactions(self, store_id: str | None = None) -> int:
        with self.connection() as conn:
            if store_id:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM pos_transactions WHERE store_id=?", (store_id,)
                ).fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) AS c FROM pos_transactions").fetchone()
            return int(row["c"])

    def pos_raw_hashes(self, store_id: str, transaction_ids: Iterable[str]) -> dict[str, str]:
        ids = [str(tx_id) for tx_id in dict.fromkeys(transaction_ids)]
        if not ids:
            return {}
        result: dict[str, str] = {}
        with self.connection() as conn:
            for start in range(0, len(ids), 400):
                chunk = ids[start : start + 400]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT transaction_id, raw_hash FROM pos_transactions "
                    f"WHERE store_id=? AND transaction_id IN ({placeholders})",
                    (store_id, *chunk),
                ).fetchall()
                for row in rows:
                    result[row["transaction_id"]] = row["raw_hash"] or ""
        return result

    # ----------------------------------------------------------- POS webhook receipts
    def get_pos_webhook_receipt(self, idempotency_key: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM pos_webhook_receipts WHERE idempotency_key=?", (idempotency_key,)
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["response"] = json.loads(data.pop("response_json") or "{}")
        return data

    def save_pos_webhook_receipt(
        self,
        idempotency_key: str,
        body_sha256: str,
        store_id: str,
        response: dict[str, Any],
        received_at: str | None = None,
    ) -> dict[str, Any]:
        """Store an idempotency receipt; returns the stored/winning receipt."""
        timestamp = received_at or iso(utcnow())
        encoded = _dumps(response)
        with self.connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO pos_webhook_receipts(idempotency_key, body_sha256, store_id, "
                "received_at, response_json) VALUES(?,?,?,?,?)",
                (idempotency_key, body_sha256, store_id, timestamp, encoded),
            )
            row = conn.execute(
                "SELECT * FROM pos_webhook_receipts WHERE idempotency_key=?", (idempotency_key,)
            ).fetchone()
        data = dict(row)
        data["response"] = json.loads(data.pop("response_json") or "{}")
        return data

    def prune_pos_webhook_receipts(self, older_than: datetime | None) -> int:
        if older_than is None:
            return 0
        with self.connection() as conn:
            cur = conn.execute(
                "DELETE FROM pos_webhook_receipts WHERE received_at < ?",
                (iso(ensure_utc(older_than)),),
            )
            return cur.rowcount

    # --------------------------------------------------------------------- findings
    def insert_findings(self, findings: Iterable[AuditFinding]) -> int:
        rows = []
        for f in findings:
            rows.append(
                (
                    f.finding_id,
                    f.store_id,
                    f.rule,
                    f.severity,
                    f.message,
                    f.transaction_id,
                    f.run_id,
                    f.camera_id,
                    f.track_id,
                    f.evidence_id,
                    iso(f.detected_at),
                    _dumps(f.metadata),
                )
            )
        if not rows:
            return 0
        with self.connection() as conn:
            before = conn.total_changes
            conn.executemany(
                "INSERT OR IGNORE INTO audit_findings(finding_id, store_id, rule, severity, message, transaction_id, "
                "run_id, camera_id, track_id, evidence_id, detected_at, metadata_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                rows,
            )
            return conn.total_changes - before

    def list_findings(
        self,
        store_id: str | None = None,
        severity: str | None = None,
        min_severity: str | None = None,
        run_id: str | None = None,
        rule: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (("store_id", store_id), ("severity", severity), ("run_id", run_id), ("rule", rule)):
            if value:
                clauses.append(f"{column}=?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit = max(1, min(int(limit), 5000))
        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM audit_findings {where} ORDER BY detected_at DESC, id DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
        out = []
        min_rank = SEVERITY_ORDER.get(min_severity, 0) if min_severity else None
        for row in rows:
            item = dict(row)
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            if min_rank is not None and SEVERITY_ORDER.get(item["severity"], 0) < min_rank:
                continue
            out.append(item)
        return out

    @staticmethod
    def _finding_dict(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
        return item

    def get_finding(self, finding_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM audit_findings WHERE finding_id=?", (finding_id,)
            ).fetchone()
        return self._finding_dict(row) if row is not None else None

    def review_finding(
        self,
        finding_id: str,
        status: str,
        *,
        reviewer: str = "",
        note: str = "",
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Record a neutral human-review state and append an audit-trail row."""
        from store_assistant.domain import REVIEW_STATUSES

        if status not in REVIEW_STATUSES:
            raise ValueError(f"review status must be one of {', '.join(REVIEW_STATUSES)}")
        clean_reviewer = str(reviewer or "").strip()[:128]
        clean_note = str(note or "").strip()[:1000]
        timestamp = iso(now or utcnow())
        with self.connection() as conn:
            existing = conn.execute(
                "SELECT finding_id FROM audit_findings WHERE finding_id=?", (finding_id,)
            ).fetchone()
            if existing is None:
                return None
            conn.execute(
                "UPDATE audit_findings SET review_status=?, reviewed_at=?, reviewed_by=?, review_note=? "
                "WHERE finding_id=?",
                (status, timestamp, clean_reviewer, clean_note, finding_id),
            )
            conn.execute(
                "INSERT INTO finding_reviews(finding_id, status, reviewer, note, created_at) "
                "VALUES(?,?,?,?,?)",
                (finding_id, status, clean_reviewer, clean_note, timestamp),
            )
        return self.get_finding(finding_id)

    def list_finding_reviews(self, finding_id: str, limit: int = 200) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT finding_id, status, reviewer, note, created_at FROM finding_reviews "
                "WHERE finding_id=? ORDER BY id DESC LIMIT ?",
                (finding_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_findings(
        self,
        store_id: str,
        *,
        run_id: str | None = None,
        only_null_run: bool = False,
        rules: Iterable[str] | None = None,
        transaction_ids: Iterable[str] | None = None,
    ) -> list[str]:
        clauses = ["store_id=?"]
        params: list[Any] = [store_id]
        if only_null_run:
            clauses.append("run_id IS NULL")
        elif run_id is not None:
            clauses.append("run_id=?")
            params.append(run_id)
        if rules:
            rule_list = list(rules)
            if rule_list:
                placeholders = ",".join("?" for _ in rule_list)
                clauses.append(f"rule IN ({placeholders})")
                params.extend(rule_list)
        if transaction_ids is not None:
            tx_list = list(transaction_ids)
            if not tx_list:
                return []
            placeholders = ",".join("?" for _ in tx_list)
            clauses.append(f"transaction_id IN ({placeholders})")
            params.extend(tx_list)
        where = " AND ".join(clauses)
        with self.connection() as conn:
            rows = conn.execute(f"SELECT finding_id FROM audit_findings WHERE {where}", params).fetchall()
            finding_ids = [row["finding_id"] for row in rows]
            if finding_ids:
                conn.execute(f"DELETE FROM audit_findings WHERE {where}", params)
            return finding_ids

    # --------------------------------------------------------------------- evidence
    def insert_evidence(self, record: EvidenceRecord) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO evidence(evidence_id, run_id, store_id, camera_id, track_id, event_type, "
                "timestamp, frame_index, image_path, sha256, width, height, metadata_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    record.evidence_id,
                    record.run_id,
                    record.store_id,
                    record.camera_id,
                    record.track_id,
                    record.event_type,
                    iso(record.timestamp),
                    record.frame_index,
                    record.image_path,
                    record.sha256,
                    record.width,
                    record.height,
                    _dumps(record.metadata),
                ),
            )

    def _evidence_row(self, row: sqlite3.Row) -> EvidenceRecord:
        from store_assistant.domain import parse_datetime

        return EvidenceRecord(
            evidence_id=row["evidence_id"],
            run_id=row["run_id"],
            store_id=row["store_id"],
            camera_id=row["camera_id"],
            track_id=row["track_id"],
            event_type=row["event_type"],
            timestamp=parse_datetime(row["timestamp"]) or utcnow(),
            frame_index=int(row["frame_index"]),
            image_path=row["image_path"],
            sha256=row["sha256"],
            width=int(row["width"]),
            height=int(row["height"]),
            metadata=json.loads(row["metadata_json"] or "{}"),
        )

    def get_evidence(self, evidence_id: str) -> EvidenceRecord | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM evidence WHERE evidence_id=?", (evidence_id,)).fetchone()
            return self._evidence_row(row) if row else None

    def list_evidence(
        self,
        store_id: str | None = None,
        camera_id: str | None = None,
        run_id: str | None = None,
        track_id: int | None = None,
        event_type: str | None = None,
        limit: int = 300,
    ) -> list[EvidenceRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (
            ("store_id", store_id),
            ("camera_id", camera_id),
            ("run_id", run_id),
            ("track_id", track_id),
            ("event_type", event_type),
        ):
            if value is not None and value != "":
                clauses.append(f"{column}=?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit = max(1, min(int(limit), 2000))
        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM evidence {where} ORDER BY timestamp DESC, id DESC LIMIT ?", (*params, limit)
            ).fetchall()
            return [self._evidence_row(r) for r in rows]

    def delete_evidence(self, evidence_id: str) -> bool:
        with self.connection() as conn:
            cur = conn.execute("DELETE FROM evidence WHERE evidence_id=?", (evidence_id,))
            return cur.rowcount > 0

    def count_evidence(
        self,
        run_id: str | None = None,
        camera_id: str | None = None,
        track_id: int | None = None,
        event_type: str | None = None,
    ) -> int:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (
            ("run_id", run_id),
            ("camera_id", camera_id),
            ("track_id", track_id),
            ("event_type", event_type),
        ):
            if value is not None and value != "":
                clauses.append(f"{column}=?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connection() as conn:
            row = conn.execute(f"SELECT COUNT(*) AS c FROM evidence {where}", params).fetchone()
            return int(row["c"])

    def list_evidence_before(self, cutoff: datetime, limit: int = 10000) -> list[EvidenceRecord]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM evidence WHERE timestamp < ? ORDER BY timestamp ASC LIMIT ?",
                (iso(ensure_utc(cutoff)), max(1, min(int(limit), 50000))),
            ).fetchall()
            return [self._evidence_row(r) for r in rows]

    # ----------------------------------------------------------------------- alerts
    def insert_alert(self, alert: Alert) -> None:
        with self.connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO alerts(alert_id, store_id, camera_id, run_id, rule, severity, message, "
                "metadata_json, created_at, status, acknowledged_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    alert.alert_id,
                    alert.store_id,
                    alert.camera_id,
                    alert.run_id,
                    alert.rule,
                    alert.severity,
                    alert.message,
                    _dumps(alert.metadata),
                    iso(alert.created_at),
                    alert.status,
                    None,
                ),
            )

    def _alert_row(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
        return item

    def get_alert(self, alert_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM alerts WHERE alert_id=?", (alert_id,)).fetchone()
            return self._alert_row(row) if row else None

    def list_alerts(
        self, store_id: str | None = None, status: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if store_id:
            clauses.append("store_id=?")
            params.append(store_id)
        if status:
            clauses.append("status=?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        limit = max(1, min(int(limit), 2000))
        with self.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM alerts {where} ORDER BY created_at DESC, id DESC LIMIT ?", (*params, limit)
            ).fetchall()
            return [self._alert_row(r) for r in rows]

    def ack_alert(self, alert_id: str) -> bool:
        with self.connection() as conn:
            cur = conn.execute(
                "UPDATE alerts SET status='acknowledged', acknowledged_at=? WHERE alert_id=? AND status='open'",
                (iso(utcnow()), alert_id),
            )
            return cur.rowcount > 0

    def delete_alert(self, alert_id: str) -> bool:
        with self.connection() as conn:
            cur = conn.execute("DELETE FROM alerts WHERE alert_id=?", (alert_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------ pipeline jobs
    JOB_STATUSES = ("queued", "running", "completed", "failed")
    _JOB_PUBLIC_KEYS = (
        "job_id",
        "store_id",
        "camera_id",
        "video_path",
        "status",
        "created_at",
        "started_at",
        "finished_at",
        "run_id",
        "result",
        "error",
    )

    @staticmethod
    def _job_row(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["options"] = json.loads(data.pop("options_json") or "{}")
        raw_result = data.pop("result_json", None)
        data["result"] = json.loads(raw_result) if raw_result else None
        return data

    def insert_job(self, job: dict[str, Any], options: dict[str, Any] | None = None) -> None:
        """Persist a new queued job record."""
        status = str(job.get("status") or "queued")
        with self.connection() as conn:
            conn.execute(
                "INSERT INTO pipeline_jobs(job_id, store_id, camera_id, video_path, status, options_json, "
                "created_at, started_at, finished_at, run_id, result_json, error) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    job["job_id"],
                    job["store_id"],
                    job["camera_id"],
                    job["video_path"],
                    status,
                    _dumps(options if options is not None else job.get("options") or {}),
                    job["created_at"],
                    job.get("started_at"),
                    job.get("finished_at"),
                    job.get("run_id"),
                    _dumps(job["result"]) if job.get("result") is not None else None,
                    job.get("error"),
                ),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM pipeline_jobs WHERE job_id=?", (job_id,)).fetchone()
            return self._job_row(row) if row else None

    def list_jobs(self, limit: int = 200, status: str | None = None) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 2000))
        with self.connection() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM pipeline_jobs WHERE status=? "
                    "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM pipeline_jobs ORDER BY created_at DESC, rowid DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [self._job_row(r) for r in rows]

    def queued_jobs(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM pipeline_jobs WHERE status='queued' ORDER BY created_at ASC, rowid ASC"
            ).fetchall()
            return [self._job_row(r) for r in rows]

    def transition_job(
        self,
        job_id: str,
        from_status: str,
        to_status: str,
        *,
        started_at: str | None = None,
    ) -> bool:
        """Atomically move a job between states; returns False if another worker won."""
        with self.connection() as conn:
            cur = conn.execute(
                "UPDATE pipeline_jobs SET status=?, started_at=COALESCE(?, started_at) "
                "WHERE job_id=? AND status=?",
                (to_status, started_at, job_id, from_status),
            )
            return cur.rowcount > 0

    def finish_job(
        self,
        job_id: str,
        *,
        status: str,
        finished_at: str,
        run_id: str | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> bool:
        """Persist terminal job state; only a currently running job can be finished."""
        if status not in ("completed", "failed"):
            raise ValueError("finish_job status must be 'completed' or 'failed'")
        with self.connection() as conn:
            cur = conn.execute(
                "UPDATE pipeline_jobs SET status=?, finished_at=?, "
                "run_id=COALESCE(?, run_id), result_json=?, error=? "
                "WHERE job_id=? AND status='running'",
                (
                    status,
                    finished_at,
                    run_id,
                    _dumps(result) if result is not None else None,
                    error,
                    job_id,
                ),
            )
            return cur.rowcount > 0

    def fail_running_jobs(self, error: str, finished_at: str) -> list[str]:
        """Mark jobs left in 'running' as failed (crash/restart recovery). Never re-runs them."""
        with self.connection() as conn:
            rows = conn.execute("SELECT job_id FROM pipeline_jobs WHERE status='running'").fetchall()
            job_ids = [row["job_id"] for row in rows]
            if job_ids:
                conn.execute(
                    "UPDATE pipeline_jobs SET status='failed', finished_at=?, "
                    "error=CASE WHEN error IS NULL OR error='' THEN ? ELSE error || '; ' || ? END "
                    "WHERE status='running'",
                    (finished_at, error, error),
                )
            return job_ids

    def job_counts(self) -> dict[str, int]:
        counts = {status: 0 for status in self.JOB_STATUSES}
        with self.connection() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS c FROM pipeline_jobs GROUP BY status").fetchall()
        for row in rows:
            if row["status"] in counts:
                counts[row["status"]] = int(row["c"])
            else:
                counts[row["status"]] = int(row["c"])
        return counts

    def prune_jobs(self, max_history: int) -> int:
        """Delete oldest finished jobs so at most max_history rows remain."""
        keep = int(max_history)
        if keep <= 0:
            return 0
        with self.connection() as conn:
            total = int(conn.execute("SELECT COUNT(*) AS c FROM pipeline_jobs").fetchone()["c"])
            excess = total - keep
            if excess <= 0:
                return 0
            rows = conn.execute(
                "SELECT job_id FROM pipeline_jobs WHERE status IN ('completed','failed') "
                "ORDER BY created_at ASC, rowid ASC LIMIT ?",
                (excess,),
            ).fetchall()
            ids = [row["job_id"] for row in rows]
            if ids:
                placeholders = ",".join("?" for _ in ids)
                conn.execute(f"DELETE FROM pipeline_jobs WHERE job_id IN ({placeholders})", ids)
            return len(ids)

    def fail_interrupted_runs(self, error: str, finished_at: str) -> int:
        """Mark pipeline runs left in 'running' by a crashed process as failed (with error)."""
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT run_id, errors_json FROM pipeline_runs WHERE status='running'"
            ).fetchall()
            changed = 0
            for row in rows:
                try:
                    errors = json.loads(row["errors_json"] or "[]")
                except ValueError:
                    errors = []
                if not isinstance(errors, list):
                    errors = [str(errors)]
                errors.append(error)
                conn.execute(
                    "UPDATE pipeline_runs SET status='failed', finished_at=?, errors_json=? "
                    "WHERE run_id=? AND status='running'",
                    (finished_at, _dumps(errors), row["run_id"]),
                )
                changed += 1
            return changed

    # ------------------------------------------------------------------ backup/restore
    def integrity_check(self) -> bool:
        try:
            with self.connection() as conn:
                row = conn.execute("PRAGMA integrity_check").fetchone()
                return bool(row) and str(row[0]).lower() == "ok"
        except sqlite3.Error:
            return False

    @staticmethod
    def inspect_sqlite_file(path: str | Path) -> dict[str, Any]:
        """Validate a SQLite file (integrity + required tables) without modifying it."""
        candidate = Path(path)
        if not candidate.is_file():
            raise FileNotFoundError(f"SQLite file not found: {candidate}")
        conn = sqlite3.connect(candidate.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            integrity = str(row[0]) if row else ""
            tables = {
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"Not a valid SQLite database: {exc}") from exc
        finally:
            conn.close()
        required = {"schema_meta", "stores", "cameras", "zones", "pipeline_runs", "events", "evidence"}
        missing = sorted(required - tables)
        return {
            "path": str(candidate),
            "integrity": integrity,
            "ok": integrity.lower() == "ok" and not missing,
            "tables": sorted(tables),
            "missing_tables": missing,
        }

    def backup_to(self, destination: str | Path, *, overwrite: bool = False) -> dict[str, Any]:
        """Create a consistent SQLite backup using the online backup API."""
        import hashlib

        dest = Path(destination)
        if dest.exists() and not overwrite:
            raise FileExistsError(f"Backup destination already exists: {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.resolve() == self.path.resolve():
            raise ValueError("Backup destination must differ from the live database path")
        src = sqlite3.connect(str(self.path))
        dst = sqlite3.connect(str(dest))
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
            src.close()
        info = self.inspect_sqlite_file(dest)
        digest = hashlib.sha256(dest.read_bytes()).hexdigest()
        return {
            "backup_path": str(dest),
            "source_path": str(self.path),
            "size_bytes": dest.stat().st_size,
            "sha256": digest,
            "integrity": info["integrity"],
            "ok": info["ok"],
            "created_at": iso(utcnow()),
        }

    def restore_from(self, source: str | Path) -> dict[str, Any]:
        """Restore the live database from a validated SQLite backup."""
        import hashlib

        src_path = Path(source)
        info = self.inspect_sqlite_file(src_path)
        if not info["ok"]:
            raise ValueError(
                f"Backup failed validation (integrity={info['integrity']}, missing={info['missing_tables']})"
            )
        if src_path.resolve() == self.path.resolve():
            raise ValueError("Restore source must differ from the live database path")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        src = sqlite3.connect(src_path.resolve().as_uri() + "?mode=ro", uri=True)
        dst = sqlite3.connect(str(self.path))
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
            src.close()
        return {
            "restored_from": str(src_path),
            "db_path": str(self.path),
            "source_sha256": hashlib.sha256(src_path.read_bytes()).hexdigest(),
            "integrity": self.integrity_check(),
            "stats": self.stats(),
            "restored_at": iso(utcnow()),
        }

    # ------------------------------------------------------------------------ stats
    def stats(self) -> dict[str, int]:
        tables = (
            "stores",
            "cameras",
            "zones",
            "pipeline_runs",
            "visitor_tracks",
            "events",
            "evidence",
            "pos_transactions",
            "audit_findings",
            "alerts",
            "pipeline_jobs",
        )
        with self.connection() as conn:
            result = {}
            for table in tables:
                row = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()
                result[table] = int(row["c"])
            return result

    def ping(self) -> bool:
        try:
            with self.connection() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False
