"""Frame ingestion package."""

from store_assistant.ingestion.frame_source import (
    FrameSource,
    FrameSourceError,
    ImageFolderSource,
    IngestionStats,
    OpenCVFrameSource,
    QueuedFrameSource,
    SyntheticFrameSource,
    is_live_source,
    make_frame_source,
    write_video,
)

__all__ = [
    "FrameSource",
    "FrameSourceError",
    "ImageFolderSource",
    "IngestionStats",
    "OpenCVFrameSource",
    "QueuedFrameSource",
    "SyntheticFrameSource",
    "is_live_source",
    "make_frame_source",
    "write_video",
]
