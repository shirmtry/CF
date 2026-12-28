# CP10-A · System Inventory and Gap Analysis

Date: 2026-12-28 (UTC) · Branch: `cp10/real-store-readiness` (created from `main`) · Prepared before any CP10 code change.

## 0. Verified baseline

| Check | Result |
|---|---|
| `git status --porcelain=v1 --untracked-files=all` | Clean working tree before CP10 edits |
| `HEAD`, `origin/main`, `git ls-remote origin refs/heads/main` | All `3a6a3aa3b6dddbac8d963b86ab1557f7a4627f28` |
| Reported CP08 baseline / CP09 head | Matches `d45820498cb7743a846e87d4f372ef71e55aef37` ancestor chain and `3a6a3aa` |
| Full Windows regression (`pytest -o addopts= -q`) | **188 passed, 0 failed, 0 errors, 0 skipped** in 296.07 s (JUnit 295.889 s, 24 test files) |
| Regression artifacts | `.cache/cp10/check-baseline-96da0fe418c5/regression.xml` SHA-256 `9c76a94ce6a7a910586fa976243d6b4e86c54717236106b9da19e13ecf14b59a`; `regression.txt` SHA-256 `24adc4d8d82861fcd8797a0fb31603127a8b2998536e0d8e6fc212e4c179b118` (outside Git) |
| Production weights `models/yolov8n.pt` | 6,549,796 bytes · SHA-256 `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36` (matches report) |
| Candidate `models/cp09/cp09-5e059256317d/best.pt` | 6,478,826 bytes · SHA-256 `e084631d06ee62e85ad9daa481d921342fe68fd8422a07b1afc06a08664b56b6` (matches report) |
| Candidate ONNX square `models/cp09/g1-candidate/best.onnx` | 12,746,248 bytes · SHA-256 `ff09f06576c1213bf2d0f421657907b483b0a8348621bc65ee9c849486f13f29` |
| Candidate ONNX wide `models/cp09/g1-cand-wide/best.onnx` | 12,679,048 bytes · SHA-256 `e8a4455d66ab2e3bfd322514be8e9ad6139a6f05a695b001dbcdbb421b8ff7c9` |
| Environment | Windows 11 (`Windows-10-10.0.26100-SP0`), Python 3.11.9 at `D:\CF\ai-store-assistant\.venv`, torch 2.16.0 CPU-only, ultralytics 8.4.262; D: free 888.25 GiB |
| Constraints honoured | No model replacement, no training, no Kaggle access, no C: access, no Linux/WSL/Docker |

## 1. Existing capabilities

Source map and data flow are documented in `docs/ARCHITECTURE.md`; this section inventories capability state, not a duplicate design document.

| Capability | Modules | Status in repository |
|---|---|---|
| Configuration and readiness | `config.py`, `readiness.py`, `statuses.py`, `cameras.py` | Environment modes `demo/development/production`, workspace-path guard (`D:\CF`), component readiness (storage, DB, API security, YOLO, camera, Telegram, webhooks, POS, jobs, logging), secret-free public settings |
| SQLite storage | `storage/database.py` | WAL, short-lived connections, stores/cameras/zones/runs/tracks/events/evidence/POS/findings/alerts/jobs/POS webhook receipts; `schema_meta` version `3`; integrity check, online backup/restore |
| Camera ingestion | `ingestion/frame_source.py`, `cameras.py` | OpenCV capture for webcam/RTSP/HTTP/RTMP/video/image folder/synthetic; open/read timeout params; reconnect with backoff; bounded `QueuedFrameSource` with drop-oldest and latency stats |
| Detection | `detection/yolo.py` | Ultralytics YOLO person-only adapter (class 0), configurable model path/conf/IoU/device/imgsz |
| Tracking | `tracking/byte_track.py` | ByteTrack-style Kalman + two-stage IoU association, occlusion recovery, deterministic track IDs |
| Customer analytics | `analytics/engine.py`, `analytics/service.py` | Visits, zone enter/exit, dwell, occupancy, conversion, POS/audit summary, session timeout/resume |
| POS import and audit | `pos/parser.py`, `pos/audit.py`, `pos/service.py`, `pos/webhook.py` | CSV flexible parser; transaction rules; video correlation; `VERIFIABLE`/`NOT_VERIFIABLE` assessment; HMAC-signed webhook with idempotency and dedupe |
| Evidence | `evidence/manager.py` | JPEG crop/full snapshots, SHA-256 over stored bytes, traversal-safe paths, retention cleanup |
| Alerts | `alerts/notifier.py` | Telegram + HMAC webhook notifiers; bounded retry with `Retry-After`/backoff; sanitized errors |
| Pipeline and jobs | `pipeline/shared.py`, `pipeline/jobs.py` | Shared frame pipeline, evidence/alerts/POS hooks, failure persistence; SQLite-backed jobs with restart recovery and bounded concurrency/queue |
| API and dashboard | `api/app.py`, `api/schemas.py`, `dashboard/*` | FastAPI endpoints, API key middleware, health/readiness, POS + Telegram webhooks, static dashboard with mode/readiness badges and zone editor |
| CLI | `cli.py`, `demo.py` | `serve`, `validate-config`, `init-db`, `backup`, `restore`, `run-video`, `run-camera`, `camera-check`, `demo`, `import-pos`, `audit-pos`, `cleanup-evidence`, `jobs`, `benchmark` |
| Windows ops scripts | `scripts/*.ps1` | `start`, `stop`, `healthcheck`, `validate-config`, `backup`, `restore`, plus CP09 env/Kaggle helpers |
| Model/training tooling | `training/*`, `configs/cp09*.json` | Reproducible NVIDIA data prep/audit, Windows PT/ONNX CPU/DirectML evaluation, Kaggle job status/collect (no new job in CP10) |

## 2. Verified implementation (exercised by the 188-test regression and recorded runs)

- **Configuration/readiness**: environment-specific validation, production refusal to start on invalid config, non-loopback refusal without API key, workspace escape rejection, secret redaction in public settings and logs, error/health caching headers, request size limits.
- **Storage**: schema creation, CRUD, event/track queries, POS upsert, findings/evidence/alerts, backup/restore roundtrip and rejection of invalid backups, `PRAGMA integrity_check`.
- **Ingestion (local/mock)**: video and image-folder decoding, synthetic source, mocked live open timeout/reconnect/backoff/decode-recovery/lost-source failure, queued drop-oldest and thread cleanup.
- **Detection/tracking**: YOLO adapter parsing, real YOLOv8n inference on sample image and sample video (weights and sample present locally), ByteTrack stability/recovery/low-score stage/filtering/Kalman stability.
- **Analytics/POS**: engine zone/visit/dwell/timeout/resume, summary aggregation, CSV parsing formats, all transaction rules, video correlation, reconciliation, verifiability reasons, webhook signature/replay/conflict/size/validation/503 retry safety.
- **Evidence/alerts**: JPEG encode/decode, SHA-256 metadata matching stored bytes, path traversal rejection, retention cleanup, Telegram/webhook retry with mocked HTTP, token redaction.
- **Pipeline/jobs**: end-to-end shared pipeline, partial-run failure persistence, auto POS audit, jobs across restart, crash/mark-failed/requeue-once recovery, bounded pending/history.
- **API/dashboard/CLI**: all routes, API key protection, Telegram commands/secret/chat gate, production demo block, Windows loopback E2E with real subprocess + restart + persisted data, dashboard assets/mode/readiness labels.
- **Model evidence (reported CP09, artifacts re-hashed locally)**: baseline and candidate metrics on NVIDIA simulated validation/retail splits, PT/ONNX parity, ONNX CPU/DirectML provider traces (12 interleaved runs), candidate `possible_overfit=true`, candidate `NOT_APPROVED`.

## 3. Simulated-only implementation

These paths work in code and pass tests, but no real external device/service has been exercised:

- **Live camera connection**: probes, timeouts, reconnects, frame decoding, queue behaviour and shutdown are verified only with mocked `cv2.VideoCapture`, local video files, or synthetic frames. No real RTSP/NVR camera has been contacted.
- **POS feed**: CSV fixtures and synthetic JSON webhook payloads only. No real POS export or POS vendor webhook.
- **Telegram/outbound webhook**: mocked HTTP transport only. No real bot token/chat or receiver endpoint.
- **Demo/benchmark data**: `demo.py` synthetic frames and scripted detector; `benchmarks/*` synthetic runs. Runs/evidence labelled `simulation:true` / `SIMULATION` where applicable; tests cover labels.
- **Model training/evaluation dataset**: NVIDIA PhysicalAI-SmartSpaces MTMC_Tracking_2024 is synthetic 3D simulation data, single `person` class, no real store scenes. Candidate ONNX/DirectML benchmarks use those simulated frames.
- **Windows E2E**: real subprocess/HTTP/SQLite on loopback, but with demo/synthetic payloads.

## 4. Not implemented

- **Multi-stream orchestrator**: one `SharedPipeline.run_camera()`/process per stream; no single-manager concurrent multi-camera scheduler or cross-camera identity deduplication (documented out of MVP scope).
- **Automated retention scheduling**: evidence cleanup is manual CLI/API; `Database.prune_pos_webhook_receipts()` exists but is never called; log rollover covers only the Python rotating file; backup pruning is manual.
- **Disk capacity monitoring/alerting**: no `/health` or readiness check for free disk space or data directory growth.
- **Fresh-install / reproducible bootstrap script**: installation is manual per `docs/WINDOWS_SETUP.md`; no script that verifies lockfile install, weights hash, and isolated startup end-to-end.
- **Structured DB migration framework**: `init_schema()` runs `CREATE TABLE IF NOT EXISTS` and overwrites `schema_version=3`; no ALTER-based upgrade path for future column additions.
- **Model integrity enforcement at startup**: readiness checks weights existence, not SHA-256; no documented/automated production-hash verification.
- **Deployment hardening scripts**: no Windows service registration, firewall inspection/configuration, scheduled backup/retention task, or one-command rollback workflow.
- **Human review workflow**: alerts have `open`/acknowledged states; findings have no reviewer/status/comment workflow.
- **Camera/POS hardening gaps**: no duplicate-frame detector, no frame timestamp monotonicity guard, no encrypted camera credential storage at rest (URI stored in SQLite), no automatic re-audit when late POS events arrive.
- **Per-user access control/TLS**: single shared API key; TLS termination must be supplied externally.

## 5. Not verifiable from this repository/environment

- Real camera hardware/RTSP stream behaviour, authentication failure against a real camera, sustained FPS/latency on target store hardware, multi-camera load.
- Real POS system integration (export format in production, webhook signing/sender, ordering/late events, currency/timezone behaviour in production).
- Real Telegram delivery and chat authorization.
- Store-level accuracy metrics (IN/OUT precision/recall, double counting, queue/dwell error, occlusion/crowding robustness, POS match precision/recall, false alert rate) — the available dataset has only `person` boxes in simulated scenes.
- Candidate model production readiness and GPU utilization of the Kaggle run (`GPU utilization` was not logged; `possible_overfit=true`).
- Legal/commercial permission: AGPL-3.0 obligations of Ultralytics/YOLOv8 weights and FFmpeg build terms (`LEGAL_REVIEW_REQUIRED`; detailed in CP10-B).
- Deployment-site privacy compliance, Windows ACL/encryption-at-rest state, firewall rules, and real crash/power-loss recovery.
- Production model unchanged claim is locally verifiable by SHA-256 (done above); production inference quality in a real store is not.

## 6. Known bugs and risks

| Risk | Evidence / location | Impact | Planned handling |
|---|---|---|---|
| Uvicorn log sanitization/rotation gap | `cli.cmd_serve` calls `configure_logging()` before `uvicorn.run()`, which installs its own logging config afterward; only `store_assistant.log` is rotated/sanitized. `logs\server.stdout.log` / `server.stderr.log` are unbounded and not sanitizer-formatted. | Potential credential leakage via access URLs and unbounded log growth in background mode | Verify and fix in CP10-C (route/attach sanitizer + rotation to uvicorn logs) |
| POS webhook receipt table unbounded | `prune_pos_webhook_receipts()` defined at `storage/database.py:861`, no caller found | Disk growth under sustained webhook traffic | Add bounded retention in CP10-C/D |
| No disk-space monitoring | `/health` checks DB ping only; readiness checks writability, not capacity | Silent disk exhaustion stops evidence/DB writes | Add disk check/reporting in CP10-C |
| Env numeric validation weak | `_env_float`/`_env_int` accept `nan`, `inf`, negative values for timeouts/sizes/limits | Misconfiguration may cause runtime errors or disable protections | Add bounds validation in CP10-C |
| PID reuse / supervision | `_running_pid` uses `psutil.pid_exists`; start/stop scripts have no supervisor/restart policy | False "already running" or no auto-recovery after crash | Document; evaluate hardening in CP10-C |
| Hard stop semantics | `stop.ps1` falls back to `taskkill /F`; in-flight jobs are marked failed on next start | Expected interruption handling, but no graceful drain | Document in CP10-C |
| Schema migration gap | `init_schema()` has no column migrations | Future schema change could break existing DB | Add safe migration/verification in CP10-C |
| Model hash not enforced at runtime | Readiness checks only file presence | Wrong/overwritten weights could run unnoticed | Add SHA-256 verification helper/readiness data in CP10-C (without replacing production model) |
| Camera credentials plaintext at rest | SQLite stores full `source_uri`; docs warn to restrict ACL/encrypt | Credential exposure if DB/backups leak | Deployment control in CP10-C/E |
| Live frame timestamp/duplicate gaps | Live `timestamp=utcnow()` per read; no duplicate-frame/timestamp monotonic check; queue drops under load by design | Dwell/queue timing may drift; near-duplicate frames may be processed | Evaluate/test in CP10-D, document limitations |
| Late POS arrival | Webhook stores transaction findings on receipt; correlation re-run is manual | Missed/late findings until re-audit | Verify/document in CP10-D |
| Candidate model evidence | Simulated single-class dataset, validation→retail mAP50-95 −0.0304, `possible_overfit=true` | Cannot justify production replacement | Keep `NOT_APPROVED`; CP10-B matrix |
| License uncertainty | Ultralytics/YOLOv8 AGPL-3.0; NVIDIA data CC BY 4.0 attribution; FFmpeg build terms | Blocks commercial deployment pending review | CP10-B audit, `LEGAL_REVIEW_REQUIRED` |

## 7. Existing test coverage

Full suite: **188 collected/passed** (0 fail/error/skip), 24 files, 296.07 s. Counts below are from the baseline JUnit XML (some files are parametrized, so counts exceed `def test_` source count).

| Test file | Tests | Focus |
|---|---:|---|
| `test_domain_config_zones.py` | 8 | Domain, config secrets, zone geometry |
| `test_resilience.py` | 8 | Retry/backoff/`Retry-After` policy |
| `test_database.py` | 5 | Schema, CRUD, POS/evidence/findings/alerts |
| `test_ingestion_detection_tracking.py` | 16 | Sources, real YOLO, ByteTrack |
| `test_analytics.py` | 4 | Visits/zones/summary |
| `test_pos.py` | 10 | CSV parsing, audit rules, correlation |
| `test_evidence.py` | 3 | Snapshots, SHA-256, traversal, cleanup |
| `test_alerts.py` | 8 | Telegram/webhook retry, redaction |
| `test_pipeline.py` | 6 | Shared pipeline, alerts, audit, failure persistence |
| `test_api.py` | 9 | API/dashboard/webhooks/API key/demo |
| `test_cli.py` | 2 | CLI flows |
| `test_integration.py` | 3 | API flow, real YOLO sample video, benchmark |
| `test_cp08_camera.py` | 11 | Live lifecycle mocked, queue, CLI permission |
| `test_cp08_jobs.py` | 7 | Persistence/recovery/bounds/API jobs |
| `test_cp08_ops.py` | 5 | Backup/restore, CLI validation, scripts, dashboard |
| `test_cp08_perf.py` | 7 | Benchmarks, queue, evidence, stability, long-run memory |
| `test_cp08_pos_webhook.py` | 8 | Signature, idempotency, validation, verifiability |
| `test_cp08_privacy.py` | 5 | Health gating, Telegram chat, redaction, logs |
| `test_cp08_readiness.py` | 10 | Env validation, workspace guard, readiness, camera probe, headers/limits, log rotation |
| `test_cp08_windows_e2e.py` | 1 | Real subprocess loopback server restart |
| `test_cp09_data.py` | 13 | Dataset sampling/labels/review/ONNX export logic |
| `test_cp09_gpu.py` | 12 | GPU guards/smoke/submission/overfit/collect |
| `test_cp09_providers.py` | 6 | Metrics/provider/DirectML trace logic |
| `test_cp09_sources.py` | 21 | Source lock, Kaggle safety/redaction |
| **Total** | **188** | |

Test commands: `. .\scripts\cp09-env.ps1` (or `D:\CF\tools\env.ps1`), then `.\.venv\Scripts\python.exe -m pytest -q`. Real YOLO tests depend on ignored `models/yolov8n.pt` and `.cache/samples/bus.jpg` (both present locally).

## 8. Dependencies and license inventory

Runtime environment verified from installed metadata (full versions in `requirements.lock.txt`):

| Component | Version | Declared license |
|---|---|---|
| numpy | 2.4.6 | BSD-3-Clause (bundled licenses: 0BSD/MIT/Zlib/CC0) |
| opencv-python | 5.1.0.95 | Apache-2.0 |
| scipy | 1.17.1 | BSD-3-Clause (SciPy Developers) |
| fastapi | 0.168.5 | MIT |
| uvicorn | 0.58.0 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| python-multipart | 0.0.37 | Apache-2.0 |
| httpx | 0.29.0 | BSD-3-Clause |
| psutil | 7.2.2 | BSD-3-Clause |
| **ultralytics** | **8.4.262** | **AGPL-3.0 (GNU AGPLv3+)** |
| torch | 2.16.0 (from `2.16.0+cpu` env) | Apache-2.0 / BSD-style components |
| torchvision | 0.29.2 | BSD |
| pytest (dev) | 9.2.0 | MIT |
| ONNX Runtime CPU (outside venv, `D:\CF\cache\cp09\onnx`) | 1.32.0 | MIT (verify in CP10-B) |
| ONNX Runtime DirectML (outside venv, `D:\CF\cache\cp09\directml-1.24.4`) | 1.24.4 | MIT (verify in CP10-B) |
| FFmpeg (external tool) | 9.1 essentials build | Build-specific terms — CP10-B review |
| NVIDIA PhysicalAI-SmartSpaces data | revision `d38193be…` | CC BY 4.0 (attribution required) |
| Pretrained/candidate YOLO weights | v8.3.0 / CP09 best.pt | AGPL-3.0 per Ultralytics project; legal review required |

Transitive dependencies are pinned in `requirements.lock.txt` (48 lines). Note `requirements.txt` uses ranges while `requirements.lock.txt` pins verified versions. `ultralytics` is imported at runtime for YOLO detection; AGPL-3.0 implications are a pilot/commercial blocker until reviewed (CP10-B).

## 9. Production model provenance

- **Production baseline**: `models/yolov8n.pt`, 6,549,796 bytes, SHA-256 `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36`, downloaded from `https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt` (COCO-pretrained, 80 classes, class 0 `person` used). Stored outside Git (`.gitignore` ignores `/models/*` and `*.pt`). Unchanged through CP08/CP09; configured as default `Settings.yolo_model_path` via `models_dir / "yolov8n.pt"`.
- **Candidate**: run `cp09-5e059256317d` v1, `best.pt` 6,478,826 bytes SHA-256 `e084631d…b56b6`, parent = same `yolov8n.pt`, fine-tuned on NVIDIA PhysicalAI-SmartSpaces (train 384 / val 144 images, 1 class `person`), seed 9027, 19/20 epochs, best epoch 14, `possible_overfit=true`. `production_approved=false`, status `NOT_APPROVED`. Stored at `models/cp09/cp09-5e059256317d/` and evaluation copies under `models/cp09/g1-*`, all ignored by Git.
- **Exports**: square ONNX `ff09f065…` and wide 384×640 ONNX `e8a4455d…` (hashes verified above). No production config points to candidate; explicit `--model`/`model_path` required for experiments; rollback = omit override.
- **Provenance records**: `reports/cp09/cp09-5e059256317d.json`, `models/cp09/cp09-5e059256317d/manifest.json` / `audit.json` / `metrics.json` (artifacts outside Git, hashes recorded in reports).

## 10. Exact remaining pilot blockers

1. **License/legal review**: Ultralytics/YOLOv8 AGPL-3.0 obligations (distribution/network use) and FFmpeg build terms; dataset CC BY 4.0 attribution/redistribution conditions. Status: `LEGAL_REVIEW_REQUIRED` (CP10-B).
2. **Real camera validation**: authorized store RTSP/HTTP endpoints, explicit probe, credential handling on target host, sustained FPS/latency on target hardware, network/firewall access. Current status: `NOT_VERIFIABLE`.
3. **Real POS validation**: actual POS export or signed webhook source, currency/timezone/ordering/late-event behaviour, reconciliation accuracy. Current status: `NOT_VERIFIABLE`.
4. **Store accuracy evidence**: labeled authorized footage required to measure IN/OUT precision/recall, double-count rate, queue/dwell error, tracking continuity, occlusion/crowding, POS matching/false-alert rates. Only synthetic single-class data exists today.
5. **Privacy/legal operational readiness**: consent/notice requirements, retention period approval, deletion procedure, access controls, encryption/ACL verification, human-review procedure. Partially documented in `reports/security-privacy-review.md`; site-specific review pending.
6. **Deployment hardening controls** (planned CP10-C): fresh-install script + isolated validation, dependency pinning enforcement, config bounds validation, uvicorn log redaction/rotation, disk monitoring, POS receipt retention, DB migration guard, model hash verification, rollback procedure, network exposure guard. Current state: partial (see §6).
7. **Camera/POS integration readiness controls** (planned CP10-D): explicit mock-vs-real separation, frame/timestamp/duplicate safeguards, POS ordering/retry/audit-trail/human-review checks, reusable adapters/contracts where missing.
8. **Pilot plan and owner-approved thresholds** (planned CP10-E): scope/duration, camera placement/zones/line config, hardware/network/disk sizing, acceptance thresholds, annotation/collection protocol, incident response.
9. **Candidate model remains `NOT_APPROVED`**: even if pilot GO is later granted, production replacement is not authorized; pilot use of candidate requires separate explicit decision and real-store evidence.

## 11. Checkpoint A result

- Inventory complete; baseline regression verified 188/188 PASS; no existing production behavior changed.
- Added `.gitignore` exception so `reports/cp10/*.md` can be committed.
- Next checkpoints: CP10-B model/data/license audit, CP10-C Windows hardening, CP10-D integration readiness, CP10-E pilot plan, CP10-F final GO/NO-GO.
