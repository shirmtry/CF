"""Detector interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np

from store_assistant.domain import Detection


class DetectorError(RuntimeError):
    """Raised when the detector cannot load or run inference."""


class BaseDetector(ABC):
    """Person detector interface. Implementations must be thread-safe per instance."""

    name: str = "detector"

    @abstractmethod
    def detect(self, frame: np.ndarray) -> list[Detection]:
        raise NotImplementedError

    def detect_batch(self, frames: list[np.ndarray]) -> list[list[Detection]]:
        return [self.detect(frame) for frame in frames]

    def close(self) -> None:
        """Release model resources (optional)."""
