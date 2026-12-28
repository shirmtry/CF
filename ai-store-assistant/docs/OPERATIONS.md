# Operations — AI Store Assistant (Windows-native, D: only)

This guide covers day-to-day operation: environment selection, configuration validation, start/stop, health checks, logs, SQLite backup/restore and troubleshooting.

> All commands are Windows-native PowerShell. Source `D:\CF\tools\env.ps1` first (the scripts do this automatically). No C: project paths, no Linux/WSL/Docker.

## 1. Environments

`STORE_ASSISTANT_ENV` selects behaviour (`demo`, `development`, `production`; default `development`).

| Environment | Demo endpoint/CLI | API protection | Other rules |
|---|---|---|---|
| `demo` | allowed (data labelled `simulation: true`) | optional on loopback | UI shows `DEMO` badge |
| `development` | allowed (synthetic runs labelled `SIMULATION`) | optional on loopback; non-loopback bind requires API key | default |
| `production` | **disabled** (`403` / CLI exit 2) | `STORE_ASSISTANT_API_KEY` required (>= 16 chars) | strict validation: weights present, webhook URL https + signing credential, Telegram webhook secret when bot configured, POS webhook secret >= 16 chars when used, secrets not weak |

`serve` and `scripts/start.ps1` run validation before binding and refuse to start when the configuration is invalid for the selected environment. Synthetic/demo data cannot be generated in production.

## 2. Configuration validation / readiness

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m store_assistant validate-config --host 127.0.0.1 --port 8000
# or
.\scripts\validate-config.ps1 -BindHost 127.0.0.1 -Port 8000
```

The JSON report lists `environment`, `mode`, `valid`, `errors[]`, `warnings[]` and `components` with a status for each component.

Status vocabulary (also shown on the dashboard):

| Status | Meaning |
|---|---|
| `DEMO` | application is in explicit demo environment/mode |
| `SIMULATION` | data generated from synthetic frames / scripted detector (demo, benchmark, tests) |
| `LIVE` | component operational/verified, or data produced from a live source |
| `NOT_CONFIGURED` | optional component has no configuration (e.g. Telegram, POS webhook, cameras) |
| `NOT_VERIFIABLE` | configuration exists but could not be verified (no probe permission, no test message, no credentials) |
| `ERROR` | invalid configuration or failed verification |

Components checked: `storage`, `database`, `api_security`, `yolo`, `camera`, `telegram`, `telegram_webhook`, `alert_webhook`, `pos_import`, `pos_webhook`, `jobs`, `logging`.

Live HTTP readiness report (API key protected if configured): `GET /api/readiness`. `GET /health` exposes a public summary (`environment`, `mode`, component statuses, DB ping, YOLO availability, redacted settings).

**What is not verified automatically:**
- RTSP cameras are only validated for URL format; no network connection is made unless an explicit probe with `allow_live=true` is requested (see `docs/INTEGRATION.md`).
- Telegram token format is validated but no test message is sent.
- Outbound webhook URL is validated but not called.
- YOLO readiness checks package + weights presence; inference is verified by tests/benchmarks, not by `/health`.

## 3. Start and stop

Foreground:

```powershell
.\scripts\start.ps1 -BindHost 127.0.0.1 -Port 8000
# Ctrl+C to stop
```

Background (writes `logs\server.pid` and `logs\server.stdout.log` / `server.stderr.log`):

```powershell
.\scripts\start.ps1 -Background -BindHost 127.0.0.1 -Port 8000
.\scripts\healthcheck.ps1 -BindHost 127.0.0.1 -Port 8000
.\scripts\stop.ps1
```

Equivalent direct CLI:

```powershell
.\.venv\Scripts\python.exe -m store_assistant serve --host 127.0.0.1 --port 8000 --log-level info
```

`serve` writes `logs\server.pid`, refuses to start if another live server PID is recorded, and removes the PID file on exit. `stop.ps1` terminates the recorded PID and removes the file. Because the process is terminated, a pipeline run in progress is treated as interrupted on the next start (see jobs below); SQLite WAL keeps committed data safe.

## 4. Health checks

```powershell
.\scripts\healthcheck.ps1 -RequireReadiness
# or
.\.venv\Scripts\python.exe -c "import httpx; print(httpx.get('http://127.0.0.1:8000/health').json())"
```

- `GET /health` → `200` with `status: ok|degraded`, `db`, `yolo`, `environment`, `mode`, component statuses.
- `GET /api/readiness` → full validation report.
- Dashboard `http://127.0.0.1:8000/` → top badge shows environment mode (`DEMO` / `DEVELOPMENT` / `LIVE`), readiness panel shows each component status, run and evidence cards carry `SIMULATION` / `LIVE` / `RECORDED` badges so simulated data is never mistaken for real camera data.

When `STORE_ASSISTANT_API_KEY` is set, pass it to `/api/readiness` via `X-API-Key` (for the script: `-ApiKey` parameter or `$env:STORE_ASSISTANT_API_KEY`).

## 5. Logs and error reporting

- Application log: `logs\store_assistant.log` (rotating: default 5 MB × 3 backups; `STORE_ASSISTANT_LOG_MAX_BYTES`, `STORE_ASSISTANT_LOG_BACKUP_COUNT`, `STORE_ASSISTANT_LOG_LEVEL`).
- Background start stdout/stderr: `logs\server.stdout.log`, `logs\server.stderr.log`.
- The application formatter redacts common credential patterns from messages and tracebacks, including Telegram bot tokens, URL user information, query strings and bearer tokens. Treat server stdout, stderr and third-party diagnostics as sensitive. Keep credentials out of filenames, URL paths, command history and free text.
- Unhandled API errors are logged sanitized and returned as `500 {"detail": "Internal server error"}`; SQLite lock/busy errors return `503` with `Retry-After: 2`.
- Job errors and pipeline `errors[]` are persisted in SQLite with the job/run status.

## 6. SQLite backup and restore

```powershell
# consistent online backup (SQLite backup API), default under data\backups\
.\scripts\backup.ps1
.\scripts\backup.ps1 -Output D:\CF\ai-store-assistant\data\backups\pre-upgrade.db

# stop server first, then restore (validates integrity + required tables before writing)
.\scripts\stop.ps1
.\scripts\restore.ps1 -Input D:\CF\ai-store-assistant\data\backups\pre-upgrade.db -Yes
```

- Backups include `sha256`, `size_bytes` and `PRAGMA integrity_check` result. Existing destinations are not overwritten without `-Force`.
- Restore refuses when a live `logs\server.pid` exists, validates the backup file, then restores via the SQLite backup API and re-runs schema initialization (so older backups gain new tables).
- Backup/restore paths must stay inside `D:\CF`.
- The database and backups contain configured camera URIs, POS data, event history and evidence references. Restrict access to authorized operators and use protected storage. The backup API copies SQLite only. Keep any required media separately and verify a restore in an isolated data directory before replacing operational data.

## 7. Evidence retention and deletion

- Evidence snapshots (JPEG + SHA-256 metadata) are stored under `data\evidence` (ignored by Git).
- Default retention: 30 days (`evidence_retention_days`). Delete older evidence explicitly:
  ```powershell
  .\.venv\Scripts\python.exe -m store_assistant cleanup-evidence --retention-days 30
  # or POST /api/evidence/cleanup?retention_days=30 (API key protected)
  ```
- Keep a positive `STORE_ASSISTANT_LOG_BACKUP_COUNT` for size-based rotation. A zero count disables rollover of the file.
- Evidence cleanup runs on request. Manage source video, SQLite history, exports, logs and backup retention separately. Telegram messages and outbound alert JSON can contain business data. Review recipients and the [privacy checklist](../reports/security-privacy-review.md) before enabling delivery.

## 8. Troubleshooting

| Symptom | Check / action |
|---|---|
| `ConfigurationError` at start | Run `validate-config`; fix listed component codes (e.g. `api_security.api_key_missing`, `yolo.cuda_unavailable`, `storage.path_outside_workspace`). |
| `Refusing to create directory outside workspace` | A path env var points outside `D:\CF`; fix `STORE_ASSISTANT_*_DIR`. |
| `server already running (pid ...)` | Stop the old process with `.\scripts\stop.ps1` or remove a stale `logs\server.pid`. |
| `/health` says `degraded` | DB ping failed; check DB path permissions and disk space, run `validate-config`. |
| YOLO `weights_present: false` | Download `yolov8n.pt` into `models\` (see `docs/WINDOWS_SETUP.md`). |
| CUDA requested but unavailable | `STORE_ASSISTANT_YOLO_DEVICE=cpu` (torch is CPU-only here; readiness reports `yolo.cuda_unavailable`). |
| Camera shows `NOT_VERIFIABLE` | URL format is valid but no probe was run. Use `POST /api/cameras/{id}/probe` with `{"allow_live": true}` only when a live connection is authorised. |
| POS webhook returns `503` "not configured" | Set `STORE_ASSISTANT_POS_WEBHOOK_SECRET` and restart; readiness component `pos_webhook` should become `LIVE`. |
| Telegram webhook returns `503`, `401` or `403` | Check that a webhook secret is configured, the secret header matches and the update comes from the selected chat. Stop automatic retries while configuration is incomplete. |
| API returns `401` | Send `X-API-Key` matching `STORE_ASSISTANT_API_KEY`. |
| API returns `503` with `Retry-After` | SQLite busy/locked; retry after the indicated delay. POS webhook retries are safe when using `Idempotency-Key`. |
| Jobs show `failed` after a crash/restart | Expected: jobs left `running` are marked failed with an interruption error and are not re-run automatically to avoid duplicate work; resubmit if needed. |
| Log rotation | Files `store_assistant.log`, `.log.1`, `.log.2`, `.log.3`; old backups deleted by the rotating handler. |

## 9. Reproducible installation, deployment verification and rollback

Windows-native scripts under `scripts/`:

```powershell
# Fresh/reproducible install (pinned requirements.lock.txt, verified baseline weights, DB init)
.\scripts\install.ps1
# Missing weights can be downloaded and hash-checked explicitly:
.\scripts\install.ps1 -DownloadWeights

# Deployment verification (paths, pinned versions, model hash, DB integrity, disk, config, ACL, binding)
.\scripts\verify-deployment.ps1

# Restrict data/evidence/logs/models/.env to current user + SYSTEM + Administrators
.\scripts\harden-permissions.ps1

# Roll back to the known-good production baseline and optionally restore a validated backup
.\scripts\stop.ps1
.\scripts\rollback.ps1 -BackupPath D:\CF\ai-store-assistant\data\backups\pre-upgrade.db -Yes
```

- `install.ps1` refuses paths outside `D:\CF`, requires Python 3.11.x from `D:\CF\tools\python311`, and never overwrites mismatched weights.
- `verify-deployment.ps1` exits non-zero on failed checks; ACL findings flag inherited broad write access (for example `Authenticated Users: Modify`). Run `harden-permissions.ps1` on the pilot host before processing real footage/POS data.
- `start.ps1` binds to `127.0.0.1` by default. Binding to a non-loopback host requires the explicit `-AllowNetworkExposure` switch in addition to production configuration validation (API key required). TLS and Windows firewall rules must be supplied externally.
- Background `server.stdout.log` / `server.stderr.log` are size-rotated by `start.ps1`; `store_assistant.log` and uvicorn logs share the sanitized rotating handler configured by the application.
- New settings: `STORE_ASSISTANT_MODEL_SHA256` (optional production hash enforcement), `STORE_ASSISTANT_DISK_MIN_FREE_MB` / `_PERCENT`, `STORE_ASSISTANT_POS_WEBHOOK_RECEIPT_RETENTION_DAYS`.
- Automatic OS-level restart after a crash is not configured by these scripts; use Windows Task Scheduler or an operator-approved supervisor on the pilot host. Interrupted jobs are not re-run automatically.

## 10. Windows-native end-to-end verification

The automated loopback check uses a temporary database and a fresh port. It starts the server twice, checks the dashboard, readiness, demo and evidence, then confirms that the second process reads the first run. It leaves the operational database alone.

```powershell
. D:\CF\tools\env.ps1
Set-Location -LiteralPath D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m pytest -o addopts= -v tests/test_cp08_windows_e2e.py
```

For a separate operator check on a configured installation, the scripts below use the normal project database and logs.

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant
.\scripts\validate-config.ps1
.\scripts\start.ps1 -Background -Port 8010
.\scripts\healthcheck.ps1 -Port 8010 -RequireReadiness
# Open http://127.0.0.1:8010/ or call the API, then:
.\scripts\stop.ps1
```
