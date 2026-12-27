"""CP08 camera integration readiness tests (mock capture, queue, lifecycle, CLI)."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone

import cv2
import numpy as np
import pytest

from store_assistant.cli import main
from store_assistant.config import Settings
from store_assistant.detection import BaseDetector
from store_assistant.domain import FramePacket, utcnow
from store_assistant.ingestion import (
    FrameSource,
    FrameSourceError,
    OpenCVFrameSource,
    QueuedFrameSource,
    SyntheticFrameSource,
)
from store_assistant.pipeline import SharedPipeline


def _frame(w=64, h=48):
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:, :] = (10, 20, 30)
    return img


class FakeCapture:
    def __init__(self, outcomes=None, *, opened: bool = True, fps: float = 25.0):
        self.outcomes = list(outcomes or [])
        self.opened = opened
        self.released = False
        self.read_calls = 0
        self.fps = fps

    def isOpened(self) -> bool:
        return self.opened and not self.released

    def get(self, prop):
        if prop == cv2.CAP_PROP_FPS:
            return self.fps
        if prop == cv2.CAP_PROP_POS_MSEC:
            return 0.0
        return 0.0

    def read(self):
        self.read_calls += 1
        if self.outcomes:
            return self.outcomes.pop(0)
        return (False, None)

    def release(self):
        self.released = True


def _install_capture(monkeypatch, factory):
    calls = []

    def fake_videocapture(*args, **kwargs):
        index = len(calls)
        calls.append((args, kwargs))
        return factory(index, args, kwargs)

    monkeypatch.setattr("store_assistant.ingestion.frame_source.cv2.VideoCapture", fake_videocapture)
    return calls


def test_live_open_passes_timeouts_and_redacts_errors(monkeypatch):
    frame = _frame()
    created = []

    def factory(index, args, kwargs):
        cap = FakeCapture([(True, frame)])
        created.append(cap)
        return cap

    calls = _install_capture(monkeypatch, factory)
    src = OpenCVFrameSource(
        "rtsp://user:secretpass@camera.local:554/live",
        reconnect_attempts=1,
        open_timeout_seconds=1.5,
        read_timeout_seconds=2.5,
        max_consecutive_failures=2,
        sleep=lambda _: None,
    )
    src.open()
    packet = src.read()
    assert packet is not None and packet.frame.shape == (48, 64, 3)
    args, _kwargs = calls[0]
    assert args[0] == "rtsp://user:secretpass@camera.local:554/live"
    assert args[1] == cv2.CAP_FFMPEG
    assert args[2] == [
        cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
        1500,
        cv2.CAP_PROP_READ_TIMEOUT_MSEC,
        2500,
    ]
    stats = src.stats_dict()
    assert stats["frames_read"] == 1 and stats["closed"] is False
    assert "secretpass" not in str(stats)
    src.close()
    src.close()  # idempotent
    assert created[0].released is True
    assert src.stats_dict()["closed"] is True
    with pytest.raises(FrameSourceError):
        src.read()


def test_live_open_retries_with_backoff_and_sanitizes_failure(monkeypatch):
    frame = _frame()
    sleeps: list[float] = []

    def factory(index, args, kwargs):
        if index == 0:
            return FakeCapture([], opened=False)
        return FakeCapture([(True, frame)])

    _install_capture(monkeypatch, factory)
    src = OpenCVFrameSource(
        "rtsp://cam.local/stream",
        reconnect_attempts=2,
        reconnect_base_delay=0.1,
        reconnect_max_delay=0.5,
        sleep=sleeps.append,
    )
    src.open()
    assert src.stats.open_attempts == 2
    assert src.stats.open_failures == 1
    assert sleeps and sleeps[0] > 0
    assert src.read() is not None
    src.close()

    def always_fail(index, args, kwargs):
        return FakeCapture([], opened=False)

    _install_capture(monkeypatch, always_fail)
    bad = OpenCVFrameSource(
        "rtsp://admin:TopSecretPw@cam.local/stream",
        reconnect_attempts=2,
        reconnect_base_delay=0.01,
        sleep=lambda _: None,
    )
    with pytest.raises(FrameSourceError) as excinfo:
        bad.open()
    assert "TopSecretPw" not in str(excinfo.value)
    assert bad.stats.open_attempts == 3 and bad.stats.open_failures == 3


def test_decode_failure_reconnects_and_recovers(monkeypatch):
    frame = _frame()
    captures = []

    def factory(index, args, kwargs):
        if index == 0:
            cap = FakeCapture([(True, frame), (False, None), (False, None)])
        else:
            cap = FakeCapture([(True, frame)])
        captures.append(cap)
        return cap

    _install_capture(monkeypatch, factory)
    src = OpenCVFrameSource(
        "rtsp://user:pw@cam.local/stream",
        reconnect_attempts=2,
        reconnect_base_delay=0.01,
        max_consecutive_failures=3,
        sleep=lambda _: None,
    )
    src.open()
    first = src.read()
    second = src.read()  # first capture read fails -> reconnect -> new capture read succeeds
    assert first is not None and second is not None
    stats = src.stats_dict()
    assert stats["decode_failures"] == 1
    assert stats["reconnect_attempts"] == 1 and stats["reconnect_successes"] == 1
    assert stats["frames_read"] == 2
    assert captures[0].released is True
    src.close()


def test_live_source_lost_after_bounded_failures_is_sanitized(monkeypatch):
    def factory(index, args, kwargs):
        if index == 0:
            return FakeCapture([(False, None)])
        return FakeCapture([], opened=False)

    _install_capture(monkeypatch, factory)
    src = OpenCVFrameSource(
        "rtsp://user:secretpw@cam.local/stream",
        reconnect_attempts=1,
        reconnect_base_delay=0.01,
        max_consecutive_failures=2,
        sleep=lambda _: None,
    )
    src.open()
    with pytest.raises(FrameSourceError) as excinfo:
        src.read()
    assert "secretpw" not in str(excinfo.value)
    assert "Live source lost" in str(excinfo.value)
    stats = src.stats_dict()
    assert stats["consecutive_failures"] == 2
    assert stats["reconnect_attempts"] >= 1 and stats["reconnect_failures"] >= 1
    src.close()


def test_queued_source_bounded_drop_oldest_and_stats():
    inner = SyntheticFrameSource(frame_count=40, fps=10.0, width=32, height=24)
    queued = QueuedFrameSource(inner, maxsize=3, read_timeout=2.0)
    queued.open()
    time.sleep(0.15)  # let the fast producer fill the bounded queue and drop frames
    seen: list[int] = []
    while True:
        packet = queued.read()
        if packet is None:
            break
        seen.append(packet.frame_index)
        time.sleep(0.002)
    queued.close()
    stats = queued.stats_dict()
    assert stats["queue_maxsize"] == 3
    assert 0 < stats["max_queue_depth"] <= 3
    assert stats["dropped_frames"] > 0
    assert len(seen) + stats["dropped_frames"] == 40
    assert stats["queue_depth"] == 0
    assert stats["reader_alive"] is False
    assert stats["clean_shutdown"] is True
    assert stats["queue_latency_ms_p50"] is not None
    assert stats["queue_latency_ms_p95"] is not None
    assert inner._opened is False


def test_queued_source_drop_disabled_delivers_all_frames():
    inner = SyntheticFrameSource(frame_count=5, fps=10.0, width=16, height=12)
    queued = QueuedFrameSource(inner, maxsize=2, drop_oldest=False, read_timeout=2.0)
    queued.open()
    indices = []
    first = queued.read()
    assert first is not None
    indices.append(first.frame_index)
    time.sleep(0.05)
    assert queued.stats_dict()["queue_depth"] <= 2
    while True:
        packet = queued.read()
        if packet is None:
            break
        indices.append(packet.frame_index)
    queued.close()
    stats = queued.stats_dict()
    assert indices == [0, 1, 2, 3, 4]
    assert stats["dropped_frames"] == 0


def test_queued_source_propagates_sanitized_error_and_timeout():
    class FailingSource(FrameSource):
        source_name = "rtsp://user:secretpw@cam.local/stream"

        @property
        def fps(self) -> float:
            return 10.0

        def open(self):
            pass

        def read(self):
            raise FrameSourceError("decode failed for rtsp://user:secretpw@cam.local/stream")

        def close(self):
            pass

    failing = QueuedFrameSource(FailingSource(), maxsize=2, read_timeout=1.0)
    failing.open()
    with pytest.raises(FrameSourceError) as excinfo:
        failing.read()
    assert "secretpw" not in str(excinfo.value)
    stats = failing.stats_dict()
    assert "secretpw" not in str(stats)
    failing.close()
    assert stats["queue_depth"] == 0

    class BlockingSource(FrameSource):
        source_name = "blocking-camera"

        def __init__(self):
            self.unblock = threading.Event()
            self.closed = False
            self.opened = False

        @property
        def fps(self) -> float:
            return 10.0

        def open(self):
            self.opened = True

        def read(self):
            self.unblock.wait(5.0)
            return None

        def close(self):
            self.closed = True
            self.unblock.set()

    blocking = BlockingSource()
    queued = QueuedFrameSource(blocking, maxsize=2, read_timeout=0.1, join_timeout=1.0)
    queued.open()
    with pytest.raises(FrameSourceError, match="Timed out"):
        queued.read()
    queued.close()
    assert blocking.closed is True
    stats = queued.stats_dict()
    assert stats["reader_alive"] is False
    assert stats["clean_shutdown"] is True
    assert stats["queue_depth"] == 0


def test_queued_source_repeated_open_close_does_not_leak_threads():
    baseline = threading.active_count()
    for _ in range(5):
        queued = QueuedFrameSource(
            SyntheticFrameSource(frame_count=5, fps=10.0, width=16, height=12), maxsize=2
        )
        queued.open()
        while queued.read() is not None:
            pass
        queued.close()
    time.sleep(0.05)
    assert threading.active_count() <= baseline + 1


class _StaticDetector(BaseDetector):
    name = "static-test"

    def __init__(self, *args, **kwargs):
        pass

    def detect(self, frame):
        return []


def _camera_settings(tmp_path):
    s = Settings(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        log_dir=tmp_path / "logs",
        models_dir=tmp_path / "models",
    )
    s.ensure_dirs()
    return s


def test_run_camera_requires_permission_validates_and_records_live_ingestion(settings, db, monkeypatch):
    pipeline = SharedPipeline(settings, db, _StaticDetector())
    with pytest.raises(PermissionError):
        pipeline.run_camera("rtsp://user:pw@cam.local/stream", "store-1", "cam-1")
    with pytest.raises(ValueError):
        pipeline.run_camera("ftp://bad/stream", "store-1", "cam-1", allow_live=True)

    captured = {}

    def fake_opencv(source, **kwargs):
        captured["source"] = source
        captured["kwargs"] = kwargs
        return SyntheticFrameSource(
            frame_count=3, fps=10.0, width=32, height=24, frame_factory=lambda i: _frame(32, 24)
        )

    monkeypatch.setattr("store_assistant.pipeline.shared.OpenCVFrameSource", fake_opencv)
    result = pipeline.run_camera(
        "rtsp://user:secretpw@cam.local:554/live",
        "store-1",
        "cam-1",
        allow_live=True,
        max_frames=3,
    )
    assert result.status == "completed", result.errors
    assert result.frames_processed == 3
    assert result.source.startswith("rtsp://<REDACTED>@cam.local")
    assert "secretpw" not in result.source
    assert result.metrics["data_mode"] == "LIVE"
    ingestion = result.metrics["ingestion"]
    assert ingestion["frames_dequeued"] == 3
    assert ingestion["queue_maxsize"] == settings.camera_queue_size
    assert ingestion["clean_shutdown"] is True
    assert captured["source"] == "rtsp://user:secretpw@cam.local:554/live"
    kwargs = captured["kwargs"]
    assert kwargs["open_timeout_seconds"] == settings.camera_open_timeout_seconds
    assert kwargs["read_timeout_seconds"] == settings.camera_read_timeout_seconds
    assert kwargs["reconnect_attempts"] == settings.camera_reconnect_attempts
    assert kwargs["max_consecutive_failures"] == settings.camera_max_consecutive_failures


def test_run_source_records_queue_stats_and_simulation_mode(settings, db):
    pipeline = SharedPipeline(settings, db, _StaticDetector())
    queued = QueuedFrameSource(
        SyntheticFrameSource(frame_count=4, fps=10.0, width=32, height=24),
        maxsize=2,
        drop_oldest=False,
    )
    result = pipeline.run_source(queued, "store-1", "cam-1")
    assert result.status == "completed", result.errors
    assert result.metrics["data_mode"] == "SIMULATION"
    assert result.metrics["ingestion"]["frames_dequeued"] == 4
    assert result.metrics["ingestion"]["max_queue_depth"] <= 2


def test_cli_camera_check_and_run_camera(tmp_path, capsys, monkeypatch):
    for name, value in {
        "STORE_ASSISTANT_ENV": "development",
        "STORE_ASSISTANT_LOG_DIR": str(tmp_path / "logs"),
        "STORE_ASSISTANT_CONFIG_DIR": str(tmp_path / "config"),
        "STORE_ASSISTANT_MODELS_DIR": str(tmp_path / "models"),
    }.items():
        monkeypatch.setenv(name, value)
    data_dir = tmp_path / "camera-data"

    assert main(["camera-check", "--source", "ftp://bad/stream"]) == 2
    bad = json.loads(capsys.readouterr().out)
    assert bad["status"] == "ERROR" and bad["valid"] is False

    assert main(["camera-check", "--source", "rtsp://user:secretpw@cam.local/stream"]) == 0
    unchecked = json.loads(capsys.readouterr().out)
    assert unchecked["status"] == "NOT_VERIFIABLE"
    assert "secretpw" not in json.dumps(unchecked)

    # Probe without credentials or permission never connects.
    monkeypatch.setattr(
        "store_assistant.cameras._open_source",
        lambda uri, timeout: (_ for _ in ()).throw(AssertionError("must not connect")),
    )
    assert main(
        ["camera-check", "--source", "rtsp://user:secretpw@cam.local/stream", "--probe"]
    ) == 0
    no_perm = json.loads(capsys.readouterr().out)
    assert no_perm["status"] == "NOT_VERIFIABLE"

    class ProbeSource:
        def __init__(self):
            self.opened = False
            self.closed = False

        def open(self):
            self.opened = True

        def read(self):
            return FramePacket(frame_index=0, timestamp=utcnow(), frame=_frame(), fps=10.0)

        def close(self):
            self.closed = True

    monkeypatch.setattr("store_assistant.cameras._open_source", lambda uri, timeout: ProbeSource())
    assert main(["camera-check", "--source", "rtsp://user:secretpw@cam.local/stream", "--probe", "--allow-live"]) == 0
    probed = json.loads(capsys.readouterr().out)
    assert probed["status"] == "LIVE" and "secretpw" not in json.dumps(probed)

    # run-camera refuses without explicit --allow-live.
    assert main(["--data-dir", str(data_dir), "run-camera", "--source", "rtsp://user:secretpw@cam.local/stream"]) == 2
    assert "--allow-live" in capsys.readouterr().err

    # With --allow-live and a stubbed capture/detector, the full CLI pipeline completes.
    monkeypatch.setattr("store_assistant.cli.UltralyticsYoloDetector", _StaticDetector)
    monkeypatch.setattr(
        "store_assistant.pipeline.shared.OpenCVFrameSource",
        lambda source, **kwargs: SyntheticFrameSource(
            frame_count=3, fps=10.0, width=32, height=24, frame_factory=lambda i: _frame(32, 24)
        ),
    )
    assert (
        main(
            [
                "--data-dir",
                str(data_dir),
                "run-camera",
                "--source",
                "rtsp://user:secretpw@cam.local/stream",
                "--store-id",
                "cam-store",
                "--camera-id",
                "cam-1",
                "--allow-live",
                "--max-frames",
                "3",
            ]
        )
        == 0
    )
    out_text = capsys.readouterr().out
    result = json.loads(out_text)
    assert result["status"] == "completed" and result["frames_processed"] == 3
    assert "secretpw" not in out_text
    assert result["metrics"]["data_mode"] == "LIVE"
