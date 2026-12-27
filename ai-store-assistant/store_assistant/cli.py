"""Command line interface for AI Store Assistant (Windows-native, D: paths)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from store_assistant import __version__
from store_assistant.alerts.notifier import AlertDispatcher
from store_assistant.config import Settings
from store_assistant.demo import run_demo
from store_assistant.detection.yolo import UltralyticsYoloDetector
from store_assistant.evidence.manager import EvidenceManager
from store_assistant.pipeline.shared import SharedPipeline
from store_assistant.pos.service import PosService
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


def cmd_init_db(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
    _print_json({"db_path": str(settings.db_path), "stats": db.stats(), "settings": settings.public_dict()})
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from store_assistant.api.app import create_app

    settings, db = _prepare(args)
    app = create_app(settings, db)
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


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


def cmd_demo(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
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
    findings = PosService(db, settings).audit_store(
        args.store_id,
        run_id=args.run_id,
        camera_id=args.camera_id,
        window_seconds=args.window_seconds,
        dispatcher=AlertDispatcher.from_settings(settings),
        dispatch_alerts=not args.no_dispatch,
    )
    _print_json({"findings": [f.to_dict() for f in findings], "count": len(findings)})
    return 0


def cmd_cleanup_evidence(args: argparse.Namespace) -> int:
    settings, db = _prepare(args)
    result = EvidenceManager(db, settings).cleanup(retention_days=args.retention_days)
    _print_json(result)
    return 0


def cmd_benchmark(args: argparse.Namespace) -> int:
    from store_assistant.benchmarks.benchmark import run_benchmark

    settings, db = _prepare(args)
    report = run_benchmark(
        settings,
        db,
        frames=args.frames,
        fps=args.fps,
        model_path=args.model,
        detector=args.detector,
        output=Path(args.output) if args.output else None,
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

    p = sub.add_parser("run-video", help="Run the YOLO + ByteTrack + analytics pipeline on a video.")
    p.add_argument("--video", required=True)
    p.add_argument("--store-id", default="store-1")
    p.add_argument("--camera-id", default="cam-1")
    p.add_argument("--model", default=None, help="Path to YOLO weights (default models/yolov8n.pt).")
    p.add_argument("--max-frames", type=int, default=None)
    p.add_argument("--fps", type=float, default=None, help="Override source FPS.")
    p.add_argument("--auto-pos-audit", action="store_true")
    p.set_defaults(func=cmd_run_video)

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

    p = sub.add_parser("benchmark", help="Run performance benchmark on synthetic frames.")
    p.add_argument("--frames", type=int, default=60)
    p.add_argument("--fps", type=float, default=15.0)
    p.add_argument("--model", default=None)
    p.add_argument("--detector", choices=["synthetic", "yolo"], default="synthetic")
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
