"""Background pipeline job manager with SQLite persistence and restart recovery."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from store_assistant.domain import iso, new_id, utcnow
from store_assistant.logging_setup import get_logger, sanitize_text
from store_assistant.pipeline.shared import SharedPipeline
from store_assistant.storage.database import Database

INTERRUPTED_ERROR = "Interrupted by server restart (previous status: running); not re-run automatically"

JOB_PUBLIC_KEYS = (
    "job_id",
    "store_id",
    "camera_id",
    "video_path",
    "status",
    "created_at",
    "started_at",
    "finished_at",
    "run_id",
    "result",
    "error",
)


class JobQueueFullError(RuntimeError):
    """Raised when the bounded pending-job queue is full."""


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
    """Runs video pipeline jobs in daemon threads and persists state in SQLite.

    Lifecycle:
      - ``submit`` persists a ``queued`` job, then starts a worker thread.
      - A job atomically transitions ``queued -> running`` (only one worker can win).
      - Terminal transitions are ``completed`` or ``failed`` with timestamps/error.
      - ``recover`` (also run at manager startup when a Database is supplied):
          * jobs left ``running`` by a crash are marked ``failed`` and are NOT re-run;
          * stale ``running`` pipeline runs are marked failed with an interruption error;
          * jobs still ``queued`` are resumed exactly once.
    Concurrency is bounded by ``max_concurrent`` and the pending queue by ``max_pending``.
    """

    def __init__(
        self,
        pipeline_factory: Callable[[], SharedPipeline],
        *,
        db: Database | None = None,
        max_jobs: int = 50,
        max_concurrent: int = 1,
        max_pending: int = 16,
        auto_recover: bool = True,
    ) -> None:
        self._factory = pipeline_factory
        self._db = db
        self._jobs: dict[str, PipelineJob] = {}
        self._memory_options: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._max_jobs = max(1, int(max_jobs))
        self._max_concurrent = max(1, int(max_concurrent))
        self._max_pending = max(1, int(max_pending))
        self._semaphore = threading.BoundedSemaphore(self._max_concurrent)
        self._scheduled: set[str] = set()
        self._log = get_logger("jobs")
        self.recovery: dict[str, Any] | None = None
        if self._db is not None and auto_recover:
            self.recovery = self.recover()

    # ------------------------------------------------------------------ recovery
    def recover(self) -> dict[str, Any]:
        """Recover persisted job/run state after a restart without duplicating work."""
        if self._db is None:
            return {"failed_interrupted": [], "requeued": [], "failed_runs": 0}
        timestamp = iso(utcnow())
        failed_jobs = self._db.fail_running_jobs(INTERRUPTED_ERROR, timestamp)
        failed_runs = self._db.fail_interrupted_runs(INTERRUPTED_ERROR, timestamp)
        if failed_jobs:
            self._log.warning(
                "Marked %d interrupted job(s) as failed (not re-run): %s",
                len(failed_jobs),
                ", ".join(failed_jobs),
            )
        if failed_runs:
            self._log.warning("Marked %d interrupted pipeline run(s) as failed", failed_runs)
        requeued: list[str] = []
        for row in self._db.queued_jobs():
            options = dict(row.get("options") or {})
            if self._schedule(row["job_id"], options):
                requeued.append(row["job_id"])
        result = {"failed_interrupted": failed_jobs, "requeued": requeued, "failed_runs": failed_runs}
        self.recovery = result
        return result

    # -------------------------------------------------------------------- helpers
    @staticmethod
    def _public(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {key: row.get(key) for key in JOB_PUBLIC_KEYS}

    def _pending_count(self) -> int:
        if self._db is not None:
            counts = self._db.job_counts()
            return int(counts.get("queued", 0)) + int(counts.get("running", 0))
        return sum(1 for job in self._jobs.values() if job.status in ("queued", "running"))

    def _prune_memory_locked(self) -> None:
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
            self._memory_options.pop(job.job_id, None)

    def _schedule(self, job_id: str, options: dict[str, Any]) -> bool:
        with self._lock:
            if job_id in self._scheduled:
                return False
            self._scheduled.add(job_id)
        try:
            thread = threading.Thread(
                target=self._run_tracked,
                args=(job_id, options),
                name=f"pipeline-{job_id}",
                daemon=True,
            )
            thread.start()
        except Exception:
            with self._lock:
                self._scheduled.discard(job_id)
            raise
        return True

    def _run_tracked(self, job_id: str, options: dict[str, Any]) -> None:
        try:
            self._run(job_id, options)
        finally:
            with self._lock:
                self._scheduled.discard(job_id)

    # --------------------------------------------------------------------- public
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
        clean_options = dict(options or {})
        with self._lock:
            pending = self._pending_count()
            if pending >= self._max_pending:
                raise JobQueueFullError(
                    f"Job queue is full ({pending}/{self._max_pending} pending); retry later"
                )
            if self._db is not None:
                self._db.insert_job(job.to_dict(), options=clean_options)
                self._db.prune_jobs(self._max_jobs)
            else:
                self._jobs[job.job_id] = job
                self._memory_options[job.job_id] = clean_options
                self._prune_memory_locked()
        self._schedule(job.job_id, clean_options)
        if self._db is not None:
            persisted = self._public(self._db.get_job(job.job_id))
            return persisted or job.to_dict()
        return job.to_dict()

    def _run(self, job_id: str, options: dict[str, Any]) -> None:
        self._semaphore.acquire()
        try:
            if self._db is not None:
                row = self._db.get_job(job_id)
                if row is None or row.get("status") != "queued":
                    return
                if not self._db.transition_job(
                    job_id, "queued", "running", started_at=iso(utcnow())
                ):
                    return
                video_path = row["video_path"]
                store_id = row["store_id"]
                camera_id = row["camera_id"]
            else:
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is None or job.status != "queued":
                        return
                    job.status = "running"
                    job.started_at = utcnow()
                    video_path, store_id, camera_id = job.video_path, job.store_id, job.camera_id

            result = None
            run_id: str | None = None
            error: str | None = None
            status = "failed"
            try:
                pipeline = self._factory()
                result = pipeline.run_video(video_path, store_id, camera_id, **options)
                result_status = getattr(result, "status", "completed")
                result_errors = list(getattr(result, "errors", []) or [])
                run_id = getattr(result, "run_id", None)
                if result_status == "failed":
                    status = "failed"
                    error = "; ".join(result_errors) if result_errors else "pipeline run failed"
                else:
                    status = "completed"
            except Exception as exc:
                status = "failed"
                error = sanitize_text(f"{type(exc).__name__}: {exc}")
            if error:
                error = sanitize_text(error)
            result_payload = None
            if result is not None:
                to_dict = getattr(result, "to_dict", None)
                result_payload = to_dict() if callable(to_dict) else None
            finished_at = utcnow()
            if self._db is not None:
                updated = self._db.finish_job(
                    job_id,
                    status=status,
                    finished_at=iso(finished_at),
                    run_id=run_id,
                    result=result_payload,
                    error=error,
                )
                if not updated:
                    self._log.warning(
                        "Job %s finished after its state was recovered elsewhere; result not overwritten",
                        job_id,
                    )
            else:
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        job.run_id = run_id
                        job.result = result_payload
                        job.status = status
                        job.error = error
                        job.finished_at = finished_at
            if status == "failed":
                self._log.warning("Job %s failed: %s", job_id, error)
            else:
                self._log.info("Job %s completed (run_id=%s)", job_id, run_id)
        finally:
            self._semaphore.release()

    def get(self, job_id: str) -> dict[str, Any] | None:
        if self._db is not None:
            return self._public(self._db.get_job(job_id))
        with self._lock:
            job = self._jobs.get(job_id)
            return job.to_dict() if job else None

    def list(self) -> list[dict[str, Any]]:
        if self._db is not None:
            return [self._public(row) or {} for row in self._db.list_jobs(limit=self._max_jobs)]
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
            return [job.to_dict() for job in jobs]

    def wait_for(self, job_id: str, timeout: float = 30.0) -> dict[str, Any] | None:
        """Poll until a job reaches a terminal state or the timeout expires."""
        deadline = time.monotonic() + float(timeout)
        while True:
            job = self.get(job_id)
            if job is None or job.get("status") in ("completed", "failed"):
                return job
            if time.monotonic() >= deadline:
                return job
            time.sleep(0.05)
