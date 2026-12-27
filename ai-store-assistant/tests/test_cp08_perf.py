"""CP08 performance and resource-management tests (bounded, synthetic-labelled)."""

from __future__ import annotations

import gc
import json
import tracemalloc

import numpy as np
import pytest

from store_assistant.benchmarks import (
    run_benchmark,
    run_evidence_benchmark,
    run_full_benchmark,
    run_queue_benchmark,
    run_stability_benchmark,
)
from store_assistant.cli import main
from store_assistant.demo import DemoPersonDetector, demo_frame_factory, demo_zones
from store_assistant.ingestion import SyntheticFrameSource
from store_assistant.pipeline import SharedPipeline


def test_pipeline_benchmark_reports_resources_and_synthetic_label(settings):
    report = run_benchmark(settings, frames=10, fps=15.0, detector="synthetic")
    assert report["status"] == "completed"
    assert report["simulation"] is True and report["source_type"] == "synthetic"
    assert report["data_mode"] == "SIMULATION"
    assert report["frames"] == 10 and report["frames_per_second"] > 0
    assert report["frame_ms_p50"] is not None and report["frame_ms_p95"] is not None
    resources = report["resources"]
    assert resources["rss_after_mb"] and resources["rss_after_mb"] > 0
    assert resources["rss_before_mb"] and resources["rss_before_mb"] > 0
    assert resources["cpu_utilization_percent"] is not None
    assert resources["cpu_count"] and resources["python"]
    assert report["ingestion"]["frames_read"] == 10
    assert report["thresholds"]["applies_to"] == "synthetic_scripted_pipeline_only"
    assert "not assumed to meet 50 ms" in report["thresholds"]["note"]
    assert not list((settings.data_dir / "benchmarks").glob("bench_*"))


def test_queue_benchmark_is_bounded_and_reports_latency(settings):
    report = run_queue_benchmark(
        settings,
        frames=60,
        queue_size=4,
        interval_ms=1.0,
        consumer_delay_ms=2.0,
        width=160,
        height=90,
    )
    assert report["status"] == "completed"
    assert report["queue_maxsize"] == 4
    assert 0 < report["max_queue_depth"] <= 4
    assert report["frames_consumed"] > 0
    assert report["frames_consumed"] + report["dropped_frames"] == report["frames_produced"]
    assert report["queue_latency_ms_p50"] is not None
    assert report["queue_latency_ms_p95"] is not None
    assert report["clean_shutdown"] is True and report["reader_alive"] is False
    assert report["simulation"] is True and report["source_type"] == "synthetic-paced-stream"
    assert report["resources"]["rss_after_mb"] > 0


def test_evidence_benchmark_measures_export_and_cleans_temp(settings):
    report = run_evidence_benchmark(settings, snapshots=5, width=160, height=120)
    assert report["status"] == "completed"
    assert report["snapshots"] == 5
    assert report["total_bytes"] > 0 and report["avg_bytes"] > 0
    assert report["snapshot_ms_p50"] is not None and report["snapshot_ms_p95"] is not None
    assert report["read_ms_p50"] is not None
    assert report["resources"]["rss_after_mb"] > 0
    assert not list((settings.data_dir / "benchmarks").glob("bench_*"))


def test_stability_benchmark_reports_bounded_memory_growth(settings):
    report = run_stability_benchmark(
        settings,
        frames=60,
        sample_interval=20,
        width=320,
        height=180,
    )
    assert report["status"] == "completed"
    assert report["frames"] == 60 and report["frames_processed"] == 60
    assert len(report["samples"]) >= 2
    assert report["rss_growth_mb_after_warmup"] is not None
    assert report["traced_growth_mb_after_warmup"] is not None
    assert report["traced_peak_mb"] is not None and report["traced_peak_mb"] > 0
    assert report["memory_growth_ok"] is True
    assert report["evidence_count"] <= 4  # bounded evidence snapshots per track
    assert report["frame_ms_p95"] is not None
    assert report["simulation"] is True
    assert not list((settings.data_dir / "benchmarks").glob("bench_*"))


def test_full_suite_structure_and_rtsp_not_verifiable(settings):
    report = run_full_benchmark(
        settings,
        pipeline_frames=5,
        queue_frames=20,
        evidence_snapshots=3,
        stability_frames=30,
        stability_sample_interval=10,
        width=160,
        height=90,
        include_yolo=False,
    )
    assert report["benchmark"] == "full-suite"
    assert report["cuda_claimed"] is False
    sections = report["sections"]
    assert sections["pipeline_synthetic"]["status"] == "completed"
    assert sections["pipeline_yolo_cpu"]["status"] == "SKIPPED"
    assert sections["queue"]["status"] == "completed"
    assert sections["evidence"]["status"] == "completed"
    assert sections["stability"]["status"] == "completed"
    assert sections["rtsp_ingestion"]["status"] == "NOT_VERIFIABLE"
    assert "No permitted RTSP endpoint" in sections["rtsp_ingestion"]["reason"]
    assert any("never assumed to meet 50 ms" in note for note in report["notes"])


def test_pipeline_long_run_python_memory_growth_bounded(settings, db):
    settings.evidence_max_per_track = 2
    for zone in demo_zones("mem-store", "mem-cam"):
        db.upsert_zone(zone)
    detector = DemoPersonDetector(frames=40, width=320, height=180)
    pipeline = SharedPipeline(settings, db, detector)
    source = SyntheticFrameSource(
        frame_count=120,
        fps=15.0,
        width=320,
        height=180,
        frame_factory=demo_frame_factory(40, 320, 180),
        source_name="synthetic-memory-test",
    )
    gc.collect()
    tracemalloc.start()
    try:
        before, _ = tracemalloc.get_traced_memory()
        result = pipeline.run_source(source, "mem-store", "mem-cam")
        after, peak = tracemalloc.get_traced_memory()
        products = len(db.list_evidence(run_id=result.run_id, limit=100))
    finally:
        tracemalloc.stop()
    assert result.status == "completed", result.errors
    assert result.frames_processed == 120
    assert result.metrics["data_mode"] == "SIMULATION"
    assert products <= 4
    growth_mb = (after - before) / 1048576
    assert growth_mb < 8.0, f"unexpected Python memory growth {growth_mb:.2f} MB (peak {peak / 1048576:.2f} MB)"


def test_cli_benchmark_runs_and_reports_json(tmp_path, capsys, monkeypatch):
    for name, value in {
        "STORE_ASSISTANT_ENV": "development",
        "STORE_ASSISTANT_LOG_DIR": str(tmp_path / "logs"),
        "STORE_ASSISTANT_CONFIG_DIR": str(tmp_path / "config"),
        "STORE_ASSISTANT_MODELS_DIR": str(tmp_path / "models"),
    }.items():
        monkeypatch.setenv(name, value)
    data_dir = tmp_path / "bench-data"
    code = main(
        [
            "--data-dir",
            str(data_dir),
            "benchmark",
            "--suite",
            "pipeline",
            "--frames",
            "6",
            "--detector",
            "synthetic",
        ]
    )
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["benchmark"] == "shared-pipeline"
    assert report["frames"] == 6
    assert report["resources"]["rss_after_mb"] > 0
    assert report["simulation"] is True
