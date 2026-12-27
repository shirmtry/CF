"""CP08 operational usability tests: CLI validation, backup/restore, scripts, dashboard."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from store_assistant.cli import main
from store_assistant.config import PROJECT_ROOT, Settings
from store_assistant.demo import run_demo
from store_assistant.storage.database import Database


def _cli_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("STORE_ASSISTANT_ENV", "development")
    monkeypatch.setenv("STORE_ASSISTANT_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("STORE_ASSISTANT_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("STORE_ASSISTANT_MODELS_DIR", str(tmp_path / "models"))


def test_backup_and_restore_roundtrip(settings, db):
    run_demo(settings, db, store_id="bk-store", camera_id="bk-cam", frames=20, fps=10.0)
    before = db.stats()
    assert before["events"] > 0 and before["evidence"] > 0

    backup_path = settings.backups_dir / "roundtrip.db"
    result = db.backup_to(backup_path)
    assert result["ok"] is True
    assert result["integrity"].lower() == "ok"
    assert Path(result["backup_path"]).is_file()
    assert result["size_bytes"] > 0 and len(result["sha256"]) == 64
    with pytest.raises(FileExistsError):
        db.backup_to(backup_path)
    assert db.backup_to(backup_path, overwrite=True)["ok"] is True

    db.upsert_store("after-backup", "Added later")
    db.delete_zone("bk-store-bk-cam-entrance")
    assert db.stats()["stores"] > before["stores"]

    restored = db.restore_from(backup_path)
    assert restored["integrity"] is True
    assert db.get_store("after-backup") is None
    assert db.stats() == before
    assert db.integrity_check() is True

    invalid = settings.backups_dir / "not-a-db.db"
    invalid.write_text("this is not sqlite", encoding="utf-8")
    with pytest.raises(ValueError):
        db.restore_from(invalid)
    # The live DB was not overwritten by the invalid restore attempt.
    assert db.stats() == before
    with pytest.raises(ValueError):
        db.inspect_sqlite_file(invalid)


def test_cli_validate_config_and_backup_restore(tmp_path, capsys, monkeypatch):
    data_dir = tmp_path / "ops-data"
    _cli_env(monkeypatch, tmp_path)

    code = main(["--data-dir", str(data_dir), "validate-config"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["valid"] is True
    assert out["environment"] == "development"
    assert out["statuses"]["database"] == "LIVE"
    assert "api_key" not in out["components"]["api_security"]["detail"].lower() or "not configured" in out["components"]["api_security"]["detail"].lower()

    outside = main(["--data-dir", "Z:/outside-workspace/data", "validate-config"])
    out_bad = json.loads(capsys.readouterr().out)
    assert outside == 1 and out_bad["valid"] is False
    assert any(e["code"] == "path_outside_workspace" for e in out_bad["errors"])

    assert main(["--data-dir", str(data_dir), "init-db"]) == 0
    capsys.readouterr()
    assert (
        main(
            [
                "--data-dir",
                str(data_dir),
                "demo",
                "--store-id",
                "ops-store",
                "--camera-id",
                "ops-cam",
                "--frames",
                "20",
                "--fps",
                "10",
            ]
        )
        == 0
    )
    capsys.readouterr()
    db_before = Database(data_dir / "store_assistant.db")
    stats_before = db_before.stats()

    backup = tmp_path / "ops-backup.db"
    assert main(["--data-dir", str(data_dir), "backup", "--output", str(backup)]) == 0
    backup_out = json.loads(capsys.readouterr().out)
    assert backup_out["ok"] is True and backup.is_file()
    assert main(["--data-dir", str(data_dir), "backup", "--output", str(backup)]) == 1
    capsys.readouterr()
    assert main(["--data-dir", str(data_dir), "backup", "--output", "Z:/outside/b.db"]) == 2
    assert "inside the workspace" in capsys.readouterr().err.lower()

    # Mutate live data after backup, then restore.
    db_before.upsert_store("post-backup-store", "Temporary")
    assert db_before.stats()["stores"] == stats_before["stores"] + 1
    assert main(["--data-dir", str(data_dir), "restore", "--input", str(backup)]) == 0
    restore_out = json.loads(capsys.readouterr().out)
    assert restore_out["integrity"] is True
    db_after = Database(data_dir / "store_assistant.db")
    assert db_after.get_store("post-backup-store") is None
    assert db_after.stats()["events"] == stats_before["events"]

    # Restore refuses to run while a server PID is alive.
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    pid_file = log_dir / "server.pid"
    import os

    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    code = main(["--data-dir", str(data_dir), "restore", "--input", str(backup)])
    assert code == 2
    assert "stop the server" in capsys.readouterr().err.lower()
    pid_file.unlink()

    # Missing backup file fails cleanly without touching the live DB.
    code = main(["--data-dir", str(data_dir), "restore", "--input", str(tmp_path / "missing.db")])
    assert code == 1
    capsys.readouterr()


def test_cli_production_validation_refuses_serve(tmp_path, capsys, monkeypatch):
    _cli_env(monkeypatch, tmp_path)
    monkeypatch.setenv("STORE_ASSISTANT_ENV", "production")
    data_dir = tmp_path / "prod-data"
    code = main(["--data-dir", str(data_dir), "validate-config"])
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["valid"] is False
    codes = {e["code"] for e in out["errors"]}
    assert "api_key_missing" in codes

    code = main(["--data-dir", str(data_dir), "serve", "--host", "127.0.0.1", "--port", "8099"])
    err = capsys.readouterr().err
    assert code == 2
    assert "configuration error" in err.lower()
    assert not (tmp_path / "logs" / "server.pid").exists()

    monkeypatch.setenv("STORE_ASSISTANT_ENV", "production")
    code = main(["--data-dir", str(data_dir), "demo", "--frames", "20"])
    assert code == 2
    assert "disabled in production" in capsys.readouterr().err.lower()


def test_windows_scripts_exist_and_have_required_flows():
    scripts = PROJECT_ROOT / "scripts"
    expected = {
        "start.ps1": ["store_assistant", "serve", "validate-config", "D:\\CF\\tools\\env.ps1"],
        "stop.ps1": ["server.pid", "Stop-Process"],
        "healthcheck.ps1": ["/health", "/api/readiness", "X-API-Key"],
        "validate-config.ps1": ["validate-config"],
        "backup.ps1": ["store_assistant", "backup"],
        "restore.ps1": ["store_assistant", "restore"],
    }
    for name, needles in expected.items():
        path = scripts / name
        assert path.is_file(), name
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            assert needle in text, (name, needle)
        assert "C:\\" not in text, f"{name} must not reference C:"


def test_dashboard_readiness_and_mode_distinction(settings, db):
    from fastapi.testclient import TestClient

    from store_assistant.api.app import create_app

    app = create_app(settings, db)
    client = TestClient(app)
    root = client.get("/").text
    assert "modeBadge" in root and "readinessGrid" in root
    for label in ("DEMO", "SIMULATION", "LIVE", "NOT_CONFIGURED", "NOT_VERIFIABLE", "ERROR"):
        assert label in root, label
    js = client.get("/assets/app.js").text
    for needle in ("loadReadiness", "runMode", "SIMULATION", "NOT_VERIFIABLE", "readinessGrid"):
        assert needle in js, needle
    css = client.get("/assets/styles.css").text
    for cls in (".badge.demo", ".badge.simulation", ".badge.live", ".badge.not_configured", ".badge.not_verifiable", ".badge.error"):
        assert cls in css, cls

    health = client.get("/health").json()
    assert health["environment"] == "development"
    assert health["components"]["database"] == "LIVE"
    assert health["config_valid"] is True

    readiness = client.get("/api/readiness").json()
    assert readiness["statuses"]["database"] == "LIVE"
    assert readiness["statuses"]["pos_webhook"] == "NOT_CONFIGURED"
    assert readiness["statuses"]["camera"] == "NOT_CONFIGURED"

    demo = client.post(
        "/api/demo/run",
        json={"store_id": "dash-store", "camera_id": "dash-cam", "frames": 20, "fps": 10.0},
    )
    assert demo.status_code == 200
    evidence = client.get("/api/evidence?store_id=dash-store").json()["evidence"]
    assert evidence and evidence[0]["metadata"]["data_mode"] == "SIMULATION"
    runs = client.get("/api/runs?store_id=dash-store").json()["runs"]
    assert "synthetic" in runs[0]["source"].lower()
