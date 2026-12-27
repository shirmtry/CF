"""CP08 persistent background job manager tests (SQLite + crash/restart recovery)."""

from __future__ import annotations

import json
import threading
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from store_assistant.api.app import create_app
from store_assistant.cli import main
from store_assistant.detection import BaseDetector
from store_assistant.domain import BBox, Detection, PipelineResult, iso, utcnow
from store_assistant.ingestion.frame_source import write_video
from store_assistant.pipeline import JobQueueFullError, PipelineJobManager, SharedPipeline
from store_assistant.storage.database import Database


class StaticDetector(BaseDetector):
    name = "static-test"

    def __init__(self, detections=None):
        self.detections = list(detections or [])
        self.calls = 0

    def detect(self, frame):
        self.calls += 1
        return list(self.detections)


def _auth_path(tmp_path, name="clip.avi", frames=2):
    path = tmp_path / name
    images = [np.zeros((96, 128, 3), dtype=np.uint8) for _ in range(frames)]
    write_video(path, images, fps=5.0)
    return path


def _pipeline_factory(settings, db, detections):
    calls = {"count": 0}

    def factory():
        calls["count"] += 1
        return SharedPipeline(settings, db, StaticDetector(detections))

    return factory, calls


def _raw_job(job_id, video_path, *, status="queued"):
    now = iso(utcnow())
    return {
        "job_id": job_id,
        "store_id": "store-1",
        "camera_id": "cam-1",
        "video_path": str(video_path),
        "status": status,
        "created_at": now,
        "started_at": None,
        "finished_at": None,
        "run_id": None,
        "result": None,
        "error": None,
    }


def test_job_lifecycle_persists_and_survives_manager_restart(settings, db, tmp_path):
    video = _auth_path(tmp_path)
    detections = [Detection(BBox(20, 10, 60, 80), 0.9)]
    factory1, calls1 = _pipeline_factory(settings, db, detections)
    manager1 = PipelineJobManager(factory1, db=db, auto_recover=False)
    submitted = manager1.submit(
        video_path=str(video),
        store_id="store-1",
        camera_id="cam-1",
        options={"max_frames": 2, "auto_pos_audit": False},
    )
    assert submitted["status"] == "queued"
    done = manager1.wait_for(submitted["job_id"], timeout=20)
    assert done is not None and done["status"] == "completed", done
    assert done["run_id"] and done["result"]["frames_processed"] == 2
    assert done["started_at"] and done["finished_at"] and done["error"] is None
    assert calls1["count"] == 1

    raw = db.get_job(done["job_id"])
    assert raw is not None
    assert raw["status"] == "completed"
    assert raw["options"] == {"max_frames": 2, "auto_pos_audit": False}
    assert raw["run_id"] == done["run_id"]
    assert db.job_counts() == {"queued": 0, "running": 0, "completed": 1, "failed": 0}

    # Simulated restart: a new manager on the same DB reads persisted state.
    factory2, calls2 = _pipeline_factory(settings, db, detections)
    manager2 = PipelineJobManager(factory2, db=db)
    persisted = manager2.get(done["job_id"])
    assert persisted["status"] == "completed"
    assert persisted["run_id"] == done["run_id"]
    assert persisted["result"]["frames_processed"] == 2
    assert "options" not in persisted
    assert calls2["count"] == 0  # completed job is not re-run
    assert [j["job_id"] for j in manager2.list()] == [done["job_id"]]
    assert len(db.list_runs(store_id="store-1")) == 1


def test_crash_recovery_marks_running_jobs_failed_and_never_reruns(db, tmp_path):
    video = _auth_path(tmp_path)
    db.insert_job(_raw_job("job_crashed", video), options={"max_frames": 1})
    assert db.transition_job("job_crashed", "queued", "running", started_at=iso(utcnow())) is True
    stale_run = PipelineResult(
        run_id="run_stale",
        store_id="store-1",
        camera_id="cam-1",
        source=str(video),
        status="running",
        started_at=utcnow(),
    )
    db.upsert_run(stale_run)

    calls = {"n": 0}

    def spy_factory():
        calls["n"] += 1
        raise AssertionError("interrupted job must not be re-run")

    manager = PipelineJobManager(spy_factory, db=db)
    job = manager.get("job_crashed")
    assert job["status"] == "failed"
    assert "Interrupted by server restart" in job["error"]
    assert "not re-run" in job["error"]
    assert job["finished_at"] is not None
    assert calls["n"] == 0
    assert manager.recovery["failed_interrupted"] == ["job_crashed"]
    assert db.job_counts() == {"queued": 0, "running": 0, "completed": 0, "failed": 1}

    run = db.get_run("run_stale")
    assert run["status"] == "failed"
    assert any("Interrupted by server restart" in e for e in run["errors"])
    assert manager.recovery["failed_runs"] == 1

    # Repeated recovery is idempotent and still never runs the job.
    second = manager.recover()
    assert second["failed_interrupted"] == [] and second["requeued"] == []
    assert calls["n"] == 0
    assert manager.get("job_crashed")["status"] == "failed"


def test_queued_job_resumes_exactly_once_after_restart(settings, db, tmp_path):
    video = _auth_path(tmp_path)
    db.insert_job(_raw_job("job_queued", video), options={"max_frames": 2})
    detections = [Detection(BBox(20, 10, 60, 80), 0.9)]
    factory, calls = _pipeline_factory(settings, db, detections)
    manager = PipelineJobManager(factory, db=db)
    assert manager.recovery["requeued"] == ["job_queued"]

    done = manager.wait_for("job_queued", timeout=20)
    assert done["status"] == "completed", done
    assert done["run_id"]
    assert calls["count"] == 1
    assert len(db.list_runs(store_id="store-1")) == 1

    # A second recovery on the same manager must not schedule the job again.
    again = manager.recover()
    assert again["requeued"] == []
    time.sleep(0.2)
    assert calls["count"] == 1
    assert manager.get("job_queued")["status"] == "completed"

    # Another manager after completion also does nothing.
    factory2, calls2 = _pipeline_factory(settings, db, detections)
    manager2 = PipelineJobManager(factory2, db=db)
    assert manager2.get("job_queued")["status"] == "completed"
    assert calls2["count"] == 0


def test_job_errors_are_persisted_and_secrets_are_sanitized(db):
    def failing_factory():
        raise RuntimeError("boom token=supersecret123 api_key=another-secret")

    manager = PipelineJobManager(failing_factory, db=db, auto_recover=False)
    job = manager.submit(video_path="missing.avi", store_id="store-1", camera_id="cam-1")
    done = manager.wait_for(job["job_id"], timeout=10)
    assert done["status"] == "failed"
    assert "RuntimeError" in done["error"]
    assert "supersecret123" not in done["error"]
    assert "another-secret" not in done["error"]
    raw = db.get_job(job["job_id"])
    assert raw["status"] == "failed" and raw["finished_at"] is not None
    assert "supersecret123" not in raw["error"]
    assert raw["result"] is None

    def failed_result_factory():
        class FailedPipeline:
            def run_video(self, video_path, store_id, camera_id, **options):
                return PipelineResult(
                    run_id="run_failed_1",
                    store_id=store_id,
                    camera_id=camera_id,
                    source=video_path,
                    status="failed",
                    errors=["DetectorError: scripted failure"],
                )

        return FailedPipeline()

    manager2 = PipelineJobManager(failed_result_factory, db=db, auto_recover=False)
    job2 = manager2.submit(video_path="x.avi", store_id="store-1", camera_id="cam-1")
    done2 = manager2.wait_for(job2["job_id"], timeout=10)
    assert done2["status"] == "failed"
    assert done2["run_id"] == "run_failed_1"
    assert "DetectorError" in done2["error"]
    assert done2["result"]["status"] == "failed"


def test_bounded_pending_queue_and_history_pruning(db):
    gate = threading.Event()

    def slow_factory():
        class SlowPipeline:
            def run_video(self, video_path, store_id, camera_id, **options):
                gate.wait(10)
                return PipelineResult(
                    run_id="run_slow_1",
                    store_id=store_id,
                    camera_id=camera_id,
                    source=video_path,
                    status="completed",
                )

        return SlowPipeline()

    manager = PipelineJobManager(slow_factory, db=db, max_pending=1, auto_recover=False)
    first = manager.submit(video_path="a.avi", store_id="store-1", camera_id="cam-1")
    deadline = time.time() + 5
    while time.time() < deadline:
        if manager.get(first["job_id"])["status"] == "running":
            break
        time.sleep(0.02)
    assert manager.get(first["job_id"])["status"] == "running"
    with pytest.raises(JobQueueFullError):
        manager.submit(video_path="b.avi", store_id="store-1", camera_id="cam-1")
    gate.set()
    assert manager.wait_for(first["job_id"], timeout=10)["status"] == "completed"

    class FastPipeline:
        def run_video(self, video_path, store_id, camera_id, **options):
            return PipelineResult(
                run_id=f"run_{store_id}",
                store_id=store_id,
                camera_id=camera_id,
                source=video_path,
                status="completed",
            )

    pruner = PipelineJobManager(lambda: FastPipeline(), db=db, max_jobs=2, max_pending=10, auto_recover=False)
    ids = []
    for i in range(4):
        job = pruner.submit(video_path=f"{i}.avi", store_id="store-1", camera_id="cam-1")
        ids.append(job["job_id"])
        assert pruner.wait_for(job["job_id"], timeout=10)["status"] == "completed"
    remaining = {row["job_id"] for row in db.list_jobs(limit=50)}
    assert len(remaining) <= 2
    assert ids[-1] in remaining  # newest finished job kept


def test_api_jobs_persist_across_app_restart_and_queue_full_returns_503(settings, db, tmp_path):
    video = settings.videos_dir / "api_clip.avi"
    images = [np.zeros((96, 128, 3), dtype=np.uint8) for _ in range(2)]
    write_video(video, images, fps=5.0)
    detections = [Detection(BBox(20, 10, 60, 80), 0.9)]
    factory1, _ = _pipeline_factory(settings, db, detections)
    app1 = create_app(settings, db, pipeline_factory=factory1)
    client1 = TestClient(app1)
    resp = client1.post(
        "/api/pipeline/run",
        json={"video_path": "api_clip.avi", "store_id": "store-1", "camera_id": "cam-1"},
    )
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["job"]["job_id"]
    deadline = time.time() + 20
    final = None
    while time.time() < deadline:
        final = client1.get(f"/api/pipeline/jobs/{job_id}").json()["job"]
        if final["status"] in ("completed", "failed"):
            break
        time.sleep(0.05)
    assert final and final["status"] == "completed", final
    run_id = final["run_id"]

    factory2, calls2 = _pipeline_factory(settings, db, detections)
    app2 = create_app(settings, db, pipeline_factory=factory2)
    client2 = TestClient(app2)
    after = client2.get(f"/api/pipeline/jobs/{job_id}").json()["job"]
    assert after["status"] == "completed" and after["run_id"] == run_id
    assert calls2["count"] == 0
    listed = client2.get("/api/pipeline/jobs").json()
    assert listed["count"] >= 1 and any(j["job_id"] == job_id for j in listed["jobs"])

    class FullManager:
        def submit(self, **kwargs):
            raise JobQueueFullError("Job queue is full")

        def list(self):
            return []

        def get(self, job_id):
            return None

    app3 = create_app(settings, db, job_manager=FullManager())
    client3 = TestClient(app3)
    full = client3.post("/api/pipeline/run", json={"video_path": "api_clip.avi"})
    assert full.status_code == 503
    assert full.headers.get("retry-after") == "2"


def test_cli_jobs_lists_persisted_jobs(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("STORE_ASSISTANT_ENV", "development")
    monkeypatch.setenv("STORE_ASSISTANT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("STORE_ASSISTANT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("STORE_ASSISTANT_MODELS_DIR", str(tmp_path / "models"))
    data_dir = tmp_path / "jobs-data"
    db = Database(data_dir / "store_assistant.db")
    db.init_schema()
    db.insert_job(_raw_job("job_cli_1", "clip.avi"), options={})
    assert main(["--data-dir", str(data_dir), "jobs"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["count"] == 1
    assert out["jobs"][0]["job_id"] == "job_cli_1"
    assert out["counts"]["queued"] == 1
    assert "options" not in out["jobs"][0]
