from __future__ import annotations

from datetime import datetime, timezone

import cv2
import numpy as np
import pytest

from store_assistant.config import Settings
from store_assistant.detection import DetectorError, UltralyticsYoloDetector, parse_ultralytics_result
from store_assistant.domain import BBox, Detection
from store_assistant.ingestion.frame_source import (
    FrameSourceError,
    ImageFolderSource,
    OpenCVFrameSource,
    SyntheticFrameSource,
    is_live_source,
    write_video,
)
from store_assistant.tracking import ByteTrack, KalmanFilter


# ------------------------------------------------------------------ ingestion


def test_synthetic_frame_source():
    start = datetime(2026, 12, 27, 6, 0, 0, tzinfo=timezone.utc)
    src = SyntheticFrameSource(frame_count=3, fps=10.0, width=160, height=90, start_time=start)
    with src as opened:
        packets = [opened.read(), opened.read(), opened.read(), opened.read()]
    assert [p.frame_index for p in packets[:3]] == [0, 1, 2]
    assert packets[3] is None
    assert packets[0].frame.shape == (90, 160, 3)
    assert packets[1].timestamp.timestamp() - packets[0].timestamp.timestamp() == pytest.approx(0.1)
    with pytest.raises(FrameSourceError):
        SyntheticFrameSource(frame_count=1).read()


def test_opencv_video_ingestion_roundtrip(tmp_path):
    start = datetime(2026, 12, 27, 6, 0, 0, tzinfo=timezone.utc)
    frames = []
    for i in range(5):
        frame = np.zeros((96, 128, 3), dtype=np.uint8)
        frame[:, :] = (i * 20, 50, 100)
        frames.append(frame)
    video = write_video(tmp_path / "sample.avi", frames, fps=5.0)
    src = OpenCVFrameSource(str(video), start_time=start)
    with src as opened:
        read = []
        while True:
            packet = opened.read()
            if packet is None:
                break
            read.append(packet)
    assert len(read) == 5
    assert [p.frame_index for p in read] == [0, 1, 2, 3, 4]
    assert read[0].fps == pytest.approx(5.0)
    assert read[2].frame.shape == (96, 128, 3)
    assert read[1].timestamp == start.replace(second=0) + __import__("datetime").timedelta(seconds=0.2)
    assert read[0].source_timestamp is not None

    with pytest.raises(FrameSourceError):
        OpenCVFrameSource(str(tmp_path / "missing.avi")).open()
    assert is_live_source(0) and is_live_source("rtsp://cam/stream")
    assert not is_live_source(str(video))


def test_opencv_max_frames(tmp_path):
    frames = [np.zeros((32, 32, 3), dtype=np.uint8) for _ in range(4)]
    video = write_video(tmp_path / "four.avi", frames, fps=4.0)
    with OpenCVFrameSource(str(video), max_frames=2) as src:
        assert src.read() is not None
        assert src.read() is not None
        assert src.read() is None


def test_image_folder_source(tmp_path):
    for i, name in enumerate(["b.jpg", "a.jpg", "c.png"]):
        img = np.zeros((20, 30, 3), dtype=np.uint8)
        img[:, :] = (i, i, i)
        cv2.imwrite(str(tmp_path / name), img)
    (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
    with ImageFolderSource(tmp_path, fps=2.0) as src:
        packets = []
        while (p := src.read()) is not None:
            packets.append(p)
    assert [p.frame_index for p in packets] == [0, 1, 2]
    assert all(p.frame.shape == (20, 30, 3) for p in packets)


# ------------------------------------------------------------------ detection


class _FakeBoxes:
    def __init__(self, xyxy, conf, cls):
        self.xyxy = np.asarray(xyxy, dtype=float)
        self.conf = np.asarray(conf, dtype=float)
        self.cls = np.asarray(cls, dtype=float)


class _FakeResult:
    def __init__(self, boxes):
        self.boxes = boxes


class _FakeModel:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def predict(self, **kwargs):
        self.calls.append(kwargs)
        return [self.result]


def test_parse_ultralytics_result_filters_person():
    result = _FakeResult(
        _FakeBoxes(
            xyxy=[[10, 20, 50, 100], [5, 5, 20, 20], [100, 50, 160, 200]],
            conf=[0.9, 0.8, 0.7],
            cls=[0, 5, 0],
        )
    )
    dets = parse_ultralytics_result(result)
    assert len(dets) == 2
    assert all(d.class_id == 0 and d.label == "person" for d in dets)
    assert dets[0].bbox == BBox(10, 20, 50, 100)
    assert dets[0].confidence == pytest.approx(0.9)
    assert parse_ultralytics_result(_FakeResult(None)) == []


def test_yolo_detector_with_fake_model(frame_bgr):
    result = _FakeResult(_FakeBoxes([[10, 20, 50, 100]], [0.85], [0]))
    model = _FakeModel(result)
    detector = UltralyticsYoloDetector(model=model, conf=0.4, device="cpu", imgsz=320)
    dets = detector.detect(frame_bgr)
    assert len(dets) == 1
    assert model.calls[0]["classes"] == [0]
    assert model.calls[0]["conf"] == 0.4
    assert model.calls[0]["verbose"] is False
    with pytest.raises(DetectorError):
        detector.detect(np.zeros((10, 10), dtype=np.uint8))


def test_yolo_detector_missing_weights_errors(tmp_path, frame_bgr):
    detector = UltralyticsYoloDetector(model_path=tmp_path / "missing.pt")
    with pytest.raises(DetectorError):
        detector.detect(frame_bgr)


def test_real_yolo_model_runs_on_blank_frame(frame_bgr):
    settings = Settings()
    if not settings.yolo_model_path.exists():
        pytest.skip("yolov8n.pt not downloaded")
    availability = UltralyticsYoloDetector.availability(settings.yolo_model_path)
    assert availability["installed"] is True
    assert availability["weights_present"] is True
    detector = UltralyticsYoloDetector(settings=settings)
    detections = detector.detect(frame_bgr)
    assert isinstance(detections, list)
    assert all(d.class_id == 0 for d in detections)


# ------------------------------------------------------------------ tracking


def _person(x1: float, y1: float, x2: float, y2: float, conf: float = 0.9) -> Detection:
    return Detection(bbox=BBox(x1, y1, x2, y2), confidence=conf, class_id=0, label="person")


def test_bytetrack_keeps_id_for_moving_person():
    tracker = ByteTrack()
    ids = []
    for i in range(6):
        x = 50 + i * 8
        out = tracker.update([_person(x, 40, x + 40, 140)])
        assert len(out) == 1
        ids.append(out[0].track_id)
        assert out[0].hits == i + 1
    assert ids == [1] * 6
    assert out[0].bbox.x1 == pytest.approx(90, abs=1.5)


def test_bytetrack_two_parallel_people_stable():
    tracker = ByteTrack()
    for i in range(5):
        out = tracker.update(
            [
                _person(20 + i * 4, 30, 60 + i * 4, 130),
                _person(220 + i * 4, 30, 260 + i * 4, 130),
            ]
        )
        assert [t.track_id for t in out] == [1, 2]


def test_bytetrack_recovers_id_after_short_occlusion():
    tracker = ByteTrack(track_buffer=30)
    step = [_person(100, 50, 140, 150)]
    assert tracker.update(step)[0].track_id == 1
    assert tracker.update([_person(110, 50, 150, 150)])[0].track_id == 1
    assert tracker.update([]) == []
    assert tracker.update([]) == []
    back = tracker.update([_person(140, 50, 180, 150)])
    assert len(back) == 1
    assert back[0].track_id == 1


def test_bytetrack_uses_low_score_detection_in_second_stage():
    tracker = ByteTrack(track_thresh=0.5, low_thresh=0.1)
    first = tracker.update([_person(100, 50, 140, 150, conf=0.9)])
    assert first[0].track_id == 1
    second = tracker.update([_person(104, 50, 144, 150, conf=0.3)])
    assert len(second) == 1
    assert second[0].track_id == 1
    assert second[0].confidence == pytest.approx(0.3)


def test_bytetrack_low_score_alone_does_not_create_track():
    tracker = ByteTrack(track_thresh=0.5, low_thresh=0.1)
    assert tracker.update([_person(100, 50, 140, 150, conf=0.3)]) == []
    assert tracker.update([_person(100, 50, 140, 150, conf=0.05)]) == []


def test_bytetrack_drops_lost_track_after_buffer():
    tracker = ByteTrack(track_buffer=2, frame_rate=30.0)
    assert [t.track_id for t in tracker.update([_person(50, 50, 90, 150)])] == [1]
    assert tracker.update([]) == []
    assert tracker.update([]) == []
    assert tracker.update([]) == []
    assert tracker.lost_tracks == []
    later = tracker.update([_person(50, 50, 90, 150)])
    assert [t.track_id for t in later] == [2]


def test_bytetrack_filters_tiny_boxes_and_reset():
    tracker = ByteTrack(min_box_area=100.0)
    assert tracker.update([_person(0, 0, 5, 5)]) == []
    assert tracker.update([_person(10, 10, 60, 110)])[0].track_id == 1
    tracker.reset()
    assert tracker.update([_person(10, 10, 60, 110)])[0].track_id == 1


def test_kalman_filter_is_numerically_stable():
    kf = KalmanFilter()
    mean, cov = kf.initiate(bbox_to_state(100, 50, 40, 100))
    for _ in range(20):
        mean, cov = kf.predict(mean, cov)
        mean, cov = kf.update(mean, cov, bbox_to_state(102, 50, 40, 100))
    assert np.isfinite(mean).all()
    assert np.isfinite(cov).all()


def bbox_to_state(cx, cy, w, h):
    return np.array([cx, cy, w / h, h], dtype=float)
