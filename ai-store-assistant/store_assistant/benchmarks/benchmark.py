"""Performance benchmarks: shared pipeline, YOLO CPU, bounded queue, evidence, stability.

Synthetic/scripted numbers are always labelled separately from real YOLOv8n CPU
inference. A 50 ms p95 target is only reported against the synthetic pipeline;
real YOLO CPU results are never claimed to meet it unless the measurement does.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import shutil
import sys
import time
import tracemalloc
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

import numpy as np

from store_assistant.alerts.notifier import AlertDispatcher
from store_assistant.config import Settings
from store_assistant.demo import DemoPersonDetector, demo_frame_factory, demo_zones
from store_assistant.detection.yolo import UltralyticsYoloDetector
from store_assistant.domain import FramePacket, iso, utcnow
from store_assistant.evidence.manager import EvidenceManager
from store_assistant.ingestion.frame_source import FrameSource, QueuedFrameSource, SyntheticFrameSource
from store_assistant.pipeline.shared import SharedPipeline
from store_assistant.storage.database import Database

FRAME_WIDTH = 640
FRAME_HEIGHT = 360


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * fraction))))
    return round(ordered[index], 3)


def _resources_snapshot() -> dict[str, Any]:
    data: dict[str, Any] = {
        "cpu_count": os.cpu_count(),
        "process_cpu_time_s": round(time.process_time(), 4),
    }
    try:
        import psutil

        proc = psutil.Process()
        memory = proc.memory_info()
        data["rss_mb"] = round(memory.rss / 1048576, 2)
        data["vms_mb"] = round(memory.vms / 1048576, 2)
        peak = getattr(memory, "peak_wset", None)
        if peak:
            data["peak_rss_mb"] = round(peak / 1048576, 2)
        data["psutil_version"] = psutil.__version__
    except Exception:  # pragma: no cover - psutil is present in requirements
        data["rss_mb"] = None
    if tracemalloc.is_tracing():
        current, peak = tracemalloc.get_traced_memory()
        data["traced_current_mb"] = round(current / 1048576, 3)
        data["traced_peak_mb"] = round(peak / 1048576, 3)
    return data


def _resource_delta(before: dict[str, Any], after: dict[str, Any], wall_seconds: float) -> dict[str, Any]:
    cpu_delta = round(float(after["process_cpu_time_s"]) - float(before["process_cpu_time_s"]), 4)
    rss_before = before.get("rss_mb")
    rss_after = after.get("rss_mb")
    rss_delta = (
        round(float(rss_after) - float(rss_before), 2)
        if rss_before is not None and rss_after is not None
        else None
    )
    data: dict[str, Any] = {
        "cpu_count": os.cpu_count(),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "process_cpu_time_s": cpu_delta,
        "cpu_utilization_percent": round(100.0 * cpu_delta / wall_seconds, 1) if wall_seconds > 0 else None,
        "rss_before_mb": rss_before,
        "rss_after_mb": rss_after,
        "rss_delta_mb": rss_delta,
        "peak_rss_mb": after.get("peak_rss_mb"),
    }
    if "traced_peak_mb" in after:
        data["traced_peak_mb"] = after["traced_peak_mb"]
    return data


def _write_output(report: dict[str, Any], output: str | Path | None) -> None:
    if not output:
        return
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["output"] = str(output_path)


def _bench_root(settings: Settings, name: str) -> Path:
    settings.ensure_dirs()
    root = settings.data_dir / "benchmarks" / f"bench_{name}_{uuid4().hex[:8]}"
    root.mkdir(parents=True, exist_ok=True)
    return root


# --------------------------------------------------------------------- pipeline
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
        device_used = "n/a"
        if detector == "synthetic":
            det = DemoPersonDetector(frames=path_frames, width=FRAME_WIDTH, height=FRAME_HEIGHT)
        elif detector == "yolo":
            path = Path(model_path) if model_path else settings.yolo_model_path
            device_used = settings.yolo_device
            det = UltralyticsYoloDetector(model_path=path, settings=settings)
            # Load weights / warm up inference outside the measured pipeline run.
            det.detect(np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8))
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
            width=FRAME_WIDTH,
            height=FRAME_HEIGHT,
            frame_factory=demo_frame_factory(path_frames, FRAME_WIDTH, FRAME_HEIGHT),
            source_name=f"benchmark-{detector}",
        )
        resources_before = _resources_snapshot()
        wall_start = time.perf_counter()
        result = pipeline.run_source(source, "bench-store", "bench-cam")
        wall_seconds = time.perf_counter() - wall_start
        resources_after = _resources_snapshot()
        metrics = result.metrics
        p95 = float(metrics.get("frame_ms_p95") or 0.0)
        report: dict[str, Any] = {
            "benchmark": "shared-pipeline",
            "simulation": detector == "synthetic",
            "source_type": "synthetic",
            "detector": detector,
            "detector_name": det.name,
            "device_used": device_used,
            "data_mode": metrics.get("data_mode"),
            "warmup": warmup_done,
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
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
            "ingestion": metrics.get("ingestion", {}),
            "resources": _resource_delta(resources_before, resources_after, wall_seconds),
            "errors": list(result.errors),
            "thresholds": {
                "p95_frame_ms_target": 50.0,
                "p95_ok": p95 <= 50.0 if result.frames_processed else False,
                "applies_to": "synthetic_scripted_pipeline_only"
                if detector == "synthetic"
                else "not_claimed_for_yolo_cpu_inference",
                "note": (
                    "The 50 ms p95 target is only evaluated for the synthetic/scripted pipeline. "
                    "Real YOLOv8n CPU inference latency is reported as measured and is not assumed "
                    "to meet 50 ms."
                ),
            },
        }
        _write_output(report, output)
        return report
    finally:
        if not keep_temp:
            shutil.rmtree(bench_root, ignore_errors=True)


# ------------------------------------------------------------------ frame queue
class _PacedSource(FrameSource):
    """Live-like streaming source: one synthetic frame every ``interval_ms``."""

    def __init__(
        self,
        *,
        frame_count: int,
        interval_ms: float,
        width: int = FRAME_WIDTH,
        height: int = FRAME_HEIGHT,
        source_name: str = "benchmark-queue",
    ) -> None:
        self.source_name = source_name
        self._frame_count = int(frame_count)
        self._interval_s = max(0.0, float(interval_ms) / 1000.0)
        self._frame = np.zeros((height, width, 3), dtype=np.uint8)
        self._frame[:, :] = (20, 30, 40)
        self._index = 0
        self._opened = False
        self._start = utcnow()
        self._fps = 1000.0 / float(interval_ms) if interval_ms > 0 else 0.0

    @property
    def fps(self) -> float:
        return self._fps

    @property
    def is_live(self) -> bool:
        return True

    def open(self) -> None:
        self._opened = True
        self._index = 0
        self._start = utcnow()

    def read(self) -> FramePacket | None:
        if not self._opened:
            raise RuntimeError("source not open")
        if self._index >= self._frame_count:
            return None
        if self._interval_s > 0:
            time.sleep(self._interval_s)
        packet = FramePacket(
            frame_index=self._index,
            timestamp=self._start + timedelta(seconds=self._index / self._fps if self._fps else 0.0),
            frame=self._frame,
            fps=self._fps,
        )
        self._index += 1
        return packet

    def close(self) -> None:
        self._opened = False


def run_queue_benchmark(
    settings: Settings | None = None,
    *,
    frames: int = 200,
    queue_size: int = 8,
    interval_ms: float = 2.0,
    consumer_delay_ms: float = 3.0,
    width: int = FRAME_WIDTH,
    height: int = FRAME_HEIGHT,
    output: str | Path | None = None,
) -> dict[str, Any]:
    if frames < 1 or queue_size < 1:
        raise ValueError("frames and queue_size must be >= 1")
    settings = settings or Settings.from_env()
    settings.ensure_dirs()
    inner = _PacedSource(
        frame_count=frames, interval_ms=interval_ms, width=width, height=height
    )
    queued = QueuedFrameSource(
        inner,
        maxsize=queue_size,
        drop_oldest=True,
        read_timeout=max(5.0, interval_ms / 1000.0 * 20),
    )
    consumer_ms: list[float] = []
    frames_consumed = 0
    resources_before = _resources_snapshot()
    wall_start = time.perf_counter()
    queued.open()
    try:
        while True:
            t0 = time.perf_counter()
            packet = queued.read()
            if packet is None:
                break
            frames_consumed += 1
            if consumer_delay_ms > 0:
                time.sleep(consumer_delay_ms / 1000.0)
            consumer_ms.append((time.perf_counter() - t0) * 1000.0)
    finally:
        queued.close()
    wall_seconds = time.perf_counter() - wall_start
    resources_after = _resources_snapshot()
    stats = queued.stats_dict()
    report: dict[str, Any] = {
        "benchmark": "bounded-frame-queue",
        "status": "completed" if frames_consumed > 0 else "failed",
        "simulation": True,
        "source_type": "synthetic-paced-stream",
        "data_mode": "SIMULATION",
        "frames_produced": frames,
        "frames_consumed": frames_consumed,
        "dropped_frames": stats["dropped_frames"],
        "queue_maxsize": queue_size,
        "max_queue_depth": stats["max_queue_depth"],
        "queue_depth_final": stats["queue_depth"],
        "drop_policy": "drop_oldest",
        "producer_interval_ms": interval_ms,
        "consumer_delay_ms": consumer_delay_ms,
        "queue_latency_ms_p50": stats["queue_latency_ms_p50"],
        "queue_latency_ms_p95": stats["queue_latency_ms_p95"],
        "queue_latency_ms_max": stats["queue_latency_ms_max"],
        "consumer_ms_p50": _percentile(consumer_ms, 0.50),
        "consumer_ms_p95": _percentile(consumer_ms, 0.95),
        "clean_shutdown": stats["clean_shutdown"],
        "reader_alive": stats["reader_alive"],
        "wall_seconds": round(wall_seconds, 4),
        "frames_per_second_consumed": round(frames_consumed / wall_seconds, 2) if wall_seconds > 0 else None,
        "ingestion": stats,
        "resources": _resource_delta(resources_before, resources_after, wall_seconds),
        "timestamp": iso(utcnow()),
    }
    _write_output(report, output)
    return report


# --------------------------------------------------------------------- evidence
def run_evidence_benchmark(
    settings: Settings | None = None,
    *,
    snapshots: int = 20,
    width: int = FRAME_WIDTH,
    height: int = FRAME_HEIGHT,
    output: str | Path | None = None,
    keep_temp: bool = False,
) -> dict[str, Any]:
    if snapshots < 1:
        raise ValueError("snapshots must be >= 1")
    settings = settings or Settings.from_env()
    bench_root = _bench_root(settings, "evidence")
    try:
        db = Database(bench_root / "evidence_bench.db")
        db.init_schema()
        import cv2

        manager = EvidenceManager(db, settings, root=bench_root / "evidence")
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[:, :] = (30, 40, 50)
        cv2.rectangle(
            frame,
            (int(width * 0.2), int(height * 0.2)),
            (int(width * 0.45), int(height * 0.85)),
            (180, 120, 60),
            -1,
        )
        for x in range(0, width, max(1, width // 12)):
            cv2.line(frame, (x, 0), (x, height), (60, 70, 80), 1)
        base_time = utcnow()
        write_ms: list[float] = []
        read_ms: list[float] = []
        total_bytes = 0
        resources_before = _resources_snapshot()
        wall_start = time.perf_counter()
        for index in range(snapshots):
            t0 = time.perf_counter()
            record = manager.save_snapshot(
                frame,
                store_id="bench-store",
                camera_id="bench-cam",
                run_id="bench-run",
                track_id=index,
                event_type="visit_start",
                timestamp=base_time + timedelta(seconds=index),
            )
            write_ms.append((time.perf_counter() - t0) * 1000.0)
            total_bytes += manager.resolve_path(record.image_path).stat().st_size
            t1 = time.perf_counter()
            manager.read_image(record.evidence_id)
            read_ms.append((time.perf_counter() - t1) * 1000.0)
        wall_seconds = time.perf_counter() - wall_start
        resources_after = _resources_snapshot()
        report: dict[str, Any] = {
            "benchmark": "evidence-export",
            "status": "completed",
            "simulation": True,
            "source_type": "synthetic",
            "snapshots": snapshots,
            "frame_width": width,
            "frame_height": height,
            "total_bytes": total_bytes,
            "avg_bytes": round(total_bytes / snapshots, 1),
            "total_ms": round(wall_seconds * 1000.0, 2),
            "snapshot_ms_p50": _percentile(write_ms, 0.50),
            "snapshot_ms_p95": _percentile(write_ms, 0.95),
            "snapshot_ms_max": _percentile(write_ms, 1.0),
            "read_ms_p50": _percentile(read_ms, 0.50),
            "read_ms_p95": _percentile(read_ms, 0.95),
            "snapshots_per_second": round(snapshots / wall_seconds, 2) if wall_seconds > 0 else None,
            "resources": _resource_delta(resources_before, resources_after, wall_seconds),
            "timestamp": iso(utcnow()),
        }
        _write_output(report, output)
        return report
    finally:
        if not keep_temp:
            shutil.rmtree(bench_root, ignore_errors=True)


# -------------------------------------------------------------------- stability
class _SamplingSource(FrameSource):
    def __init__(self, inner: FrameSource, *, sample_every: int, sampler: Callable[[], dict[str, Any]]):
        self.inner = inner
        self.source_name = getattr(inner, "source_name", "sampling")
        self._sample_every = max(1, int(sample_every))
        self._sampler = sampler
        self._count = 0
        self.samples: list[dict[str, Any]] = []

    @property
    def fps(self) -> float:
        return float(self.inner.fps)

    def open(self) -> None:
        self.inner.open()

    def read(self) -> FramePacket | None:
        packet = self.inner.read()
        if packet is not None:
            self._count += 1
            if self._count % self._sample_every == 0:
                sample = {"frame": self._count}
                sample.update(self._sampler())
                self.samples.append(sample)
        return packet

    def close(self) -> None:
        self.inner.close()


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def run_stability_benchmark(
    settings: Settings | None = None,
    *,
    frames: int = 600,
    fps: float = 15.0,
    sample_interval: int = 100,
    width: int = FRAME_WIDTH,
    height: int = FRAME_HEIGHT,
    output: str | Path | None = None,
    keep_temp: bool = False,
) -> dict[str, Any]:
    if frames < 2:
        raise ValueError("frames must be >= 2")
    settings = settings or Settings.from_env()
    bench_root = _bench_root(settings, "stability")
    try:
        db = Database(bench_root / "stability.db")
        db.init_schema()
        evidence = EvidenceManager(db, settings, root=bench_root / "evidence")
        for zone in demo_zones("bench-store", "bench-cam"):
            db.upsert_zone(zone)
        detector = DemoPersonDetector(frames=40, width=width, height=height)
        pipeline = SharedPipeline(
            settings,
            db,
            detector,
            evidence=evidence,
            dispatcher=AlertDispatcher(),
        )
        pipeline.record_frame_timings = True
        inner = SyntheticFrameSource(
            frame_count=frames,
            fps=fps,
            width=width,
            height=height,
            frame_factory=demo_frame_factory(40, width, height),
            source_name="benchmark-stability",
        )

        def sampler() -> dict[str, Any]:
            snap = _resources_snapshot()
            snap.pop("process_cpu_time_s", None)
            return snap

        source = _SamplingSource(inner, sample_every=sample_interval, sampler=sampler)
        gc.collect()
        tracemalloc.start()
        resources_before = _resources_snapshot()
        wall_start = time.perf_counter()
        try:
            result = pipeline.run_source(source, "bench-store", "bench-cam")
            wall_seconds = time.perf_counter() - wall_start
            traced_current, traced_peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        resources_after = _resources_snapshot()
        samples = source.samples
        warmup_index = 1 if len(samples) >= 3 else 0
        if samples:
            start_sample = samples[warmup_index]
            end_sample = samples[-1]
            rss_growth = (
                round(float(end_sample["rss_mb"]) - float(start_sample["rss_mb"]), 2)
                if end_sample.get("rss_mb") is not None and start_sample.get("rss_mb") is not None
                else None
            )
            traced_growth = (
                round(float(end_sample["traced_current_mb"]) - float(start_sample["traced_current_mb"]), 3)
                if end_sample.get("traced_current_mb") is not None
                and start_sample.get("traced_current_mb") is not None
                else None
            )
        else:
            rss_growth = traced_growth = None
        rss_limit = 25.0
        traced_limit = 8.0
        growth_ok = True
        if rss_growth is not None and rss_growth > rss_limit:
            growth_ok = False
        if traced_growth is not None and traced_growth > traced_limit:
            growth_ok = False
        metrics = result.metrics
        report: dict[str, Any] = {
            "benchmark": "long-running-stability",
            "status": result.status,
            "simulation": True,
            "source_type": "synthetic",
            "data_mode": metrics.get("data_mode"),
            "frames": frames,
            "frames_processed": result.frames_processed,
            "fps_target": fps,
            "sample_interval": sample_interval,
            "wall_seconds": round(wall_seconds, 4),
            "frames_per_second": round(result.frames_processed / wall_seconds, 2) if wall_seconds > 0 else None,
            "avg_frame_ms": metrics.get("avg_frame_ms"),
            "frame_ms_p50": metrics.get("frame_ms_p50"),
            "frame_ms_p95": metrics.get("frame_ms_p95"),
            "frame_ms_max": metrics.get("frame_ms_max"),
            "tracks": result.tracks,
            "events": result.events,
            "evidence_count": result.evidence_count,
            "evidence_dir_bytes": _dir_size(bench_root / "evidence"),
            "db_bytes": (bench_root / "stability.db").stat().st_size if (bench_root / "stability.db").exists() else 0,
            "samples": samples,
            "rss_growth_mb_after_warmup": rss_growth,
            "traced_growth_mb_after_warmup": traced_growth,
            "traced_peak_mb": round(traced_peak / 1048576, 3),
            "traced_current_end_mb": round(traced_current / 1048576, 3),
            "memory_growth_ok": growth_ok,
            "memory_thresholds_mb": {"rss_growth": rss_limit, "traced_growth": traced_limit},
            "resources": _resource_delta(resources_before, resources_after, wall_seconds),
            "errors": list(result.errors),
            "timestamp": iso(utcnow()),
        }
        _write_output(report, output)
        return report
    finally:
        if not keep_temp:
            shutil.rmtree(bench_root, ignore_errors=True)


# ------------------------------------------------------------------- full suite
def run_full_benchmark(
    settings: Settings | None = None,
    *,
    pipeline_frames: int = 60,
    queue_frames: int = 200,
    evidence_snapshots: int = 20,
    stability_frames: int = 400,
    stability_sample_interval: int = 50,
    width: int = FRAME_WIDTH,
    height: int = FRAME_HEIGHT,
    model_path: str | Path | None = None,
    include_yolo: bool = True,
    output: str | Path | None = None,
) -> dict[str, Any]:
    settings = settings or Settings.from_env()
    settings.ensure_dirs()
    cuda_available: bool | None = None
    torch_version: str | None = None
    try:
        import torch

        torch_version = torch.__version__
        cuda_available = bool(torch.cuda.is_available())
    except Exception:
        cuda_available = None
    report: dict[str, Any] = {
        "benchmark": "full-suite",
        "timestamp": iso(utcnow()),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
        "torch_version": torch_version,
        "cuda_available": cuda_available,
        "cuda_claimed": False,
        "configuration": {
            "pipeline_frames": pipeline_frames,
            "queue_frames": queue_frames,
            "evidence_snapshots": evidence_snapshots,
            "stability_frames": stability_frames,
            "width": width,
            "height": height,
        },
        "sections": {},
        "notes": [
            "Synthetic pipeline/queue/stability benchmarks use scripted detections and synthetic frames.",
            "YOLOv8n CPU inference is measured separately under sections.pipeline_yolo_cpu; it is never assumed to meet 50 ms.",
            "CUDA is only claimed when torch.cuda.is_available() is true on this Windows-native host.",
            "Live RTSP ingestion is not measured without a permitted RTSP endpoint; see sections.rtsp_ingestion.",
        ],
    }
    sections = report["sections"]
    sections["pipeline_synthetic"] = run_benchmark(
        settings, frames=pipeline_frames, detector="synthetic"
    )
    weights = Path(model_path) if model_path else settings.yolo_model_path
    if not include_yolo:
        sections["pipeline_yolo_cpu"] = {"status": "SKIPPED", "reason": "include_yolo=False"}
    elif not weights.is_file():
        sections["pipeline_yolo_cpu"] = {
            "status": "NOT_CONFIGURED",
            "reason": f"YOLO weights not found at {weights}",
        }
    else:
        sections["pipeline_yolo_cpu"] = run_benchmark(
            settings, frames=max(1, pipeline_frames), detector="yolo", model_path=weights
        )
    sections["queue"] = run_queue_benchmark(
        settings, frames=queue_frames, width=width, height=height
    )
    sections["evidence"] = run_evidence_benchmark(
        settings, snapshots=evidence_snapshots, width=width, height=height
    )
    sections["stability"] = run_stability_benchmark(
        settings,
        frames=stability_frames,
        sample_interval=stability_sample_interval,
        width=width,
        height=height,
    )
    sections["rtsp_ingestion"] = {
        "status": "NOT_VERIFIABLE",
        "reason": (
            "No permitted RTSP endpoint/URL was provided; live RTSP ingestion was not measured. "
            "Queue/ingestion benchmarks use synthetic paced streams only."
        ),
    }
    _write_output(report, output)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark AI Store Assistant.")
    parser.add_argument("--suite", choices=["pipeline", "full", "queue", "evidence", "stability"], default="pipeline")
    parser.add_argument("--frames", type=int, default=60)
    parser.add_argument("--fps", type=float, default=15.0)
    parser.add_argument("--detector", choices=["synthetic", "yolo"], default="synthetic")
    parser.add_argument("--model", default=None)
    parser.add_argument("--queue-frames", type=int, default=200)
    parser.add_argument("--evidence-snapshots", type=int, default=20)
    parser.add_argument("--stability-frames", type=int, default=400)
    parser.add_argument("--output", default=None)
    args = parser.parse_args(argv)
    if args.suite == "full":
        report = run_full_benchmark(
            pipeline_frames=args.frames,
            queue_frames=args.queue_frames,
            evidence_snapshots=args.evidence_snapshots,
            stability_frames=args.stability_frames,
            model_path=args.model,
            output=args.output,
        )
    elif args.suite == "queue":
        report = run_queue_benchmark(frames=args.frames, output=args.output)
    elif args.suite == "evidence":
        report = run_evidence_benchmark(snapshots=args.evidence_snapshots, output=args.output)
    elif args.suite == "stability":
        report = run_stability_benchmark(frames=args.stability_frames, output=args.output)
    else:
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
