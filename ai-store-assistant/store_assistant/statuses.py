"""Canonical status vocabulary shared by readiness, dashboard and data provenance.

Required user-facing distinction:
  DEMO            - application is running in explicit demo mode
  SIMULATION      - data comes from synthetic frames / scripted detector / benchmark
  LIVE            - component operational and/or data comes from a real live source
  NOT_CONFIGURED  - optional component has no configuration
  NOT_VERIFIABLE  - configuration exists but was not/cannot be verified (no credentials, no probe)
  ERROR           - configuration invalid or verification failed
"""

from __future__ import annotations

STATUS_DEMO = "DEMO"
STATUS_SIMULATION = "SIMULATION"
STATUS_LIVE = "LIVE"
STATUS_NOT_CONFIGURED = "NOT_CONFIGURED"
STATUS_NOT_VERIFIABLE = "NOT_VERIFIABLE"
STATUS_ERROR = "ERROR"

ALL_STATUSES = (
    STATUS_DEMO,
    STATUS_SIMULATION,
    STATUS_LIVE,
    STATUS_NOT_CONFIGURED,
    STATUS_NOT_VERIFIABLE,
    STATUS_ERROR,
)

COMPONENT_STATUSES = (
    STATUS_LIVE,
    STATUS_NOT_CONFIGURED,
    STATUS_NOT_VERIFIABLE,
    STATUS_ERROR,
)

_LIVE_SCHEME_PREFIXES = (
    "rtsp://",
    "rtsps://",
    "rtmp://",
    "rtmps://",
    "rtp://",
    "udp://",
    "tcp://",
    "http://",
    "https://",
)


def source_data_mode(source: str | None) -> str:
    """Classify a pipeline run source into SIMULATION, LIVE or RECORDED."""
    text = str(source or "").strip().lower()
    if not text:
        return "UNKNOWN"
    if "synthetic" in text or "benchmark" in text or "demo" in text or "simulation" in text:
        return STATUS_SIMULATION
    if text.startswith(_LIVE_SCHEME_PREFIXES) or text.isdigit():
        return STATUS_LIVE
    return "RECORDED"
