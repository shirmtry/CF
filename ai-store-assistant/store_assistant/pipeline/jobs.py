"""In-process background job manager for video pipeline runs."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from store_assistant.domain import iso, new_id, utcnow
from store_assistant.pipeline.shared import SharedPipeline


@dataclass(slots=True)
class PipelineJob:
    job_id: str
    store_id: str
    camera_id: str
    video_path: str
    status: str = "queued"
    created_at: datetime = field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    run_id: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "video_path": self.video_path,
            "status": self.status,
            "created_at": iso(self.created_at),
            "started_at": iso(self.started_at),
            "finished_at": iso(self.finished_at),
            "run_id": self.run_id,
            "result": self.result,
            "error": self.error,
        }


class PipelineJobManager:
    def __init__(
        self,
        pipeline_factory: Callable[[], SharedPipeline],
        *,
        max_jobs: int = 50,
    ) -> None:
        self._factory = pipeline_factory
        self._jobs: dict[str, PipelineJob] = {}
        self._lock = threading.Lock()
        self._max_jobs = max(1, int(max_jobs))

    def _prune_locked(self) -> None:
        if len(self._jobs) <= self._max_jobs:
            return
        finished = sorted(
            (job for job in self._jobs.values() if job.status in {"completed", "failed"}),
            key=lambda j: j.created_at,
        )
        for job in finished:
            if len(self._jobs) <= self._max_jobs:
                break
            self._jobs.pop(job.job_id, None)

    def submit(
        self,
        *,
        video_path: str,
        store_id: str,
        camera_id: str,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        job = PipelineJob(
            job_id=new_id("job"),
            store_id=store_id,
            camera_id=camera_id,
            video_path=video_path,
        )
        with self._lock:
            self._jobs[job.job_id] = job
            self._prune_locked()
        thread = threading.Thread(
            target=self._run,
            args=(job.job_id, dict(options or {})),
            name=f"pipeline-{job.job_id}",
            daemon=True,
        )
        thread.start()
        return job.to_dict()

    def _run(self, job_id: str, options: dict[str, Any]) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.status = "running"
            job.started_at = utcnow()
        try:
            pipeline = self._factory()
            result = pipeline.run_video(
                job.video_path,
                job.store_id,
                job.camera_id,
                **options,
            )
            with self._lock:
                job.run_id = result.run_id
                job.result = result.to_dict()
                job.status = "completed" if result.status != "failed" else "failed"
                if result.errors and result.status == "failed":
                    job.error = "; ".join(result.errors)
                job.finished_at = utcnow()
        except Exception as exc:
            with self._lock:
                job.status = "failed"
                job.error = f"{type(exc).__name__}: {exc}"
                job.finished_at = utcnow()

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_dict() if job else None

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
            return [job.to_dict() for job in jobs]
