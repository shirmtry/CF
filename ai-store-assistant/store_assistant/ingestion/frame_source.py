"""Camera, video file and synthetic frame ingestion."""

from __future__ import annotations

import hashlib
import queue
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from store_assistant.domain import FramePacket, utcnow
from store_assistant.logging_setup import sanitize_text
from store_assistant.resilience import RetryPolicy, backoff_delay


class FrameSourceError(RuntimeError):
    """Raised when a frame source cannot be opened or read."""


@dataclass(slots=True)
class IngestionStats:
    """Counters for camera/file ingestion lifecycle, decode failures and reconnects."""

    open_attempts: int = 0
    open_failures: int = 0
    frames_read: int = 0
    decode_failures: int = 0
    duplicate_frames: int = 0
    timestamp_regressions: int = 0
    reconnect_attempts: int = 0
    reconnect_successes: int = 0
    reconnect_failures: int = 0
    consecutive_failures: int = 0
    closed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "open_attempts": self.open_attempts,
            "open_failures": self.open_failures,
            "frames_read": self.frames_read,
            "decode_failures": self.decode_failures,
            "duplicate_frames": self.duplicate_frames,
            "timestamp_regressions": self.timestamp_regressions,
            "reconnect_attempts": self.reconnect_attempts,
            "reconnect_successes": self.reconnect_successes,
            "reconnect_failures": self.reconnect_failures,
            "consecutive_failures": self.consecutive_failures,
            "closed": self.closed,
        }


class FrameSource(ABC):
    """Frame source interface shared by camera, file and synthetic sources."""

    source_name: str = "source"

    @property
    @abstractmethod
    def fps(self) -> float:
        raise NotImplementedError

    @abstractmethod
    def open(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def read(self) -> FramePacket | None:
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        raise NotImplementedError

    def __enter__(self) -> "FrameSource":
        self.open()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


def is_live_source(source: int | str) -> bool:
    if isinstance(source, int):
        return True
    text = str(source).lower()
    return text.startswith(
        ("rtsp://", "rtsps://", "rtmp://", "rtmps://", "http://", "https://", "udp://", "tcp://", "rtp://")
    )


class OpenCVFrameSource(FrameSource):
    """OpenCV-backed source for webcam indexes, RTSP/HTTP streams and video files."""

    def __init__(
        self,
        source: int | str,
        *,
        fps_override: float | None = None,
        start_time: datetime | None = None,
        max_frames: int | None = None,
        reconnect_attempts: int = 3,
        reconnect_base_delay: float = 0.25,
        reconnect_max_delay: float = 2.0,
        open_timeout_seconds: float | None = None,
        read_timeout_seconds: float | None = None,
        max_consecutive_failures: int = 3,
        sleep: Callable[[float], Any] = time.sleep,
    ) -> None:
        self.source = source
        self.source_name = str(source)
        self._fps_override = fps_override
        self._start_time = start_time
        self._max_frames = max_frames
        self._is_live = is_live_source(source)
        self._reconnect_attempts = max(0, int(reconnect_attempts))
        self._open_timeout_seconds = (
            float(open_timeout_seconds) if open_timeout_seconds is not None else None
        )
        self._read_timeout_seconds = (
            float(read_timeout_seconds) if read_timeout_seconds is not None else None
        )
        self._max_consecutive_failures = max(1, int(max_consecutive_failures))
        self._consecutive_failures = 0
        self._retry_policy = RetryPolicy(
            max_retries=self._reconnect_attempts,
            base_delay=reconnect_base_delay,
            max_delay=reconnect_max_delay,
            jitter_ratio=0.2,
        )
        self._sleep = sleep
        self._capture: cv2.VideoCapture | None = None
        self._fps = float(fps_override or 25.0)
        self._frame_index = 0
        self._opened_at: datetime | None = None
        self._last_frame_fingerprint: bytes | None = None
        self._last_timestamp: datetime | None = None
        self.stats = IngestionStats()

    def stats_dict(self) -> dict[str, Any]:
        return self.stats.to_dict()

    @property
    def fps(self) -> float:
        return self._fps

    @property
    def is_live(self) -> bool:
        return self._is_live

    @property
    def is_open(self) -> bool:
        return self._capture is not None and self._capture.isOpened()

    def _create_capture(self) -> cv2.VideoCapture:
        if not self._is_live and isinstance(self.source, str):
            path = Path(self.source)
            if not path.exists():
                raise FrameSourceError(f"Video file not found: {self.source}")
        capture: cv2.VideoCapture | None = None
        if self._is_live and isinstance(self.source, str):
            params: list[int] = []
            if self._open_timeout_seconds and hasattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC"):
                params.extend([int(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC), int(self._open_timeout_seconds * 1000)])
            if self._read_timeout_seconds and hasattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC"):
                params.extend([int(cv2.CAP_PROP_READ_TIMEOUT_MSEC), int(self._read_timeout_seconds * 1000)])
            if params:
                try:
                    capture = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG, params)
                except (TypeError, cv2.error):
                    capture = None
            if capture is None:
                capture = cv2.VideoCapture(self.source)
        else:
            capture = cv2.VideoCapture(self.source)
        if not capture.isOpened():
            capture.release()
            raise FrameSourceError(f"Cannot open video source: {self._safe_name()}")
        fps = capture.get(cv2.CAP_PROP_FPS)
        if self._fps_override:
            self._fps = float(self._fps_override)
        elif fps and np.isfinite(fps) and fps > 0:
            self._fps = float(fps)
        else:
            self._fps = 25.0
        return capture

    def _safe_name(self) -> str:
        try:
            from store_assistant.cameras import redact_uri

            return redact_uri(self.source_name)
        except Exception:  # pragma: no cover - defensive
            return "live-source"

    def open(self) -> None:
        attempts = 0
        while True:
            self.stats.open_attempts += 1
            try:
                self._capture = self._create_capture()
                break
            except FrameSourceError:
                self.stats.open_failures += 1
                if not self._is_live or attempts >= self._retry_policy.max_retries:
                    raise
                attempts += 1
                delay = backoff_delay(attempts, self._retry_policy)
                if delay > 0:
                    self._sleep(delay)
        self._opened_at = utcnow()
        self._frame_index = 0
        self._last_frame_fingerprint = None
        self._last_timestamp = None
        self.stats.closed = False

    def _reconnect(self) -> bool:
        if not self._is_live:
            return False
        if self._capture is not None:
            self._capture.release()
            self._capture = None
        for attempt in range(1, self._retry_policy.max_retries + 1):
            delay = backoff_delay(attempt, self._retry_policy)
            if delay > 0:
                self._sleep(delay)
            self.stats.reconnect_attempts += 1
            try:
                self._capture = self._create_capture()
                self.stats.reconnect_successes += 1
                return True
            except FrameSourceError:
                self.stats.reconnect_failures += 1
                continue
        return False

    def read(self) -> FramePacket | None:
        if self._capture is None:
            raise FrameSourceError("Frame source is not open")
        if self._max_frames is not None and self._frame_index >= self._max_frames:
            return None
        ok, frame = self._capture.read()
        if not ok or frame is None:
            if not self._is_live:
                return None
            self.stats.decode_failures += 1
            # Live source: bounded reconnect + decode-failure recovery loop.
            while True:
                self._consecutive_failures += 1
                self.stats.consecutive_failures = self._consecutive_failures
                if self._consecutive_failures >= self._max_consecutive_failures:
                    raise FrameSourceError(
                        f"Live source lost after {self._consecutive_failures} consecutive failures: "
                        f"{self._safe_name()}"
                    )
                if self._reconnect():
                    ok, frame = (
                        self._capture.read() if self._capture is not None else (False, None)
                    )
                    if ok and frame is not None:
                        break
                    self.stats.decode_failures += 1
                if self._sleep is not None:
                    delay = float(self._retry_policy.base_delay)
                    if delay > 0:
                        self._sleep(delay)
        self._consecutive_failures = 0
        self.stats.consecutive_failures = 0
        self.stats.frames_read += 1
        frame_index = self._frame_index
        self._frame_index += 1
        if self._is_live:
            # Observe consecutive duplicate frames (sample fingerprint, low cost)
            # and keep timestamps non-decreasing if the host clock steps back.
            fingerprint = hashlib.blake2b(
                np.ascontiguousarray(frame[::8, ::8]).tobytes(), digest_size=8
            ).digest()
            if self._last_frame_fingerprint is not None and fingerprint == self._last_frame_fingerprint:
                self.stats.duplicate_frames += 1
            self._last_frame_fingerprint = fingerprint
            timestamp = utcnow()
            if self._last_timestamp is not None and timestamp < self._last_timestamp:
                self.stats.timestamp_regressions += 1
                timestamp = self._last_timestamp
            self._last_timestamp = timestamp
            source_timestamp = None
        else:
            base = self._start_time or self._opened_at or utcnow()
            timestamp = base + timedelta(seconds=frame_index / self._fps if self._fps > 0 else 0)
            pos_msec = float(self._capture.get(cv2.CAP_PROP_POS_MSEC) or 0.0)
            source_timestamp = pos_msec / 1000.0 if pos_msec > 0 else frame_index / self._fps
        return FramePacket(
            frame_index=frame_index,
            timestamp=timestamp,
            frame=frame,
            fps=self._fps,
            source_timestamp=source_timestamp,
        )

    def close(self) -> None:
        if self._capture is not None:
            self._capture.release()
            self._capture = None
        self.stats.closed = True


class SyntheticFrameSource(FrameSource):
    """Deterministic frame source for tests, demo and benchmarks."""

    def __init__(
        self,
        *,
        frame_count: int = 30,
        fps: float = 25.0,
        width: int = 640,
        height: int = 360,
        frame_factory: Callable[[int], np.ndarray] | None = None,
        start_time: datetime | None = None,
        source_name: str = "synthetic",
    ) -> None:
        if frame_count < 0:
            raise ValueError("frame_count must be >= 0")
        if fps <= 0:
            raise ValueError("fps must be > 0")
        self._frame_count = int(frame_count)
        self._fps = float(fps)
        self._width = int(width)
        self._height = int(height)
        self._frame_factory = frame_factory
        self._start_time = start_time
        self.source_name = source_name
        self._index = 0
        self._frames_read = 0
        self._opened = False

    def stats_dict(self) -> dict[str, Any]:
        return {"frames_read": self._frames_read, "source_type": "synthetic"}

    @property
    def fps(self) -> float:
        return self._fps

    def open(self) -> None:
        self._opened = True
        self._index = 0

    def _default_frame(self, index: int) -> np.ndarray:
        frame = np.zeros((self._height, self._width, 3), dtype=np.uint8)
        frame[:, :] = (28, 32, 40)
        # moving bright box (not a person; useful for pipeline throughput tests)
        box_w, box_h = max(20, self._width // 10), max(40, self._height // 4)
        x = int((self._width - box_w) * ((index % 100) / 100.0))
        y = self._height // 2 - box_h // 2
        cv2.rectangle(frame, (x, y), (x + box_w, y + box_h), (80, 200, 120), -1)
        return frame

    def read(self) -> FramePacket | None:
        if not self._opened:
            raise FrameSourceError("Frame source is not open")
        if self._index >= self._frame_count:
            return None
        index = self._index
        self._index += 1
        frame = (
            self._frame_factory(index)
            if self._frame_factory is not None
            else self._default_frame(index)
        )
        frame = np.asarray(frame)
        if frame.ndim != 3 or frame.shape[2] != 3:
            raise FrameSourceError("frame_factory must return a BGR HxWx3 numpy array")
        base = self._start_time or utcnow()
        timestamp = base + timedelta(seconds=index / self._fps)
        self._frames_read += 1
        return FramePacket(
            frame_index=index,
            timestamp=timestamp,
            frame=frame,
            fps=self._fps,
            source_timestamp=index / self._fps,
        )

    def close(self) -> None:
        self._opened = False


_EOF = object()


class QueuedFrameSource(FrameSource):
    """Bounded, drop-oldest frame queue decoupling camera capture from inference.

    A daemon reader thread pulls packets from ``inner`` into a bounded queue.
    When the consumer is slower than the producer, the oldest queued frame is
    dropped (``drop_oldest=True``) so memory stays bounded and inference always
    sees recent frames. ``stats_dict()`` reports queue depth, drops and
    per-frame queue latency percentiles.
    """

    def __init__(
        self,
        inner: FrameSource,
        *,
        maxsize: int = 8,
        drop_oldest: bool = True,
        read_timeout: float = 5.0,
        join_timeout: float = 3.0,
        latency_capacity: int = 20000,
    ) -> None:
        if int(maxsize) < 1:
            raise ValueError("maxsize must be >= 1")
        if read_timeout <= 0:
            raise ValueError("read_timeout must be > 0")
        self.inner = inner
        try:
            from store_assistant.cameras import redact_uri

            self.source_name = redact_uri(getattr(inner, "source_name", "source"))
        except Exception:  # pragma: no cover - defensive
            self.source_name = "source"
        self._maxsize = int(maxsize)
        self._drop_oldest = bool(drop_oldest)
        self._read_timeout = float(read_timeout)
        self._join_timeout = float(join_timeout)
        self._latency_capacity = max(100, int(latency_capacity))
        self._queue: "queue.Queue[Any]" = queue.Queue(maxsize=self._maxsize)
        self._stop = threading.Event()
        self._reader: threading.Thread | None = None
        self._error: BaseException | None = None
        self._opened = False
        self._closed_cleanly = False
        self._lock = threading.Lock()
        self._stats: dict[str, Any] = {
            "frames_enqueued": 0,
            "frames_dequeued": 0,
            "dropped_frames": 0,
            "max_queue_depth": 0,
            "eof_reached": False,
        }
        self._latencies_ms: list[float] = []

    @property
    def fps(self) -> float:
        return float(self.inner.fps)

    @property
    def is_live(self) -> bool:
        return bool(getattr(self.inner, "is_live", False))

    @property
    def maxsize(self) -> int:
        return self._maxsize

    def stats_dict(self) -> dict[str, Any]:
        with self._lock:
            data = dict(self._stats)
            data["queue_maxsize"] = self._maxsize
            data["queue_depth"] = self._queue.qsize()
            data["reader_alive"] = bool(self._reader is not None and self._reader.is_alive())
            data["clean_shutdown"] = self._closed_cleanly
            if self._error is not None:
                data["reader_error"] = sanitize_text(
                    f"{type(self._error).__name__}: {self._error}"
                )
            inner_stats = getattr(self.inner, "stats_dict", None)
            if callable(inner_stats):
                try:
                    data["source_stats"] = inner_stats()
                except Exception:
                    data["source_stats"] = None
            latencies = sorted(self._latencies_ms)
            if latencies:
                def pct(p: float) -> float:
                    idx = min(len(latencies) - 1, max(0, int(round((len(latencies) - 1) * p))))
                    return round(latencies[idx], 3)

                data["queue_latency_ms_p50"] = pct(0.50)
                data["queue_latency_ms_p95"] = pct(0.95)
                data["queue_latency_ms_max"] = round(latencies[-1], 3)
            else:
                data["queue_latency_ms_p50"] = None
                data["queue_latency_ms_p95"] = None
                data["queue_latency_ms_max"] = None
            data["latency_samples"] = len(latencies)
        return data

    def _record_enqueue(self) -> None:
        with self._lock:
            self._stats["frames_enqueued"] += 1
            depth = self._queue.qsize()
            if depth > self._stats["max_queue_depth"]:
                self._stats["max_queue_depth"] = depth

    def _put(self, item: Any) -> bool:
        while not self._stop.is_set():
            try:
                self._queue.put_nowait(item)
                if item is not _EOF:
                    self._record_enqueue()
                return True
            except queue.Full:
                if self._drop_oldest:
                    try:
                        dropped = self._queue.get_nowait()
                        if dropped is not _EOF:
                            with self._lock:
                                self._stats["dropped_frames"] += 1
                    except queue.Empty:
                        pass
                    continue
                try:
                    self._queue.put(item, timeout=0.05)
                    if item is not _EOF:
                        self._record_enqueue()
                    return True
                except queue.Full:
                    continue
        return False

    def _reader_loop(self) -> None:
        try:
            while not self._stop.is_set():
                packet = self.inner.read()
                if packet is None:
                    with self._lock:
                        self._stats["eof_reached"] = True
                    self._put(_EOF)
                    return
                if not self._put((packet, time.perf_counter())):
                    return
        except BaseException as exc:  # noqa: BLE001 - propagated to consumer
            if not self._stop.is_set():
                self._error = exc
                try:
                    self._put(_EOF)
                except Exception:
                    pass

    def open(self) -> None:
        if self._opened:
            raise FrameSourceError("Frame source is already open")
        self.inner.open()
        self._opened = True
        self._stop.clear()
        self._error = None
        self._reader = threading.Thread(
            target=self._reader_loop,
            name="asa-frame-reader",
            daemon=True,
        )
        self._reader.start()

    def read(self) -> FramePacket | None:
        if not self._opened:
            raise FrameSourceError("Frame source is not open")
        if self._queue.empty() and (self._reader is None or not self._reader.is_alive()):
            if self._error is not None:
                err = self._error
                raise FrameSourceError(
                    f"Frame reader failed: {sanitize_text(f'{type(err).__name__}: {err}')}"
                ) from err
            return None
        try:
            item = self._queue.get(timeout=self._read_timeout)
        except queue.Empty:
            if self._error is not None:
                err = self._error
                raise FrameSourceError(
                    f"Frame reader failed: {sanitize_text(f'{type(err).__name__}: {err}')}"
                ) from err
            if self._reader is not None and self._reader.is_alive():
                raise FrameSourceError(
                    f"Timed out waiting for frame after {self._read_timeout:.1f}s"
                )
            return None
        if item is _EOF:
            if self._error is not None:
                err = self._error
                raise FrameSourceError(
                    f"Frame reader failed: {sanitize_text(f'{type(err).__name__}: {err}')}"
                ) from err
            return None
        packet, enqueued_at = item
        latency_ms = max(0.0, (time.perf_counter() - enqueued_at) * 1000.0)
        with self._lock:
            self._stats["frames_dequeued"] += 1
            self._latencies_ms.append(latency_ms)
            if len(self._latencies_ms) > self._latency_capacity:
                self._latencies_ms = self._latencies_ms[self._latency_capacity // 2 :]
        return packet

    def close(self) -> None:
        self._stop.set()
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=min(0.5, self._join_timeout))
            if reader.is_alive():
                try:
                    self.inner.close()
                except Exception:
                    pass
                reader.join(timeout=self._join_timeout)
        try:
            self.inner.close()
        except Exception:
            pass
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._closed_cleanly = not (reader is not None and reader.is_alive())
        self._reader = None
        self._opened = False

    def __enter__(self) -> "QueuedFrameSource":
        self.open()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


def make_frame_source(source: int | str, **kwargs: Any) -> OpenCVFrameSource:
    return OpenCVFrameSource(source, **kwargs)


class ImageFolderSource(FrameSource):
    """Read ordered image files as a video-like source (useful for offline datasets)."""

    def __init__(self, folder: str | Path, *, fps: float = 5.0, start_time: datetime | None = None) -> None:
        self.folder = Path(folder)
        self._fps = float(fps)
        self._start_time = start_time or utcnow()
        self._files: list[Path] = []
        self._index = 0
        self.source_name = str(self.folder)
        if not self.folder.is_dir():
            raise FrameSourceError(f"Image folder not found: {self.folder}")

    @property
    def fps(self) -> float:
        return self._fps

    def open(self) -> None:
        extensions = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
        self._files = sorted(
            p for p in self.folder.iterdir() if p.is_file() and p.suffix.lower() in extensions
        )
        self._index = 0

    def read(self) -> FramePacket | None:
        while self._index < len(self._files):
            path = self._files[self._index]
            frame = cv2.imread(str(path))
            index = self._index
            self._index += 1
            if frame is None:
                continue
            timestamp = self._start_time + timedelta(seconds=index / self._fps)
            return FramePacket(
                frame_index=index,
                timestamp=timestamp,
                frame=frame,
                fps=self._fps,
                source_timestamp=index / self._fps,
            )
        return None

    def close(self) -> None:
        self._files = []
        self._index = 0


def write_video(path: str | Path, frames: list[np.ndarray], fps: float = 10.0) -> Path:
    """Write BGR frames to an AVI (MJPG) file; returns the path."""
    if not frames:
        raise ValueError("frames must not be empty")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    height, width = frames[0].shape[:2]
    fourcc = cv2.VideoWriter_fourcc(*"MJPG")
    writer = cv2.VideoWriter(str(path), fourcc, float(fps), (width, height))
    if not writer.isOpened():
        raise FrameSourceError(f"Cannot create video file: {path}")
    try:
        for frame in frames:
            writer.write(frame)
    finally:
        writer.release()
    return path
