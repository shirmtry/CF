"""Performance benchmark for the shared pipeline (synthetic frames, optional YOLO)."""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np

from store_assistant.alerts.notifier import AlertDispatcher
from store_assistant.config import Settings
from store_assistant.demo import DemoPersonDetector, demo_frame_factory, demo_zones
from store_assistant.detection.yolo import UltralyticsYoloDetector
from store_assistant.domain import iso, utcnow
from store_assistant.evidence.manager import EvidenceManager
from store_assistant.ingestion.frame_source import SyntheticFrameSource
from store_assistant.pipeline.shared import SharedPipeline
from store_assistant.storage.database import Database


def run_benchmark(
    settings: Settings | None = None,
    *,
    frames: int = 60,
    fps: float = 15.0,
    model_path: str | Path | None = None,
    detector: str = "synthetic",
    output: str | Path | None = None,
    keep_temp: bool = False,
) -> dict[str, Any]:
    if frames < 1:
        raise ValueError("frames must be >= 1")
    settings = settings or Settings.from_env()
    settings.ensure_dirs()
    bench_id = uuid4().hex[:8]
    bench_root = settings.data_dir / "benchmarks" / f"bench_{bench_id}"
    bench_root.mkdir(parents=True, exist_ok=True)
    try:
        bench_db = Database(bench_root / "bench.db")
        bench_db.init_schema()
        evidence = EvidenceManager(bench_db, settings, root=bench_root / "evidence")
        # Keep a fixed smooth walking path (40 frames) so tracking is identical
        # regardless of how many benchmark frames are measured.
        path_frames = 40
        warmup_done = False
        if detector == "synthetic":
            det = DemoPersonDetector(frames=path_frames, width=640, height=360)
        elif detector == "yolo":
            path = Path(model_path) if model_path else settings.yolo_model_path
            det = UltralyticsYoloDetector(model_path=path, settings=settings)
            # Load weights / warm up inference outside the measured pipeline run.
            det.detect(np.zeros((360, 640, 3), dtype=np.uint8))
            warmup_done = True
        else:
            raise ValueError("detector must be 'synthetic' or 'yolo'")
        for zone in demo_zones("bench-store", "bench-cam"):
            bench_db.upsert_zone(zone)
        pipeline = SharedPipeline(
            settings,
            bench_db,
            det,
            evidence=evidence,
            dispatcher=AlertDispatcher(),
        )
        pipeline.record_frame_timings = True
        source = SyntheticFrameSource(
            frame_count=frames,
            fps=fps,
            width=640,
            height=360,
            frame_factory=demo_frame_factory(path_frames, 640, 360),
            source_name=f"benchmark-{detector}",
        )
        wall_start = time.perf_counter()
        result = pipeline.run_source(source, "bench-store", "bench-cam")
        wall_seconds = time.perf_counter() - wall_start
        metrics = result.metrics
        p95 = float(metrics.get("frame_ms_p95") or 0.0)
        report: dict[str, Any] = {
            "benchmark": "shared-pipeline",
            "simulation": detector == "synthetic",
            "detector": detector,
            "detector_name": det.name,
            "warmup": warmup_done,
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "timestamp": iso(utcnow()),
            "frames": frames,
            "fps_target": fps,
            "status": result.status,
            "wall_seconds": round(wall_seconds, 4),
            "frames_per_second": round(frames / wall_seconds, 2) if wall_seconds > 0 else None,
            "pipeline_fps_processed": round(result.fps_processed, 2),
            "avg_frame_ms": metrics.get("avg_frame_ms"),
            "frame_ms_p50": metrics.get("frame_ms_p50"),
            "frame_ms_p95": metrics.get("frame_ms_p95"),
            "frame_ms_max": metrics.get("frame_ms_max"),
            "detect_ms_total": metrics.get("detect_ms_total"),
            "track_ms_total": metrics.get("track_ms_total"),
            "analytics_ms_total": metrics.get("analytics_ms_total"),
            "detections": result.detections,
            "tracks": result.tracks,
            "events": result.events,
            "evidence_count": result.evidence_count,
            "errors": list(result.errors),
            "thresholds": {
                "p95_frame_ms_target": 50.0,
                "p95_ok": p95 <= 50.0 if result.frames_processed else False,
            },
        }
        if output:
            output_path = Path(output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            report["output"] = str(output_path)
        return report
    finally:
        if not keep_temp:
            shutil.rmtree(bench_root, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark AI Store Assistant shared pipeline.")
    parser.add_argument("--frames", type=int, default=60)
    parser.add_argument("--fps", type=float, default=15.0)
    parser.add_argument("--detector", choices=["synthetic", "yolo"], default="synthetic")
    parser.add_argument("--model", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args(argv)
    report = run_benchmark(
        frames=args.frames,
        fps=args.fps,
        detector=args.detector,
        model_path=args.model,
        output=args.output,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
