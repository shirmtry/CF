"""Command line interface for AI Store Assistant (Windows-native, D: paths)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from store_assistant import __version__
from store_assistant.alerts.notifier import AlertDispatcher
from store_assistant.config import Settings, is_within_workspace
from store_assistant.demo import run_demo
from store_assistant.detection.yolo import UltralyticsYoloDetector
from store_assistant.domain import utcnow
from store_assistant.evidence.manager import EvidenceManager
from store_assistant.logging_setup import configure_logging, sanitize_text
from store_assistant.pipeline.shared import SharedPipeline
from store_assistant.pos.service import PosService
from store_assistant.readiness import readiness_summary, validate_configuration
from store_assistant.storage.database import Database


def _print_json(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, default=str))


def _prepare(args: argparse.Namespace) -> tuple[Settings, Database]:
    settings = Settings.from_env()
    if getattr(args, "data_dir", None):
        settings.data_dir = Path(args.data_dir)
    settings.ensure_dirs()
    db = Database(settings.db_path)
    db.init_schema()
    return settings, db


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        import psutil

        return bool(psutil.pid_exists(pid))
    except Exception:
        return False


def _read_pid(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="utf-8").strip()
        return int(text) if text else None
    except (OSError, ValueError):
        return None


def _running_pid(settings: Settings) -> int | None:
    pid = _read_pid(settings.pid_file)
    if pid is not None and _pid_alive(pid):
        return pid
    return None


def _write_pid(settings: Settings) -> None:
    settings.pid_file.parent.mkdir(parents=True, exist_ok=True)
    settings.pid_file.write_text(str(os.getpid()), encoding="utf-8")


def _remove_pid(settings: Settings) -> None:
    try:
        if settings.pid_file.exists() and _read_pid(settings.pid_file) == os.getpid():
            settings.pid_file.unlink()
    except OSError:
        pass


def cmd_init_db(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
    _print_json({"db_path": str(settings.db_path), "stats": db.stats(), "settings": settings.public_dict()})
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from store_assistant.api.app import ConfigurationError, create_app

    settings, db = _prepare(args)
    running = _running_pid(settings)
    if running is not None:
        print(f"Error: server already running (pid {running}); stop it first.", file=sys.stderr)
        return 2
    configure_logging(settings, level=args.log_level, stream=True)
    try:
        app = create_app(
            settings,
            db,
            bind_host=args.host,
            bind_port=args.port,
        )
    except ConfigurationError as exc:
        print(f"Configuration error: {sanitize_text(exc)}", file=sys.stderr)
        return 2
    _write_pid(settings)
    try:
        uvicorn.run(
            app,
            host=args.host,
            port=args.port,
            log_level=str(args.log_level).lower(),
            log_config=None,
            timeout_graceful_shutdown=10,
        )
    finally:
        _remove_pid(settings)
    return 0


def cmd_validate_config(args: argparse.Namespace) -> int:
    try:
        settings = Settings.from_env()
    except Exception as exc:
        _print_json(
            {
                "environment": "unknown",
                "mode": "UNKNOWN",
                "valid": False,
                "errors": [
                    {
                        "component": "settings",
                        "code": "settings_load_failed",
                        "message": sanitize_text(f"{type(exc).__name__}: {exc}"),
                    }
                ],
                "warnings": [],
                "components": {},
                "statuses": {},
            }
        )
        return 1
    if args.data_dir:
        settings.data_dir = Path(args.data_dir)
    db: Database | None = None
    setup_error: str | None = None
    try:
        settings.ensure_dirs()
        db = Database(settings.db_path)
        db.init_schema()
    except Exception as exc:
        setup_error = sanitize_text(f"{type(exc).__name__}: {exc}")
    report = validate_configuration(settings, db=db, host=args.host, port=args.port)
    if setup_error:
        report["errors"].append({"component": "startup", "code": "setup_failed", "message": setup_error})
        report["valid"] = False
    report["statuses"] = readiness_summary(report)
    _print_json(report)
    if not report["valid"]:
        return 1
    if args.strict and report["warnings"]:
        return 1
    return 0


def cmd_verify_deployment(args: argparse.Namespace) -> int:
    from store_assistant.hardening import verify_deployment

    settings, _ = _prepare(args)
    report = verify_deployment(
        settings,
        require_weights=not args.allow_missing_weights,
        check_config=True,
    )
    _print_json(report)
    return 0 if report["ok"] else 1


def cmd_backup(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
    if args.output:
        destination = Path(args.output)
    else:
        stamp = utcnow().strftime("%Y%m%d-%H%M%S")
        destination = settings.backups_dir / f"store_assistant-{stamp}.db"
    if not is_within_workspace(destination):
        print("Error: backup destination must stay inside the workspace (D:\\CF).", file=sys.stderr)
        return 2
    result = db.backup_to(destination, overwrite=bool(args.force))
    _print_json(result)
    return 0 if result.get("ok") else 1


def cmd_restore(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    if args.data_dir:
        settings.data_dir = Path(args.data_dir)
    source = Path(args.input)
    if not is_within_workspace(source):
        print("Error: restore source must stay inside the workspace (D:\\CF).", file=sys.stderr)
        return 2
    running = _running_pid(settings)
    if running is not None:
        print(f"Error: stop the server (pid {running}) before restoring the database.", file=sys.stderr)
        return 2
    settings.ensure_dirs()
    db = Database(settings.db_path)
    result = db.restore_from(source)
    db.init_schema()
    _print_json(result)
    return 0 if result.get("integrity") else 1


def cmd_run_video(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
    model_path = Path(args.model) if args.model else settings.yolo_model_path
    detector = UltralyticsYoloDetector(model_path=model_path, settings=settings)
    pipeline = SharedPipeline(
        settings, db, detector, dispatcher=AlertDispatcher.from_settings(settings)
    )
    result = pipeline.run_video(
        args.video,
        args.store_id,
        args.camera_id,
        max_frames=args.max_frames,
        fps_override=args.fps,
        auto_pos_audit=args.auto_pos_audit,
    )
    _print_json(result.to_dict())
    return 0 if result.status != "failed" else 1


def cmd_camera_check(args: argparse.Namespace) -> int:
    from store_assistant.cameras import probe_camera, redact_uri, validate_camera_uri

    valid, reason = validate_camera_uri(args.source)
    output: dict[str, Any] = {"source": redact_uri(args.source), "valid": valid}
    if not valid:
        output.update({"status": "ERROR", "detail": reason})
        _print_json(output)
        return 2
    if args.probe and args.allow_live:
        output.update(probe_camera(args.source, timeout_seconds=args.timeout, allow_live=True))
        _print_json(output)
        return 0 if output.get("status") == "LIVE" else 1
    output.update(
        {
            "status": "NOT_VERIFIABLE",
            "detail": "URL format valid; live connection not attempted (pass --probe --allow-live to probe)",
        }
    )
    _print_json(output)
    return 0


def cmd_run_camera(args: argparse.Namespace) -> int:
    from store_assistant.cameras import redact_uri, validate_camera_uri

    if not args.allow_live:
        print(
            "Error: live camera connection requires explicit --allow-live permission.",
            file=sys.stderr,
        )
        return 2
    valid, reason = validate_camera_uri(args.source)
    if not valid:
        print(f"Error: invalid camera source ({reason}): {redact_uri(args.source)}", file=sys.stderr)
        return 2
    settings, db = _prepare(args)
    model_path = Path(args.model) if args.model else settings.yolo_model_path
    detector = UltralyticsYoloDetector(model_path=model_path, settings=settings)
    pipeline = SharedPipeline(
        settings, db, detector, dispatcher=AlertDispatcher.from_settings(settings)
    )
    result = pipeline.run_camera(
        args.source,
        args.store_id,
        args.camera_id,
        allow_live=True,
        max_frames=args.max_frames,
        auto_pos_audit=args.auto_pos_audit,
        queue_size=args.queue_size,
    )
    _print_json(result.to_dict())
    return 0 if result.status != "failed" else 1


def cmd_demo(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
    if not settings.demo_allowed:
        print("Error: synthetic demo is disabled in production.", file=sys.stderr)
        return 2
    output = run_demo(
        settings,
        db,
        store_id=args.store_id,
        camera_id=args.camera_id,
        frames=args.frames,
        fps=args.fps,
        create_pos=not args.no_pos,
        create_restricted_zone=args.restricted,
    )
    _print_json(output)
    return 0


def cmd_import_pos(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
    content = Path(args.file).read_bytes()
    result = PosService(db, settings).import_csv(content, args.store_id, default_currency=args.currency)
    _print_json(result.to_dict())
    return 0


def cmd_audit_pos(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
    service = PosService(db, settings)
    findings = service.audit_store(
        args.store_id,
        run_id=args.run_id,
        camera_id=args.camera_id,
        window_seconds=args.window_seconds,
        dispatcher=AlertDispatcher.from_settings(settings),
        dispatch_alerts=not args.no_dispatch,
    )
    verifiability = service.assess_verifiability(
        args.store_id,
        run_id=args.run_id,
        camera_id=args.camera_id,
        window_seconds=args.window_seconds,
    )
    _print_json(
        {
            "findings": [f.to_dict() for f in findings],
            "count": len(findings),
            "verifiability": verifiability,
        }
    )
    return 0


def cmd_cleanup_evidence(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
    result = EvidenceManager(db, settings).cleanup(retention_days=args.retention_days)
    _print_json(result)
    return 0


def cmd_jobs(args: argparse.Namespace) -> int:
    _, db = _prepare(args)
    rows = db.list_jobs(limit=args.limit, status=args.status)
    jobs = [{key: row.get(key) for key in (
        "job_id", "store_id", "camera_id", "video_path", "status",
        "created_at", "started_at", "finished_at", "run_id", "result", "error",
    )} for row in rows]
    _print_json({"jobs": jobs, "count": len(jobs), "counts": db.job_counts()})
    return 0


def cmd_benchmark(args: argparse.Namespace) -> int:
    from store_assistant.benchmarks.benchmark import (
        run_benchmark,
        run_evidence_benchmark,
        run_full_benchmark,
        run_queue_benchmark,
        run_stability_benchmark,
    )

    settings, _db = _prepare(args)
    output = Path(args.output) if args.output else None
    if args.suite == "full":
        report = run_full_benchmark(
            settings,
            pipeline_frames=args.frames,
            queue_frames=args.queue_frames,
            evidence_snapshots=args.evidence_snapshots,
            stability_frames=args.stability_frames,
            model_path=args.model,
            output=output,
        )
    elif args.suite == "queue":
        report = run_queue_benchmark(settings, frames=args.frames, output=output)
    elif args.suite == "evidence":
        report = run_evidence_benchmark(settings, snapshots=args.evidence_snapshots, output=output)
    elif args.suite == "stability":
        report = run_stability_benchmark(settings, frames=args.stability_frames, output=output)
    else:
        report = run_benchmark(
            settings,
            frames=args.frames,
            fps=args.fps,
            model_path=args.model,
            detector=args.detector,
            output=output,
        )
    _print_json(report)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="store-assistant",
        description="AI Store Assistant — camera analytics, POS audit and evidence (Windows-native, D: workspace).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--data-dir", default=None, help="Override data directory (must stay on D:).")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init-db", help="Create SQLite schema and print stats.")
    p.set_defaults(func=cmd_init_db)

    p = sub.add_parser("serve", help="Run the FastAPI server + dashboard.")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--log-level", default="info")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("validate-config", help="Validate configuration/readiness for the current environment.")
    p.add_argument("--host", default="127.0.0.1", help="Bind host that will be used by serve.")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--strict", action="store_true", help="Exit non-zero when warnings are present.")
    p.set_defaults(func=cmd_validate_config)

    p = sub.add_parser(
        "verify-deployment",
        help="Verify workspace paths, pinned dependencies, model hash, DB integrity, disk and config.",
    )
    p.add_argument(
        "--allow-missing-weights",
        action="store_true",
        help="Report missing model weights as NOT_VERIFIABLE instead of failure.",
    )
    p.set_defaults(func=cmd_verify_deployment)

    p = sub.add_parser("backup", help="Create a consistent SQLite backup (online backup API).")
    p.add_argument("--output", default=None, help="Destination .db path inside D:\\CF (default data/backups).")
    p.add_argument("--force", action="store_true", help="Overwrite an existing backup file.")
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser("restore", help="Restore the SQLite database from a validated backup (server must be stopped).")
    p.add_argument("--input", required=True, help="Backup .db path inside D:\\CF.")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("run-video", help="Run the YOLO + ByteTrack + analytics pipeline on a video.")
    p.add_argument("--video", required=True)
    p.add_argument("--store-id", default="store-1")
    p.add_argument("--camera-id", default="cam-1")
    p.add_argument("--model", default=None, help="Path to YOLO weights (default models/yolov8n.pt).")
    p.add_argument("--max-frames", type=int, default=None)
    p.add_argument("--fps", type=float, default=None, help="Override source FPS.")
    p.add_argument("--auto-pos-audit", action="store_true")
    p.set_defaults(func=cmd_run_video)

    p = sub.add_parser(
        "camera-check",
        help="Validate a camera/RTSP URL; never connects unless --probe and --allow-live are given.",
    )
    p.add_argument("--source", required=True)
    p.add_argument("--probe", action="store_true")
    p.add_argument("--allow-live", action="store_true")
    p.add_argument("--timeout", type=float, default=5.0)
    p.set_defaults(func=cmd_camera_check)

    p = sub.add_parser("run-camera", help="Run the pipeline on a live camera/RTSP source (requires --allow-live).")
    p.add_argument("--source", required=True)
    p.add_argument("--store-id", default="store-1")
    p.add_argument("--camera-id", default="cam-1")
    p.add_argument("--model", default=None)
    p.add_argument("--max-frames", type=int, default=None)
    p.add_argument("--auto-pos-audit", action="store_true")
    p.add_argument("--queue-size", type=int, default=None)
    p.add_argument("--allow-live", action="store_true")
    p.set_defaults(func=cmd_run_camera)

    p = sub.add_parser("demo", help="Run the synthetic demo (explicitly simulated, not real YOLO).")
    p.add_argument("--store-id", default="store-1")
    p.add_argument("--camera-id", default="cam-1")
    p.add_argument("--frames", type=int, default=40)
    p.add_argument("--fps", type=float, default=10.0)
    p.add_argument("--no-pos", action="store_true", help="Do not create demo POS transactions (audit will flag checkout without transaction).")
    p.add_argument("--restricted", action="store_true", help="Add a restricted zone crossed by the demo visitor.")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("import-pos", help="Import a POS CSV export.")
    p.add_argument("--file", required=True)
    p.add_argument("--store-id", required=True)
    p.add_argument("--currency", default="VND")
    p.set_defaults(func=cmd_import_pos)

    p = sub.add_parser("audit-pos", help="Run POS audit + video correlation against stored data.")
    p.add_argument("--store-id", required=True)
    p.add_argument("--run-id", default=None)
    p.add_argument("--camera-id", default=None)
    p.add_argument("--window-seconds", type=float, default=None)
    p.add_argument("--no-dispatch", action="store_true")
    p.set_defaults(func=cmd_audit_pos)

    p = sub.add_parser("cleanup-evidence", help="Delete evidence older than the retention period.")
    p.add_argument("--retention-days", type=int, default=None)
    p.set_defaults(func=cmd_cleanup_evidence)

    p = sub.add_parser("jobs", help="List persisted background pipeline jobs.")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--status", default=None, choices=["queued", "running", "completed", "failed"])
    p.set_defaults(func=cmd_jobs)

    p = sub.add_parser("benchmark", help="Run performance benchmarks (synthetic pipeline, YOLO CPU, queue, evidence, stability).")
    p.add_argument("--suite", choices=["pipeline", "full", "queue", "evidence", "stability"], default="pipeline")
    p.add_argument("--frames", type=int, default=60)
    p.add_argument("--fps", type=float, default=15.0)
    p.add_argument("--model", default=None)
    p.add_argument("--detector", choices=["synthetic", "yolo"], default="synthetic")
    p.add_argument("--queue-frames", type=int, default=200)
    p.add_argument("--evidence-snapshots", type=int, default=20)
    p.add_argument("--stability-frames", type=int, default=400)
    p.add_argument("--output", default=None)
    p.set_defaults(func=cmd_benchmark)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"Error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
