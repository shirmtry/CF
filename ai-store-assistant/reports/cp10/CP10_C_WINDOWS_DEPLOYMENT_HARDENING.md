# CP10-C · Windows Deployment Hardening

Date: 2026-12-28 (UTC) · Branch `cp10/real-store-readiness` · Windows-native only, all paths under `D:\CF`.

## 1. Scope and changes

Implemented hardening in existing project without changing production model/weights, detector defaults, business rules, or existing API contracts:

- `store_assistant/config.py`: finite-float env validation; new settings `expected_model_sha256` (optional hash enforcement), `disk_min_free_mb` / `disk_min_free_percent`, `pos_webhook_receipt_retention_days`; public settings expose only configuration booleans/limits (no secrets).
- `store_assistant/readiness.py`: new `settings` component (numeric bounds/enums), new `disk` component (free-space guard), YOLO weights SHA-256 reporting and optional mismatch failure.
- `store_assistant/logging_setup.py`: the sanitized rotating handler is now shared by `store_assistant` and `uvicorn` / `uvicorn.error` / `uvicorn.access` (reconfigured cleanly, no duplicate handlers); uvicorn logs rotate and redact credentials.
- `store_assistant/cli.py`: `serve` passes `log_config=None` so uvicorn cannot bypass sanitizing handlers; `validate-config` reports malformed env as structured JSON (`settings_load_failed`); new `verify-deployment` command.
- `store_assistant/hardening.py`: deployment verifier for workspace paths, venv location, 47 pinned dependency versions, production model SHA-256, SQLite integrity/tables, disk space, log redaction, configuration validity.
- `store_assistant/storage/database.py`: additive column migrations (idempotent `ALTER TABLE ADD COLUMN` for legacy DBs), schema-version guard rejecting newer DB versions, version check before update.
- `store_assistant/pos/webhook.py`: prunes idempotency receipts older than `STORE_ASSISTANT_POS_WEBHOOK_RECEIPT_RETENTION_DAYS` during processing; pruning failure logged sanitized and never fails a valid delivery.
- Scripts: new `scripts/install.ps1`, `scripts/verify-deployment.ps1`, `scripts/harden-permissions.ps1`, `scripts/rollback.ps1`; `scripts/start.ps1` adds non-loopback exposure guard (`-AllowNetworkExposure`) and rotation of `server.stdout.log`/`server.stderr.log`.
- `.env.example`, `docs/OPERATIONS.md`, `docs/WINDOWS_SETUP.md` updated; new tests `tests/test_cp10_hardening.py` (8 tests).
- No secrets, credentials, raw customer data or weights committed. All new scripts are Windows-native PowerShell with no `C:\` literal references.

## 2. Control results

Status values: PASS / FAIL / BLOCKED / NOT_VERIFIABLE. "Current workspace" = shared development checkout `D:\CF\ai-store-assistant`; "isolated clean env" = `.cache\cp10\fresh-72c9a4ac81` created for this CP10-C test (outside Git).

| # | Control | Status | Evidence / notes |
|---|---|---|---|
| 1 | Fresh installation | **PASS** | `scripts\install.ps1` created a new venv from `D:\CF\tools\python311`, installed 47 pinned packages from `requirements.lock.txt` (cache `D:\CF\cache\pip`), verified copied `yolov8n.pt` SHA-256 `f59b3d83…`, initialized isolated SQLite, ran verification; idempotent re-run PASS; demo smoke in isolated env: `simulation=True`, `status=completed`, 20 frames. |
| 2 | Dependency installation & version pinning | **PASS** | Isolated env: 47/47 lock pins match installed metadata; main env: same PASS via `verify-deployment`; `install.ps1` uses lock file only, records lock SHA-256 marker. `requirements.txt` ranges remain for reference; scripts/docs direct users to lock file. |
| 3 | Configuration validation | **PASS** | `settings` component validates finite floats, ranges/enums (detector thresholds, timeouts, queue/job/log/disk/POS limits, model hash format); `disk` component enforces free-space thresholds; optional `STORE_ASSISTANT_MODEL_SHA256` mismatch produces `weights_hash_mismatch` ERROR. Invalid env (`DET_CONF=nan`) returns JSON `valid=false`, code 1. Existing production refusal and non-loopback API-key tests still PASS. |
| 4 | Environment variable handling | **PASS** | `_env_float` rejects `nan`/`inf`/non-numeric; bounds checked in readiness; `validate-config` catches `Settings.from_env()` failures; `.env` loader unchanged (does not override real env); new settings documented in `.env.example`. |
| 5 | Secret redaction in logs/responses | **PASS** | Sanitizing rotating handler attached to uvicorn loggers; test logs `token=supersecret…` through `uvicorn.access` and `password=TopSecretValue123` through app logger → neither appears in any rotated file; responses/public settings continue to omit credentials; `serve` starts with `log_config=None`. |
| 6 | Secret/evidence storage ACL (current shared workspace) | **FAIL** | Inherited DACL from `D:\CF` grants `NT AUTHORITY\Authenticated Users: Modify` on `data`, `evidence`, `data\store_assistant.db`, `logs`. Remediation supplied (`scripts\harden-permissions.ps1`); must be run on pilot host before real data. |
| 7 | Secret/evidence storage ACL (hardened isolated deploy) | **PASS** | After `install.ps1 -HardenPermissions`, `verify-deployment.ps1` reports PASS for `data`, `evidence`, `database`, `logs` (only current user SID, SYSTEM, Administrators have access); `.env` absent → NOT_VERIFIABLE. |
| 8 | Secret encryption at rest | **NOT_VERIFIABLE** | Application does not encrypt `.env`, SQLite, backups or evidence; relies on Windows ACL + host disk encryption (BitLocker/EFS) decision. Must be verified at pilot site. |
| 9 | Service startup and shutdown | **PASS** | `serve` validates config before bind, writes PID, graceful shutdown timeout 10 s; E2E real subprocess start/health/demo/terminate/restart PASS (40-test affected run); `start.ps1` default loopback; `stop.ps1` terminates recorded PID (force fallback documented). |
| 10 | Process recovery after crash (data/jobs) | **PASS** | Interrupted `running` jobs/runs marked failed on next start, `queued` jobs resumed once; stale PID accepted; verified by existing `test_cp08_jobs.py` + `test_cp08_windows_e2e.py` (in affected run). |
| 11 | Automatic OS-level process restart | **BLOCKED** | Not implemented by project scripts; requires operator decision/task scheduler or service manager privileges. Documented in `docs/OPERATIONS.md`; data-level recovery above is intact. |
| 12 | Database initialization & migration | **PASS** | `init_schema` creates schema/WAL, runs idempotent additive column migrations; legacy schema v2 test adds missing `pipeline_jobs` columns without losing row, updates version to 3; schema version > 3 raises RuntimeError instead of downgrading. |
| 13 | Disk usage monitoring | **PASS** | `disk` readiness component reports free bytes/percent vs configurable `STORE_ASSISTANT_DISK_MIN_FREE_MB` (512) and `_PERCENT` (5.0); simulated low threshold triggers `disk_space_low` ERROR and invalid readiness; `/health` components include `disk`; `verify-deployment` reports disk check. |
| 14 | Log rotation and retention | **PASS** | Shared rotating handler (`STORE_ASSISTANT_LOG_MAX_BYTES`/`BACKUP_COUNT`) covers app + uvicorn; test with 512-byte limit creates rotated backups and no secret leakage; `start.ps1` rotates `server.stdout.log`/`server.stderr.log` (>5 MiB, keep 2). No age-based deletion (size-based only). |
| 15 | Health and readiness endpoints | **PASS** | `/health` returns redacted public summary with new component statuses; `/api/readiness` returns full report including `settings`, `disk`, YOLO `weights_sha256`, `weights_sha256_matches`; existing API key/cache-header tests PASS. |
| 16 | Backup and recovery procedure | **PASS** | Existing online SQLite backup/restore with integrity check and required-table validation, tests PASS; `verify-deployment` checks live DB integrity/tables; restore requires server stop and `-Yes` in `rollback.ps1`. |
| 17 | Scheduled/automatic backups | **FAIL** | No scheduler/task created by project; operator must schedule `scripts\backup.ps1` (and copy off-host if required) on pilot host. Documented as prerequisite. |
| 18 | Rollback to known-good production baseline | **PASS** | `scripts\rollback.ps1` stops server, verifies `models\yolov8n.pt` SHA-256 equals `f59b3d83…` (refuses mismatch), optionally restores validated backup with `-Yes`, re-verifies deployment, optional `-Start`; safe no-restore run PASS (`exit 0`). Candidate overrides are never implicit. |
| 19 | Windows firewall and network exposure | **PASS (guard) / NOT_VERIFIABLE (site rules)** | `start.ps1` refuses non-loopback bind without `-AllowNetworkExposure`; `validate-config`/startup refuse non-loopback without API key; `verify-deployment` checks listener addresses (loopback PASS, public+no key FAIL). Dev host firewall profiles all enabled (PASS); no inbound rules added by project — site firewall/TLS must be configured externally (`NOT_VERIFIABLE` until pilot host check). |
| 20 | Local-only vs externally accessible modes | **PASS** | Default `127.0.0.1` everywhere; non-loopback requires explicit script switch + API key + valid production-style config; `docs/OPERATIONS.md` documents TLS/firewall requirements; isolated install verified on loopback-only default. |

## 3. Tests run for CP10-C

| Run | Result |
|---|---|
| `tests\test_cp10_hardening.py` | **8 passed** (bounds/disk/model-hash, finite env, uvicorn sanitize+rotate+no duplicate handlers, legacy DB migration/newer-version guard, POS receipt retention pruning, deployment verifier, CLI verify/invalid env, script safeguards) |
| Affected existing suite (`test_cp08_windows_e2e`, `test_cp08_privacy`, `test_cp08_readiness`, `test_cp08_ops`, `test_api`, `test_cli`, `test_cp10_hardening`) | **40 passed in 114.58 s** (0 failed/error/skipped) |
| PowerShell parse check all `scripts\*.ps1` | `ALL_SCRIPTS_PARSE_OK` |
| Clean isolated install (`scripts\install.ps1 … -HardenPermissions`) | **PASS** (`exit 0`); log `.cache\cp10\fresh-72c9a4ac81\install.log`; verify-deployment all checks PASS (network NOT_VERIFIABLE; `.env` NOT_VERIFIABLE), ACL checks PASS; idempotent re-run PASS |
| Isolated smoke | Fresh venv Python 3.11.9, torch 2.16.0+cpu, ultralytics 8.4.262, FastAPI 0.168.5, OpenCV 5.1.0; demo 20 frames `completed`, `simulation=True`, 2 evidence, 1 finding |
| `scripts\rollback.ps1` (no backup/start, safe) | **PASS** (`exit 0`): baseline hash verified, verification run (current workspace ACL advisory reported), no destructive action |
| `scripts\start.ps1 -BindHost 0.0.0.0` without switch | Refused non-loopback bind as designed |

Full 188-test regression is re-run in CP10-F after all code changes; CP10-C affected suite above is green.

## 4. Remaining deployment gaps (must close before real-store pilot)

1. Run `scripts\harden-permissions.ps1` on the pilot host (or equivalent site ACL policy) and verify with `verify-deployment.ps1`; current shared workspace ACL is FAIL.
2. Decide/verify host disk encryption (BitLocker/EFS) for `.env`, SQLite, backups, evidence — currently `NOT_VERIFIABLE`.
3. Schedule backups (`scripts\backup.ps1`) and retention/deletion on the pilot host; no scheduler is created by the project.
4. Decide on automatic process supervision/restart (Windows Task Scheduler/service) — currently BLOCKED/not configured.
5. Configure site firewall rules and TLS termination if dashboard/API must be exposed beyond loopback; verify with `verify-deployment.ps1`.
6. Configure real `.env` secrets with restricted ACL outside Git; verify production `validate-config` before starting.

## 5. Checkpoint C result

Deployment hardening implemented and tested on Windows with a clean isolated environment under `D:\CF`; the shared development workspace still has inherited broad ACLs (documented FAIL with remediation script), and site-specific controls (firewall/TLS/encryption/supervision/scheduling) remain pilot prerequisites. Production model unchanged.
