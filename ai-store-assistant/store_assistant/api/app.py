"""FastAPI application: REST API, evidence files, Telegram webhook, dashboard."""

from __future__ import annotations

import hmac
import logging
import re
import sqlite3
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from store_assistant import __version__
from store_assistant.alerts.notifier import AlertDispatcher, TelegramNotifier
from store_assistant.analytics.service import AnalyticsService
from store_assistant.cameras import camera_items, probe_camera, redact_uri, validate_camera_uri
from store_assistant.config import Settings, is_within_workspace
from store_assistant.demo import run_demo
from store_assistant.detection.yolo import UltralyticsYoloDetector
from store_assistant.domain import REVIEW_STATUSES, Zone, iso, new_id, parse_datetime, utcnow
from store_assistant.evidence.manager import EvidenceError, EvidenceManager
from store_assistant.logging_setup import get_logger, sanitize_text
from store_assistant.pipeline.jobs import JobQueueFullError, PipelineJobManager
from store_assistant.pipeline.shared import SharedPipeline
from store_assistant.pos.service import PosService
from store_assistant.pos.webhook import (
    PosWebhookAuthError,
    PosWebhookConflict,
    PosWebhookNotConfigured,
    PosWebhookPayloadError,
    PosWebhookPayloadTooLarge,
    PosWebhookService,
)
from store_assistant.readiness import readiness_summary, validate_configuration
from store_assistant.resilience import policy_from_settings
from store_assistant.statuses import STATUS_DEMO, STATUS_ERROR, STATUS_LIVE
from store_assistant.storage.database import Database
from store_assistant.zones.geometry import validate_polygon, validate_zone_type

DASHBOARD_DIR = Path(__file__).resolve().parent.parent / "dashboard"
VIDEO_SUFFIXES = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")
logger = get_logger("api")


class ConfigurationError(RuntimeError):
    """Raised when production configuration validation fails at startup."""


def _validate_identifier(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail=f"{field} is required")
    if not ID_PATTERN.match(text):
        raise HTTPException(
            status_code=422,
            detail=f"{field} must be 1-64 chars of letters, digits, '.', '_' or '-'",
        )
    return text


def _public_camera(camera: dict[str, Any]) -> dict[str, Any]:
    item = dict(camera)
    item["source_uri"] = redact_uri(camera.get("source_uri") or "")
    return item

api_router = APIRouter(prefix="/api")
webhook_router = APIRouter(prefix="/webhooks")


def _header_matches(provided: str | None, expected: str) -> bool:
    return bool(provided) and hmac.compare_digest(provided.encode(), expected.encode())


def require_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    expected = request.app.state.settings.api_key
    if not expected:
        return
    if not _header_matches(x_api_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
            headers={"WWW-Authenticate": "X-API-Key"},
        )


def _state(request: Request) -> tuple[Settings, Database]:
    return request.app.state.settings, request.app.state.db


def _dt_param(value: str | None, name: str) -> datetime | None:
    if value is None or not str(value).strip():
        return None
    try:
        return parse_datetime(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid {name}: {exc}") from exc


def _default_pipeline_factory(settings: Settings, db: Database) -> Callable[[], SharedPipeline]:
    def factory() -> SharedPipeline:
        detector = UltralyticsYoloDetector(settings=settings)
        dispatcher = AlertDispatcher.from_settings(settings)
        return SharedPipeline(settings, db, detector, dispatcher=dispatcher)

    return factory


def _resolve_video_path(settings: Settings, raw: str) -> Path:
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = settings.videos_dir / candidate
    # Reject other drives lexically before resolving any filesystem links.
    if not is_within_workspace(candidate, settings.data_dir):
        raise HTTPException(status_code=400, detail="video_path must be inside the project data directory")
    resolved = candidate.resolve()
    data_root = settings.data_dir.resolve()
    try:
        resolved.relative_to(data_root)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="video_path must resolve inside the project data directory",
        ) from exc
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail="Video file not found")
    if resolved.suffix.lower() not in VIDEO_SUFFIXES:
        raise HTTPException(status_code=400, detail=f"Unsupported video extension: {resolved.suffix}")
    return resolved


# ------------------------------------------------------------------ stores/cameras
@api_router.get("/stores", dependencies=[Depends(require_api_key)])
def list_stores(request: Request) -> dict[str, Any]:
    _, db = _state(request)
    return {"stores": db.list_stores()}


@api_router.post("/stores", dependencies=[Depends(require_api_key)], status_code=201)
def create_store(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    _, db = _state(request)
    store_id = _validate_identifier(payload.get("store_id"), "store_id")
    store = db.upsert_store(
        store_id,
        name=payload.get("name"),
        address=str(payload.get("address") or ""),
        timezone_name=str(payload.get("timezone") or "Asia/Ho_Chi_Minh"),
    )
    return {"store": store}


@api_router.get("/cameras", dependencies=[Depends(require_api_key)])
def list_cameras(request: Request, store_id: str | None = None) -> dict[str, Any]:
    _, db = _state(request)
    return {"cameras": [_public_camera(cam) for cam in db.list_cameras(store_id=store_id)]}


@api_router.post("/cameras", dependencies=[Depends(require_api_key)], status_code=201)
def create_camera(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    _, db = _state(request)
    camera_id = _validate_identifier(payload.get("camera_id"), "camera_id")
    store_id = _validate_identifier(payload.get("store_id"), "store_id")
    source_uri = str(payload.get("source_uri") or "").strip()
    if source_uri:
        valid, reason = validate_camera_uri(source_uri)
        if not valid:
            raise HTTPException(status_code=422, detail=f"Invalid source_uri: {reason}")
    camera = db.upsert_camera(
        camera_id,
        store_id,
        name=payload.get("name"),
        source_uri=source_uri,
        location=str(payload.get("location") or ""),
    )
    return {"camera": _public_camera(camera)}


@api_router.get("/cameras/{camera_id}/status", dependencies=[Depends(require_api_key)])
def camera_status(request: Request, camera_id: str) -> dict[str, Any]:
    settings, db = _state(request)
    camera = db.get_camera(camera_id)
    if camera is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    items = camera_items(db, settings, probe=False, allow_live=False)
    item = next((i for i in items if i.get("camera_id") == camera_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    return {"camera": item}


@api_router.post("/cameras/{camera_id}/probe", dependencies=[Depends(require_api_key)])
def camera_probe(request: Request, camera_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Probe a camera only when the caller explicitly sets allow_live=true."""
    settings, db = _state(request)
    camera = db.get_camera(camera_id)
    if camera is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    payload = payload or {}
    allow_live = payload.get("allow_live", False)
    if not isinstance(allow_live, bool):
        raise HTTPException(status_code=422, detail="allow_live must be a JSON boolean")
    timeout = payload.get("timeout_seconds", settings.camera_open_timeout_seconds)
    try:
        timeout = float(timeout)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="timeout_seconds must be a number") from exc
    if not (0.5 <= timeout <= 30.0):
        raise HTTPException(status_code=422, detail="timeout_seconds must be in [0.5, 30]")
    result = probe_camera(
        camera.get("source_uri") or "",
        timeout_seconds=timeout,
        allow_live=allow_live,
    )
    return {"camera_id": camera_id, "store_id": camera.get("store_id"), **result}


# ------------------------------------------------------------------------- zones
@api_router.get("/zones", dependencies=[Depends(require_api_key)])
def list_zones(request: Request, store_id: str | None = None, camera_id: str | None = None) -> dict[str, Any]:
    _, db = _state(request)
    zones = db.list_zones(store_id=store_id, camera_id=camera_id)
    return {"zones": [z.to_dict() for z in zones], "count": len(zones)}


@api_router.post("/zones", dependencies=[Depends(require_api_key)], status_code=201)
def create_zone(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    _, db = _state(request)
    try:
        polygon = validate_polygon(payload.get("polygon") or [])
        zone_type = validate_zone_type(str(payload.get("zone_type") or "other"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="name is required")
    store_id = _validate_identifier(payload.get("store_id") or "store-1", "store_id")
    camera_id = _validate_identifier(payload.get("camera_id") or "cam-1", "camera_id")
    color = str(payload.get("color") or "#2563eb")
    if not COLOR_PATTERN.match(color):
        raise HTTPException(status_code=422, detail="color must be a #RRGGBB hex value")
    requested_zone_id = payload.get("zone_id")
    if requested_zone_id is not None:
        zone_id = _validate_identifier(requested_zone_id, "zone_id")
    else:
        zone_id = new_id("zone")
    zone = Zone(
        zone_id=zone_id,
        store_id=store_id,
        camera_id=camera_id,
        name=name,
        zone_type=zone_type,
        polygon=polygon,
        color=color,
    )
    saved = db.upsert_zone(zone)
    return {"zone": saved.to_dict()}


@api_router.put("/zones/{zone_id}", dependencies=[Depends(require_api_key)])
def update_zone(request: Request, zone_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    _, db = _state(request)
    existing = db.get_zone(zone_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    try:
        if "polygon" in payload and payload["polygon"] is not None:
            existing.polygon = validate_polygon(payload["polygon"])
        if "zone_type" in payload and payload["zone_type"] is not None:
            existing.zone_type = validate_zone_type(str(payload["zone_type"]))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if "name" in payload and payload["name"] is not None:
        name = str(payload["name"]).strip()
        if not name:
            raise HTTPException(status_code=422, detail="name must not be empty")
        existing.name = name
    if "color" in payload and payload["color"] is not None:
        color = str(payload["color"])
        if not COLOR_PATTERN.match(color):
            raise HTTPException(status_code=422, detail="color must be a #RRGGBB hex value")
        existing.color = color
    saved = db.upsert_zone(existing)
    return {"zone": saved.to_dict()}


@api_router.delete("/zones/{zone_id}", dependencies=[Depends(require_api_key)])
def delete_zone(request: Request, zone_id: str) -> dict[str, Any]:
    _, db = _state(request)
    if not db.delete_zone(zone_id):
        raise HTTPException(status_code=404, detail="Zone not found")
    return {"deleted": True, "zone_id": zone_id}


# --------------------------------------------------------------------- analytics
@api_router.get("/summary", dependencies=[Depends(require_api_key)])
def summary(
    request: Request,
    store_id: str = Query(default="store-1"),
    run_id: str | None = None,
    camera_id: str | None = None,
    since: str | None = None,
    until: str | None = None,
    window_seconds: float | None = Query(default=None, gt=0, le=3600),
) -> dict[str, Any]:
    settings, db = _state(request)
    service = AnalyticsService(db, settings)
    result = service.summary(
        store_id,
        run_id=run_id,
        camera_id=camera_id,
        since=_dt_param(since, "since"),
        until=_dt_param(until, "until"),
        window_seconds=window_seconds,
    )
    if run_id:
        run = db.get_run(run_id)
        if run is not None:
            result["run"] = {
                "run_id": run["run_id"],
                "status": run["status"],
                "source": run["source"],
                "started_at": run["started_at"],
                "finished_at": run["finished_at"],
            }
    return result


@api_router.get("/runs", dependencies=[Depends(require_api_key)])
def list_runs(request: Request, store_id: str | None = None, limit: int = Query(default=50, ge=1, le=500)) -> dict[str, Any]:
    _, db = _state(request)
    runs = db.list_runs(store_id=store_id, limit=limit)
    return {"runs": runs, "count": len(runs)}


@api_router.get("/runs/{run_id}", dependencies=[Depends(require_api_key)])
def get_run(request: Request, run_id: str) -> dict[str, Any]:
    _, db = _state(request)
    run = db.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"run": run}


@api_router.get("/events", dependencies=[Depends(require_api_key)])
def list_events(
    request: Request,
    store_id: str | None = None,
    camera_id: str | None = None,
    run_id: str | None = None,
    event_type: str | None = None,
    start: str | None = None,
    end: str | None = None,
    limit: int = Query(default=200, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    ascending: bool = False,
) -> dict[str, Any]:
    _, db = _state(request)
    events = db.list_events(
        store_id=store_id,
        camera_id=camera_id,
        run_id=run_id,
        event_type=event_type,
        start=_dt_param(start, "start"),
        end=_dt_param(end, "end"),
        limit=limit,
        offset=offset,
        ascending=ascending,
    )
    return {"events": events, "count": len(events)}


@api_router.get("/tracks", dependencies=[Depends(require_api_key)])
def list_tracks(
    request: Request,
    store_id: str | None = None,
    camera_id: str | None = None,
    run_id: str | None = None,
    limit: int = Query(default=500, ge=1, le=5000),
) -> dict[str, Any]:
    _, db = _state(request)
    tracks = db.list_tracks(store_id=store_id, camera_id=camera_id, run_id=run_id, limit=limit)
    return {"tracks": tracks, "count": len(tracks)}


# --------------------------------------------------------------------------- POS
@api_router.post("/pos/import", dependencies=[Depends(require_api_key)])
async def import_pos(
    request: Request,
    store_id: str = Form(...),
    file: UploadFile = File(...),
    default_currency: str = Form("VND"),
) -> dict[str, Any]:
    settings, db = _state(request)
    content = await file.read()
    if len(content) > int(request.app.state.max_upload_bytes):
        raise HTTPException(status_code=413, detail="POS file is too large")
    service = PosService(db, settings)
    result = service.import_csv(content, store_id, default_currency=default_currency)
    payload = result.to_dict()
    payload["store_id"] = store_id
    payload["filename"] = file.filename or ""
    return payload


@api_router.post("/pos/audit", dependencies=[Depends(require_api_key)])
def audit_pos(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    settings, db = _state(request)
    store_id = str(payload.get("store_id") or "").strip()
    if not store_id:
        raise HTTPException(status_code=422, detail="store_id is required")
    window = payload.get("window_seconds")
    if window is not None:
        try:
            window = float(window)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="window_seconds must be a number") from exc
        if window <= 0 or window > 3600:
            raise HTTPException(status_code=422, detail="window_seconds must be in (0, 3600]")
    dispatcher = AlertDispatcher.from_settings(settings)
    service = PosService(db, settings)
    findings = service.audit_store(
        store_id,
        camera_id=payload.get("camera_id"),
        run_id=payload.get("run_id"),
        window_seconds=window,
        dispatcher=dispatcher,
        dispatch_alerts=bool(payload.get("dispatch_alerts", True)),
    )
    verifiability = service.assess_verifiability(
        store_id,
        camera_id=payload.get("camera_id"),
        run_id=payload.get("run_id"),
        window_seconds=window,
    )
    return {
        "findings": [f.to_dict() for f in findings],
        "count": len(findings),
        "verifiability": verifiability,
    }


@api_router.get("/pos/reconciliation", dependencies=[Depends(require_api_key)])
def pos_reconciliation(
    request: Request,
    store_id: str,
    camera_id: str | None = None,
    run_id: str | None = None,
    window_seconds: float | None = Query(default=None, gt=0, le=3600),
) -> dict[str, Any]:
    settings, db = _state(request)
    service = PosService(db, settings)
    return service.assess_verifiability(
        store_id,
        camera_id=camera_id,
        run_id=run_id,
        window_seconds=window_seconds,
    )


@api_router.get("/pos/transactions", dependencies=[Depends(require_api_key)])
def list_pos_transactions(
    request: Request,
    store_id: str | None = None,
    start: str | None = None,
    end: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=500, ge=1, le=10000),
) -> dict[str, Any]:
    _, db = _state(request)
    txs = db.list_pos_transactions(
        store_id=store_id,
        start=_dt_param(start, "start"),
        end=_dt_param(end, "end"),
        status=status_filter,
        limit=limit,
    )
    return {"transactions": [tx.to_dict() for tx in txs], "count": len(txs)}


@api_router.get("/findings", dependencies=[Depends(require_api_key)])
def list_findings(
    request: Request,
    store_id: str | None = None,
    run_id: str | None = None,
    severity: str | None = None,
    min_severity: str | None = None,
    rule: str | None = None,
    limit: int = Query(default=200, ge=1, le=5000),
) -> dict[str, Any]:
    _, db = _state(request)
    findings = db.list_findings(
        store_id=store_id,
        run_id=run_id,
        severity=severity,
        min_severity=min_severity,
        rule=rule,
        limit=limit,
    )
    return {"findings": findings, "count": len(findings)}


@api_router.get("/findings/{finding_id}", dependencies=[Depends(require_api_key)])
def get_finding(request: Request, finding_id: str) -> dict[str, Any]:
    _, db = _state(request)
    finding = db.get_finding(finding_id)
    if finding is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    return {"finding": finding, "reviews": db.list_finding_reviews(finding_id)}


@api_router.post("/findings/{finding_id}/review", dependencies=[Depends(require_api_key)])
def review_finding(request: Request, finding_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    _, db = _state(request)
    status = str(payload.get("status") or "").strip()
    if status not in REVIEW_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"status must be one of: {', '.join(REVIEW_STATUSES)}",
        )
    reviewer = payload.get("reviewer", "")
    note = payload.get("note", "")
    if not isinstance(reviewer, str) or not isinstance(note, str):
        raise HTTPException(status_code=422, detail="reviewer and note must be strings")
    reviewer = reviewer.strip()
    note = note.strip()
    if len(reviewer) > 128 or len(note) > 1000:
        raise HTTPException(status_code=422, detail="reviewer or note is too long")
    if db.get_finding(finding_id) is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    updated = db.review_finding(finding_id, status, reviewer=reviewer, note=note)
    return {"finding": updated, "reviews": db.list_finding_reviews(finding_id)}


@api_router.get("/findings/{finding_id}/reviews", dependencies=[Depends(require_api_key)])
def list_finding_reviews(request: Request, finding_id: str) -> dict[str, Any]:
    _, db = _state(request)
    if db.get_finding(finding_id) is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    reviews = db.list_finding_reviews(finding_id)
    return {"finding_id": finding_id, "reviews": reviews, "count": len(reviews)}


# ---------------------------------------------------------------------- evidence
@api_router.get("/evidence", dependencies=[Depends(require_api_key)])
def list_evidence(
    request: Request,
    store_id: str | None = None,
    camera_id: str | None = None,
    run_id: str | None = None,
    track_id: int | None = None,
    event_type: str | None = None,
    limit: int = Query(default=200, ge=1, le=2000),
) -> dict[str, Any]:
    _, db = _state(request)
    records = db.list_evidence(
        store_id=store_id,
        camera_id=camera_id,
        run_id=run_id,
        track_id=track_id,
        event_type=event_type,
        limit=limit,
    )
    return {"evidence": [r.to_dict() for r in records], "count": len(records)}


@api_router.get("/evidence/{evidence_id}", dependencies=[Depends(require_api_key)])
def get_evidence(request: Request, evidence_id: str) -> dict[str, Any]:
    _, db = _state(request)
    record = db.get_evidence(evidence_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Evidence not found")
    return {"evidence": record.to_dict()}


@api_router.get("/evidence/{evidence_id}/image", dependencies=[Depends(require_api_key)])
def get_evidence_image(request: Request, evidence_id: str) -> Response:
    settings, db = _state(request)
    manager = EvidenceManager(db, settings)
    try:
        data, record = manager.read_image(evidence_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Evidence not found") from exc
    except EvidenceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f'inline; filename="{record.evidence_id}.jpg"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@api_router.post("/evidence/cleanup", dependencies=[Depends(require_api_key)])
def cleanup_evidence(
    request: Request,
    retention_days: int | None = Query(default=None, ge=0, le=3650),
) -> dict[str, Any]:
    settings, db = _state(request)
    manager = EvidenceManager(db, settings)
    return manager.cleanup(retention_days=retention_days)


# ------------------------------------------------------------------------ alerts
@api_router.get("/alerts", dependencies=[Depends(require_api_key)])
def list_alerts(
    request: Request,
    store_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=200, ge=1, le=2000),
) -> dict[str, Any]:
    _, db = _state(request)
    alerts = db.list_alerts(store_id=store_id, status=status_filter, limit=limit)
    return {"alerts": alerts, "count": len(alerts)}


@api_router.post("/alerts/{alert_id}/ack", dependencies=[Depends(require_api_key)])
def ack_alert(request: Request, alert_id: str) -> dict[str, Any]:
    _, db = _state(request)
    existing = db.get_alert(alert_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    changed = db.ack_alert(alert_id)
    return {
        "alert_id": alert_id,
        "acknowledged": changed,
        "status": db.get_alert(alert_id)["status"],
    }


# ---------------------------------------------------------------------- pipeline
@api_router.post("/pipeline/run", dependencies=[Depends(require_api_key)])
def pipeline_run(request: Request, payload: dict[str, Any]) -> JSONResponse:
    settings, _ = _state(request)
    raw_path = str(payload.get("video_path") or "").strip()
    if not raw_path:
        raise HTTPException(status_code=422, detail="video_path is required")
    store_id = str(payload.get("store_id") or settings.default_store_id).strip()
    camera_id = str(payload.get("camera_id") or settings.default_camera_id).strip()
    video_path = _resolve_video_path(settings, raw_path)
    options: dict[str, Any] = {
        "auto_pos_audit": bool(payload.get("auto_pos_audit", True)),
    }
    if payload.get("max_frames") is not None:
        try:
            max_frames = int(payload["max_frames"])
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="max_frames must be an integer") from exc
        if max_frames < 1:
            raise HTTPException(status_code=422, detail="max_frames must be >= 1")
        options["max_frames"] = max_frames
    if payload.get("fps_override") is not None:
        try:
            fps_override = float(payload["fps_override"])
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail="fps_override must be a number") from exc
        if fps_override <= 0 or fps_override > 240:
            raise HTTPException(status_code=422, detail="fps_override must be in (0, 240]")
        options["fps_override"] = fps_override
    if payload.get("pos_audit_window_seconds") is not None:
        options["pos_audit_window_seconds"] = float(payload["pos_audit_window_seconds"])
    if bool(payload.get("wait", False)):
        pipeline = request.app.state.pipeline_factory()
        result = pipeline.run_video(video_path, store_id, camera_id, **options)
        return JSONResponse(status_code=200, content={"job": None, "result": result.to_dict()})
    try:
        job = request.app.state.jobs.submit(
            video_path=str(video_path), store_id=store_id, camera_id=camera_id, options=options
        )
    except JobQueueFullError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"Retry-After": "2"},
        ) from exc
    return JSONResponse(status_code=202, content={"job": job})


@api_router.get("/pipeline/jobs", dependencies=[Depends(require_api_key)])
def list_jobs(request: Request) -> dict[str, Any]:
    jobs = request.app.state.jobs.list()
    return {"jobs": jobs, "count": len(jobs)}


@api_router.get("/pipeline/jobs/{job_id}", dependencies=[Depends(require_api_key)])
def get_job(request: Request, job_id: str) -> dict[str, Any]:
    job = request.app.state.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job": job}


@api_router.post("/demo/run", dependencies=[Depends(require_api_key)])
def demo_run(request: Request, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    settings, db = _state(request)
    if not settings.demo_allowed:
        raise HTTPException(
            status_code=403,
            detail="Synthetic demo is disabled in production; use real camera/video inputs",
        )
    payload = payload or {}
    store_id = str(payload.get("store_id") or settings.default_store_id).strip()
    camera_id = str(payload.get("camera_id") or settings.default_camera_id).strip()
    try:
        frames = int(payload.get("frames", 40))
        fps = float(payload.get("fps", 10.0))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="frames and fps must be numbers") from exc
    if not (20 <= frames <= 600):
        raise HTTPException(status_code=422, detail="frames must be in [20, 600]")
    if not (0 < fps <= 120):
        raise HTTPException(status_code=422, detail="fps must be in (0, 120]")
    return run_demo(
        settings,
        db,
        store_id=store_id,
        camera_id=camera_id,
        frames=frames,
        fps=fps,
        create_pos=bool(payload.get("create_pos", True)),
        create_restricted_zone=bool(payload.get("create_restricted_zone", False)),
    )


@api_router.get("/readiness", dependencies=[Depends(require_api_key)])
def readiness(request: Request) -> dict[str, Any]:
    settings, db = _state(request)
    report = validate_configuration(
        settings,
        db=db,
        host=request.app.state.bind_host,
        port=request.app.state.bind_port,
    )
    report["statuses"] = readiness_summary(report)
    return report


@api_router.get("/", dependencies=[Depends(require_api_key)])
def api_index() -> dict[str, Any]:
    return {
        "name": "AI Store Assistant API",
        "version": __version__,
        "docs": "/docs",
        "health": "/health",
        "readiness": "/api/readiness",
        "dashboard": "/",
    }


# ---------------------------------------------------------------------- webhooks
def _telegram_help() -> str:
    return (
        "AI Store Assistant commands:\n"
        "/status - system and database status\n"
        "/summary [store_id] - customer, POS and audit summary\n"
        "/alerts [limit] - latest open alerts\n"
        "/ack <alert_id> - acknowledge an alert\n"
        "/zones [store_id] - configured zones\n"
        "/help - this message"
    )


def handle_telegram_text(text: str, db: Database, settings: Settings) -> str:
    parts = text.strip().split()
    command = parts[0].split("@")[0].lower() if parts else ""
    args = parts[1:]
    if command in ("/start", "/help", ""):
        return _telegram_help()
    if command == "/status":
        stats = db.stats()
        open_alerts = len(db.list_alerts(status="open", limit=2000))
        return (
            f"Status: OK\n"
            f"Stores: {stats['stores']} | Cameras: {stats['cameras']} | Zones: {stats['zones']}\n"
            f"Runs: {stats['pipeline_runs']} | Tracks: {stats['visitor_tracks']} | Events: {stats['events']}\n"
            f"Evidence: {stats['evidence']} | POS transactions: {stats['pos_transactions']}\n"
            f"Findings: {stats['audit_findings']} | Open alerts: {open_alerts}"
        )
    if command == "/summary":
        store_id = args[0] if args else settings.default_store_id
        summary = AnalyticsService(db, settings).summary(store_id)
        checkout = summary["checkout"]
        conversion = checkout["conversion_rate"]
        conversion_text = f"{conversion:.1%}" if conversion is not None else "n/a"
        return (
            f"Summary for {store_id}:\n"
            f"Visitors: {summary['unique_visitors']} | Peak occupancy: {summary['peak_occupancy']}\n"
            f"Avg visit: {summary['avg_visit_seconds']:.1f}s | Zone entries: {summary['total_zone_entries']}\n"
            f"Revenue: {summary['pos']['revenue']:.2f} {summary['pos']['currency']} "
            f"({summary['pos']['completed']} completed)\n"
            f"Conversion: {conversion_text} | Findings: {summary['audit']['findings']} | "
            f"Open alerts: {summary['alerts']['open']}"
        )
    if command == "/alerts":
        limit = 5
        if args:
            try:
                limit = max(1, min(20, int(args[0])))
            except ValueError:
                pass
        alerts = db.list_alerts(status="open", limit=limit)
        if not alerts:
            return "No open alerts."
        lines = ["Open alerts:"]
        for alert in alerts:
            lines.append(f"- {alert['alert_id']} [{alert['severity'].upper()}] {alert['rule']}: {alert['message']}")
        return "\n".join(lines)
    if command == "/ack":
        if not args:
            return "Usage: /ack <alert_id>"
        alert_id = args[0]
        existing = db.get_alert(alert_id)
        if existing is None:
            return f"Alert not found: {alert_id}"
        if db.ack_alert(alert_id):
            return f"Alert acknowledged: {alert_id}"
        return f"Alert already acknowledged or not open: {alert_id}"
    if command == "/zones":
        store_id = args[0] if args else settings.default_store_id
        zones = db.list_zones(store_id=store_id)
        if not zones:
            return f"No zones configured for {store_id}."
        lines = [f"Zones for {store_id}:"]
        for zone in zones:
            lines.append(f"- {zone.zone_id} | {zone.name} | {zone.zone_type} | camera={zone.camera_id}")
        return "\n".join(lines)
    return f"Unknown command: {command}\n{_telegram_help()}"


@webhook_router.post("/telegram")
async def telegram_webhook(request: Request) -> dict[str, Any]:
    settings, db = _state(request)
    if not settings.telegram_webhook_secret:
        raise HTTPException(status_code=503, detail="Telegram webhook is not configured")
    provided = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
    if not _header_matches(provided, settings.telegram_webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
    try:
        update = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
    if not isinstance(update, dict):
        raise HTTPException(status_code=400, detail="Invalid Telegram update")
    message = update.get("message") or update.get("edited_message") or {}
    if not isinstance(message, dict):
        message = {}
    text = str(message.get("text") or "")
    chat_id = (message.get("chat") or {}).get("id") if isinstance(message.get("chat"), dict) else None
    if settings.telegram_chat_id and str(chat_id) != settings.telegram_chat_id.strip():
        raise HTTPException(status_code=403, detail="Telegram chat is not authorized")
    reply = handle_telegram_text(text, db, settings)
    delivery = None
    if settings.telegram_bot_token and chat_id is not None:
        notifier = TelegramNotifier(
            settings.telegram_bot_token,
            str(chat_id),
            policy=policy_from_settings(settings),
            timeout=settings.http_timeout_seconds,
        )
        delivery = notifier.send_message(reply, chat_id=str(chat_id)).to_dict()
    return {"ok": True, "reply": reply, "chat_id": chat_id, "delivery": delivery}


@webhook_router.post("/pos")
async def pos_webhook(request: Request) -> JSONResponse:
    """POS webhook authenticated by X-POS-Signature: sha256=<hmac(raw_body)>."""
    settings, db = _state(request)
    if not settings.pos_webhook_secret:
        raise HTTPException(
            status_code=503,
            detail="POS webhook is not configured (set STORE_ASSISTANT_POS_WEBHOOK_SECRET)",
        )
    body = await request.body()
    if len(body) > int(settings.pos_webhook_max_bytes):
        raise HTTPException(status_code=413, detail="POS webhook payload is too large")
    service = PosWebhookService(db, settings)
    try:
        result = service.process(
            body,
            signature=request.headers.get("X-POS-Signature"),
            idempotency_key=request.headers.get("Idempotency-Key"),
        )
    except PosWebhookNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except PosWebhookPayloadTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except PosWebhookAuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except PosWebhookConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PosWebhookPayloadError as exc:
        return JSONResponse(
            status_code=422,
            content={"detail": str(exc), "errors": exc.errors},
        )
    return JSONResponse(status_code=200, content=result)


# --------------------------------------------------------------------------- app
def _format_config_errors(report: dict[str, Any]) -> str:
    lines = [f"{e['component']}.{e['code']}: {e['message']}" for e in report.get("errors", [])]
    return "; ".join(lines) or "configuration validation failed"


def create_app(
    settings: Settings | None = None,
    db: Database | None = None,
    *,
    pipeline_factory: Callable[[], SharedPipeline] | None = None,
    job_manager: PipelineJobManager | None = None,
    max_upload_bytes: int = 10 * 1024 * 1024,
    bind_host: str = "127.0.0.1",
    bind_port: int | None = None,
    validate_production: bool = True,
) -> FastAPI:
    settings = settings or Settings.from_env()
    loopback_bind = str(bind_host or "").strip().lower() in {"127.0.0.1", "localhost", "::1", "testserver"}
    strict_startup = settings.is_production or not loopback_bind
    precheck = validate_configuration(
        settings,
        db=None,
        host=bind_host,
        port=bind_port,
        include_storage=True,
    )
    if validate_production and strict_startup and not precheck["valid"]:
        raise ConfigurationError(f"Invalid startup configuration: {_format_config_errors(precheck)}")
    try:
        settings.ensure_dirs()
    except ValueError as exc:
        raise ConfigurationError(str(exc)) from exc
    if db is None:
        db = Database(settings.db_path)
        db.init_schema()
    report = validate_configuration(settings, db=db, host=bind_host, port=bind_port)
    if validate_production and strict_startup and not report["valid"]:
        raise ConfigurationError(f"Invalid startup configuration: {_format_config_errors(report)}")
    factory = pipeline_factory or _default_pipeline_factory(settings, db)
    app = FastAPI(
        title="AI Store Assistant",
        version=__version__,
        description=(
            "Windows-native store analytics: YOLO person detection, ByteTrack, customer analytics, "
            "POS audit, evidence management, alerts and Telegram/webhook integration."
        ),
    )
    app.state.settings = settings
    app.state.db = db
    app.state.pipeline_factory = factory
    app.state.jobs = job_manager or PipelineJobManager(
        factory,
        db=db,
        max_jobs=settings.job_max_history,
        max_concurrent=settings.job_max_concurrent,
        max_pending=settings.job_max_pending,
    )
    app.state.max_upload_bytes = int(max_upload_bytes)
    app.state.bind_host = bind_host
    app.state.bind_port = bind_port
    app.state.startup_readiness = report
    app.state.yolo_info = None

    @app.middleware("http")
    async def security_and_limits(request: Request, call_next):
        content_length = request.headers.get("content-length")
        try:
            too_big = int(content_length or 0) > int(settings.max_request_bytes)
        except ValueError:
            too_big = False
        if too_big:
            response = JSONResponse(status_code=413, content={"detail": "Request body too large"})
        else:
            response = await call_next(request)
        if request.url.path.startswith(("/api/", "/webhooks/")) or request.url.path == "/health":
            response.headers["Cache-Control"] = "private, no-store"
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.exception_handler(sqlite3.OperationalError)
    async def database_busy_handler(request: Request, exc: sqlite3.OperationalError) -> JSONResponse:
        logger.error("Database operational error on %s: %s", request.url.path, sanitize_text(exc))
        return JSONResponse(
            status_code=503,
            content={"detail": "Database is busy or unavailable; retry later"},
            headers={"Retry-After": "2"},
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Unhandled %s on %s: %s",
            type(exc).__name__,
            request.url.path,
            sanitize_text(exc),
        )
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    app.include_router(api_router)
    app.include_router(webhook_router)

    @app.get("/health", tags=["system"])
    def health(request: Request) -> dict[str, Any]:
        settings_, db_ = _state(request)
        if app.state.yolo_info is None:
            app.state.yolo_info = UltralyticsYoloDetector.availability(settings_.yolo_model_path)
        live_report = validate_configuration(
            settings_,
            db=db_,
            host=app.state.bind_host,
            port=app.state.bind_port,
        )
        # Status stays public. Only clients with API access may see store activity.
        include_stats = not settings_.api_key or _header_matches(request.headers.get("X-API-Key"), settings_.api_key)
        db_ok = db_.ping()
        return {
            "status": "ok" if db_ok else "degraded",
            "version": __version__,
            "time": iso(utcnow()),
            "environment": settings_.environment,
            "mode": live_report["mode"],
            "components": readiness_summary(live_report),
            "config_valid": live_report["valid"],
            "db": db_ok,
            "stats": db_.stats() if include_stats else {},
            "yolo": {k: app.state.yolo_info[k] for k in ("installed", "version", "weights_present")},
            "settings": {"environment": settings_.environment, "demo_allowed": settings_.demo_allowed},
        }

    if DASHBOARD_DIR.is_dir():
        app.mount(
            "/assets",
            StaticFiles(directory=str(DASHBOARD_DIR)),
            name="dashboard-assets",
        )

        @app.get("/", include_in_schema=False)
        def dashboard_index() -> FileResponse:
            return FileResponse(DASHBOARD_DIR / "index.html")

        @app.get("/favicon.ico", include_in_schema=False)
        def favicon() -> Response:
            return Response(status_code=204)

    return app


def __getattr__(name: str) -> Any:
    """Lazily build the module-level app so importing helpers does not start/validate a server."""
    if name == "app":
        return create_app()
    raise AttributeError(name)
