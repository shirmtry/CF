"""Ultralytics YOLO person detector (CPU/CUDA depending on installed torch)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from store_assistant.config import Settings
from store_assistant.detection.base import BaseDetector, DetectorError
from store_assistant.domain import PERSON_CLASS_ID, PERSON_LABEL, BBox, Detection


def _to_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if hasattr(value, "detach"):
        value = value.detach()
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "numpy"):
        value = value.numpy()
    if hasattr(value, "tolist"):
        return list(value.tolist())
    return list(value)


def parse_ultralytics_result(result: Any, person_class_id: int = PERSON_CLASS_ID) -> list[Detection]:
    """Convert one Ultralytics result object to Detection list (person class only)."""
    boxes = getattr(result, "boxes", None)
    if boxes is None:
        return []
    xyxy = _to_list(getattr(boxes, "xyxy", None))
    confs = _to_list(getattr(boxes, "conf", None))
    classes = _to_list(getattr(boxes, "cls", None))
    detections: list[Detection] = []
    for idx, coords in enumerate(xyxy):
        if len(coords) < 4:
            continue
        class_id = int(classes[idx]) if idx < len(classes) else person_class_id
        if class_id != person_class_id:
            continue
        confidence = float(confs[idx]) if idx < len(confs) else 0.0
        try:
            bbox = BBox(coords[0], coords[1], coords[2], coords[3])
        except ValueError:
            continue
        detections.append(
            Detection(
                bbox=bbox,
                confidence=confidence,
                class_id=person_class_id,
                label=PERSON_LABEL,
            )
        )
    return detections


class UltralyticsYoloDetector(BaseDetector):
    """YOLO detector backed by Ultralytics. Only class 0 (person) is returned."""

    name = "ultralytics-yolo"

    def __init__(
        self,
        model_path: str | Path | None = None,
        *,
        settings: Settings | None = None,
        conf: float | None = None,
        iou: float | None = None,
        device: str | None = None,
        imgsz: int | None = None,
        person_class_id: int = PERSON_CLASS_ID,
        model: Any | None = None,
    ) -> None:
        self.settings = settings or Settings()
        self.model_path = Path(model_path or self.settings.yolo_model_path)
        self.conf = float(conf if conf is not None else self.settings.det_conf)
        self.iou = float(iou if iou is not None else self.settings.det_iou)
        self.device = device or self.settings.yolo_device
        self.imgsz = int(imgsz or self.settings.yolo_imgsz)
        self.person_class_id = int(person_class_id)
        self._model = model

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        if not self.model_path.exists():
            raise DetectorError(
                f"YOLO weights not found at {self.model_path}. "
                "Download yolov8n.pt into the models directory or set STORE_ASSISTANT_MODELS_DIR."
            )
        try:
            from ultralytics import YOLO
        except Exception as exc:  # pragma: no cover - import guard
            raise DetectorError(
                "ultralytics is not installed. Run: pip install -r requirements.txt"
            ) from exc
        try:
            self._model = YOLO(str(self.model_path))
        except Exception as exc:
            raise DetectorError(f"Failed to load YOLO model {self.model_path}: {exc}") from exc
        return self._model

    def detect(self, frame: np.ndarray) -> list[Detection]:
        if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
            raise DetectorError("Expected a BGR HxWx3 numpy frame")
        model = self._load()
        try:
            results = model.predict(
                source=frame,
                conf=self.conf,
                iou=self.iou,
                classes=[self.person_class_id],
                device=self.device,
                imgsz=self.imgsz,
                verbose=False,
            )
        except Exception as exc:
            raise DetectorError(f"YOLO inference failed: {exc}") from exc
        if not results:
            return []
        return parse_ultralytics_result(results[0], person_class_id=self.person_class_id)

    @staticmethod
    def availability(model_path: str | Path | None = None) -> dict[str, Any]:
        """Report whether the YOLO backend and weights are available."""
        path = Path(model_path) if model_path else Settings().yolo_model_path
        try:
            import ultralytics  # noqa: F401

            installed = True
            version = getattr(ultralytics, "__version__", "unknown")
        except Exception:
            installed = False
            version = None
        return {
            "installed": installed,
            "version": version,
            "weights_path": str(path),
            "weights_present": path.exists(),
        }
