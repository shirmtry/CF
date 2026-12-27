"""CP08 Windows-native end-to-end test: real subprocess server over loopback HTTP."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from store_assistant.config import PROJECT_ROOT


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _server_env(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "STORE_ASSISTANT_ENV": "demo",
            "STORE_ASSISTANT_DATA_DIR": str(tmp_path / "data"),
            "STORE_ASSISTANT_CONFIG_DIR": str(tmp_path / "config"),
            "STORE_ASSISTANT_LOG_DIR": str(tmp_path / "logs"),
            "STORE_ASSISTANT_MODELS_DIR": str(tmp_path / "models"),
            "STORE_ASSISTANT_YOLO_DEVICE": "cpu",
            "STORE_ASSISTANT_API_KEY": "",
            "STORE_ASSISTANT_TELEGRAM_BOT_TOKEN": "",
            "STORE_ASSISTANT_TELEGRAM_CHAT_ID": "",
            "STORE_ASSISTANT_TELEGRAM_WEBHOOK_SECRET": "",
            "STORE_ASSISTANT_WEBHOOK_URL": "",
            "STORE_ASSISTANT_WEBHOOK_SECRET": "",
            "STORE_ASSISTANT_POS_WEBHOOK_SECRET": "",
            "TEMP": str(tmp_path / "tmp"),
            "TMP": str(tmp_path / "tmp"),
        }
    )
    (tmp_path / "tmp").mkdir(parents=True, exist_ok=True)
    return env


def _wait_health(base_url: str, proc: subprocess.Popen, timeout: float = 40.0) -> dict:
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            output = ""
            try:
                output = proc.stdout.read() if proc.stdout else ""
            except Exception:
                pass
            pytest.fail(f"server exited early with code {proc.returncode}: {output[-2000:]}")
        try:
            resp = httpx.get(f"{base_url}/health", timeout=2.0)
            if resp.status_code == 200:
                return resp.json()
            last_error = f"HTTP {resp.status_code}"
        except Exception as exc:  # connection refused while starting
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(0.25)
    pytest.fail(f"server did not become healthy within {timeout}s: {last_error}")


def _server_pid(pid_file: Path) -> int:
    assert pid_file.is_file(), "serve did not write logs/server.pid"
    return int(pid_file.read_text(encoding="utf-8").strip())


def _stop(proc: subprocess.Popen, pid_file: Path | None = None) -> None:
    """Stop the venv launcher and the actual server child recorded in server.pid."""
    import psutil

    if pid_file is not None and pid_file.is_file():
        try:
            server_pid = int(pid_file.read_text(encoding="utf-8").strip())
            if server_pid != proc.pid and psutil.pid_exists(server_pid):
                psutil.Process(server_pid).terminate()
        except (OSError, ValueError, psutil.Error):
            pass
    if proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
    deadline = time.time() + 10
    while pid_file is not None and pid_file.is_file() and time.time() < deadline:
        try:
            server_pid = int(pid_file.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            break
        if not psutil.pid_exists(server_pid) or not psutil.Process(server_pid).is_running():
            break
        if not psutil.Process(server_pid).is_running():
            break
        time.sleep(0.1)


def test_windows_native_serve_health_demo_shutdown_and_stale_pid_recovery(tmp_path):
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = _server_env(tmp_path)
    cmd = [
        sys.executable,
        "-m",
        "store_assistant",
        "serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--log-level",
        "warning",
    ]
    pid_file = tmp_path / "logs" / "server.pid"

    proc = subprocess.Popen(
        cmd,
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        health = _wait_health(base, proc)
        assert health["status"] == "ok"
        assert health["environment"] == "demo"
        assert health["mode"] == "DEMO"
        assert health["db"] is True
        import psutil

        first_pid = _server_pid(pid_file)
        assert first_pid > 0 and psutil.pid_exists(first_pid)

        page = httpx.get(f"{base}/", timeout=5.0)
        assert page.status_code == 200 and "zoneCanvas" in page.text
        assert "readinessGrid" in page.text

        readiness = httpx.get(f"{base}/api/readiness", timeout=10.0)
        assert readiness.status_code == 200
        body = readiness.json()
        assert body["environment"] == "demo" and body["mode"] == "DEMO"
        assert body["statuses"]["database"] == "LIVE"
        assert body["statuses"]["pos_webhook"] == "NOT_CONFIGURED"
        assert body["statuses"]["camera"] == "NOT_CONFIGURED"

        demo = httpx.post(
            f"{base}/api/demo/run",
            json={"store_id": "e2e-store", "camera_id": "e2e-cam", "frames": 20, "fps": 10.0},
            timeout=30.0,
        )
        assert demo.status_code == 200, demo.text
        demo_body = demo.json()
        assert demo_body["simulation"] is True
        assert demo_body["run"]["status"] == "completed"
        assert demo_body["run"]["frames_processed"] == 20
        evidence = httpx.get(f"{base}/api/evidence?store_id=e2e-store", timeout=10.0).json()["evidence"]
        assert evidence and evidence[0]["metadata"]["data_mode"] == "SIMULATION"
        image = httpx.get(f"{base}/api/evidence/{evidence[0]['evidence_id']}/image", timeout=10.0)
        assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"

        # Bounded job API still works in the real process.
        jobs = httpx.get(f"{base}/api/pipeline/jobs", timeout=10.0)
        assert jobs.status_code == 200 and "jobs" in jobs.json()

        log_file = tmp_path / "logs" / "store_assistant.log"
        assert log_file.is_file()
    finally:
        _stop(proc, pid_file)

    # A terminated process cannot remove its PID file; a new serve must treat it as stale and start.
    stale_pid = _server_pid(pid_file)
    import psutil

    deadline = time.time() + 10
    while psutil.pid_exists(stale_pid) and time.time() < deadline:
        time.sleep(0.1)
    proc2 = subprocess.Popen(
        cmd,
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        health2 = _wait_health(base, proc2)
        assert health2["status"] == "ok"
        second_pid = _server_pid(pid_file)
        assert second_pid > 0 and second_pid != stale_pid
        # Persisted demo data from the first process is still present after restart.
        evidence2 = httpx.get(f"{base}/api/evidence?store_id=e2e-store", timeout=10.0).json()
        assert evidence2["count"] >= 1
        runs = httpx.get(f"{base}/api/runs?store_id=e2e-store", timeout=10.0).json()
        assert runs["count"] >= 1
    finally:
        _stop(proc2, pid_file)
        if pid_file.exists():
            pid_file.unlink()
