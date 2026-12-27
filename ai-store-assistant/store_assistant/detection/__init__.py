"""Detection package."""

from store_assistant.detection.base import BaseDetector, DetectorError
from store_assistant.detection.yolo import UltralyticsYoloDetector, parse_ultralytics_result

__all__ = ["BaseDetector", "DetectorError", "UltralyticsYoloDetector", "parse_ultralytics_result"]
