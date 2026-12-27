# AI Store Assistant

Windows-native store analytics MVP: camera/video ingestion → YOLO person detection → ByteTrack tracking → shared event pipeline → customer analytics, POS audit, SQLite evidence, FastAPI + dashboard, Telegram/webhook alerts and a zone editor.

> **Runtime scope:** everything runs natively on Windows with all project data, Python, caches and FFmpeg on `D:` (`D:\CF`). No Linux, WSL, Docker or C:-drive project files are used.
> **Current status (CP08, 2026-12-27):** 136 automated tests passed in 249.42 seconds on Windows (unit, integration, regression, security, persistence/restart, performance and Windows-native subprocess E2E; includes a real YOLOv8n CPU pipeline run on a sample video). Real camera streams, real POS exports and Telegram credentials were not provided; the demo endpoint and tests use simulated inputs explicitly labelled `SIMULATION`/`DEMO`. Live integrations remain `NOT_VERIFIABLE`.

## Project reports

- [Progress and checkpoint history](reports/progress.md)
- [Resume state for interrupted sessions](reports/RESUME_STATE.md)
- [Test results](reports/test-results.md)
- [Benchmark results](reports/benchmark-results.md)
- [Security and privacy review](reports/security-privacy-review.md)
- [CP08 Windows benchmark data](reports/cp08-benchmark-20261227.json)
- [Blockers](reports/blockers.md)
- [Environment report](reports/environment-report.md)
- [Resume recovery report](reports/resume-recovery-report.md)

## Features

| Area | Implementation |
|---|---|
| Camera / video ingestion | OpenCV source for webcam indexes, RTSP/HTTP/RTMP streams and video files with open/read timeouts, bounded reconnect/backoff and decode-failure stats; image-folder source; deterministic synthetic source; `QueuedFrameSource` bounded drop-oldest queue with latency percentiles and clean shutdown |
| YOLO detector | Ultralytics `YOLOv8n` person detector (class 0 filter), CPU/CUDA selectable (CUDA only when actually available), lazy model loading, clear error when weights are missing |
| ByteTrack | Self-contained Kalman filter + two-stage IoU association (high-score first, low-score second), occlusion recovery and bounded lost-track buffer |
| Shared pipeline | One pipeline for detection, tracking, analytics, evidence, alerts, SQLite run tracking, partial-run persistence on failure, frame timing metrics, ingestion stats, explicit live-camera permission (`allow_live`) |
| Customer analytics | Visits, unique visitors, visit duration, peak/average occupancy, zone entries/exits/dwell, visits per hour, peak hour, checkout conversion |
| POS audit | Flexible CSV import + HMAC-authenticated POS webhook (idempotency key, content-hash upsert, timestamp normalization/warnings), line-item grouping, duplicate detection, arithmetic/discount/void/line-item checks, checkout-video correlation (`checkout_without_transaction`, `transaction_without_customer`), `VERIFIABLE`/`NOT_VERIFIABLE` reporting and reconciliation on re-audit |
| Production config | `STORE_ASSISTANT_ENV=demo|development|production`; startup config validation (`validate-config`), readiness per component with `DEMO/SIMULATION/LIVE/NOT_CONFIGURED/NOT_VERIFIABLE/ERROR`, production blocks demo data and weak/missing security config |
| Persistent jobs | SQLite `pipeline_jobs` table with queued/running/completed/failed, timestamps, error, result, bounded concurrency/pending queue, crash/restart recovery (interrupted running jobs marked failed, never re-run; queued jobs resumed once) |
| SQLite | WAL mode, foreign keys, schema v3 for stores/cameras/zones/runs/tracks/events/evidence/POS/findings/alerts/jobs/webhook receipts, indexes, online backup/restore with integrity checks |
| Evidence Manager | JPEG snapshots (track crop or full frame), SHA-256, metadata incl. `data_mode` (`SIMULATION`/`LIVE`/`RECORDED`), safe path resolution, max snapshots per track, retention cleanup |
| FastAPI | `/health`, `/api/readiness`, zones CRUD, summary, runs, events, tracks, POS import/audit/reconciliation, POS webhook, findings, evidence + image bytes, alerts + ack, persistent pipeline jobs, demo (blocked in production), Telegram webhook, API-key protection, security headers, request size limits |
| Dashboard | Single-page vanilla JS dashboard with mode/readiness panel + status legend, KPI cards, zone editor canvas, analytics tables, POS import/audit, findings, alerts, events, tracks, runs with provenance badges and evidence gallery with `SIMULATION`/`LIVE`/`RECORDED` badges |
| Telegram / webhook | Telegram Bot API messages + outgoing generic webhook with HMAC-SHA256 signature; bounded retries with `Retry-After`, exponential backoff + jitter for 429/503 |
| Zone editor | Normalized polygon validation (range, area, self-intersection, zone type), create/update/delete through API and dashboard canvas |
| Operations | Windows-native `scripts/start.ps1`, `stop.ps1`, `healthcheck.ps1`, `validate-config.ps1`, `backup.ps1`, `restore.ps1`; rotating sanitized logs; error reporting; backup/restore; troubleshooting docs |
| CLI | `init-db`, `serve`, `run-video`, `run-camera` (requires `--allow-live`), `camera-check`, `demo`, `import-pos`, `audit-pos`, `cleanup-evidence`, `jobs`, `validate-config`, `backup`, `restore`, `benchmark` (`pipeline|full|queue|evidence|stability`) |
| Tests | 136 unit/integration/regression/security/restart/performance tests including Windows-native subprocess E2E; real YOLO integration test runs when weights/sample are present |

## Architecture

```text
FrameSource (camera / RTSP / video / images / synthetic)
      │  FramePacket(frame, timestamp, fps)
      ▼
BaseDetector ──► UltralyticsYoloDetector (YOLOv8n, class 0 person)
      │  list[Detection]
      ▼
ByteTrack (Kalman + two-stage IoU association)
      │  list[TrackedObject]
      ▼
AnalyticsEngine (visit_start/end, zone_enter/exit, dwell)
      │  list[Event]
      ├──► EvidenceManager (JPEG crop/full frame + SHA-256 + SQLite)
      ├──► Alert handling (restricted zone, crowd threshold) ──► SQLite + Telegram/webhook
      └──► SQLite Database (events, runs, tracks, zones, POS, findings, alerts)
                              │
                              ▼
                AnalyticsService / PosService / API / Dashboard
```

Detailed design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Repository layout

```text
D:\CF\
├─ tools\                     # Python 3.11 + FFmpeg + env.ps1 + pip.ini (binaries ignored)
├─ cache\                     # pip/HF/torch/ultralytics caches (ignored)
└─ ai-store-assistant\
   ├─ store_assistant\        # Python package
   │  ├─ ingestion\           # FrameSource, OpenCV / synthetic / image folder / bounded queue
   │  ├─ detection\           # detector interface + Ultralytics YOLO adapter
   │  ├─ tracking\            # ByteTrack + Kalman filter
   │  ├─ analytics\           # AnalyticsEngine + AnalyticsService
   │  ├─ pos\                 # CSV parser, audit rules, service, authenticated webhook
   │  ├─ evidence\            # EvidenceManager
   │  ├─ alerts\              # Telegram/webhook notifiers + dispatcher
   │  ├─ pipeline\            # SharedPipeline + persistent SQLite job manager
   │  ├─ storage\             # SQLite schema + repository + backup/restore
   │  ├─ zones\               # polygon geometry/validation
   │  ├─ api\                 # FastAPI app + schemas
   │  ├─ dashboard\           # index.html, app.js, styles.css
   │  ├─ benchmarks\          # pipeline/YOLO/queue/evidence/stability benchmarks
   │  ├─ demo.py              # explicitly synthetic demo
   │  ├─ readiness.py         # environment config validation + component readiness
   │  ├─ cameras.py           # camera URI validation/redaction/explicit probe
   │  ├─ statuses.py          # DEMO/SIMULATION/LIVE/NOT_CONFIGURED/NOT_VERIFIABLE/ERROR
   │  ├─ logging_setup.py     # rotating sanitized logs
   │  ├─ resilience.py        # bounded 429/503 retry policy
   │  └─ cli.py
   ├─ scripts\                # Windows-native start/stop/health/backup/restore PowerShell scripts
   ├─ tests\                  # 136 tests (CP00–CP08)
   ├─ config\                 # zones.example.json, pos_sample.csv
   ├─ models\                 # yolov8n.pt (ignored)
   ├─ data\                   # SQLite, evidence, videos, backups (ignored)
   ├─ logs\                   # rotating logs, PID file (ignored)
   ├─ reports\                # Markdown reports and the CP08 benchmark JSON
   ├─ docs\                   # architecture, API, operations, integration, Windows setup, POS format
   ├─ requirements.txt / requirements-dev.txt / requirements.lock.txt
   └─ pyproject.toml
```

## Environment on D:

Verified environment (details in [docs/WINDOWS_SETUP.md](docs/WINDOWS_SETUP.md) and `reports/environment-report.md`):

- Python **3.11.9** at `D:\CF\tools\python311\tools\python.exe` (official Python NuGet package)
- Virtualenv `D:\CF\ai-store-assistant\.venv`
- pip config `D:\CF\tools\pip.ini` (`PIP_CONFIG_FILE`), cache `D:\CF\cache\pip`
- FFmpeg **9.1 essentials** at `D:\CF\tools\ffmpeg\bin\ffmpeg.exe` (SHA-256 verified)
- Shell setup: `D:\CF\tools\env.ps1` (sets `TEMP/TMP`, pip/HF/torch/ultralytics/Matplotlib caches on D:)
- YOLO weights: `D:\CF\ai-store-assistant\models\yolov8n.pt`
- Installed stack: `ultralytics 8.4.262`, `torch 2.16.0+cpu`, `opencv-python 5.1.0.95`, `numpy 2.4.6`, `scipy 1.17.1`, `fastapi 0.168.5`, `uvicorn 0.58.0`, `psutil 7.2.2`, `pytest 9.2.0`

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt   # only if rebuilding
```

## Quick start

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant

# 1. Validate configuration/readiness for the current environment (development/demo/production)
.\scripts\validate-config.ps1
# or: .\.venv\Scripts\python.exe -m store_assistant validate-config

# 2. Inspect / initialize SQLite
.\.venv\Scripts\python.exe -m store_assistant init-db

# 3. Run the synthetic demo (creates 2 zones, a tracked visitor, evidence,
#    matching POS + a mismatched receipt finding and an alert) — labelled SIMULATION
.\.venv\Scripts\python.exe -m store_assistant demo

# 4. Serve the API + dashboard (Windows-native foreground or background)
.\scripts\start.ps1 -BindHost 127.0.0.1 -Port 8000
# background: .\scripts\start.ps1 -Background ; health: .\scripts\healthcheck.ps1 -RequireReadiness ; stop: .\scripts\stop.ps1
# Open http://127.0.0.1:8000/  (Swagger: http://127.0.0.1:8000/docs)
```

The demo is explicitly simulated (`simulation: true`): it uses scripted synthetic frames and a deterministic detector, while exercising the production tracking, analytics, SQLite, evidence, alerting and POS audit code paths. In `STORE_ASSISTANT_ENV=production` the demo endpoint/CLI are disabled (`403`/exit 2). Operations guide: [docs/OPERATIONS.md](docs/OPERATIONS.md). Integration guide (camera/POS/Telegram): [docs/INTEGRATION.md](docs/INTEGRATION.md).

## Real video with YOLO + ByteTrack

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant

# Download the default weights once (ignored by Git)
curl.exe -L --fail -o models\yolov8n.pt `
  https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt

# Process a local video (paths on D:; use the dashboard/API to add zones first for analytics/audit)
.\.venv\Scripts\python.exe -m store_assistant run-video `
  --video D:\CF\ai-store-assistant\data\videos\store.mp4 `
  --store-id store-1 --camera-id cam-1 --auto-pos-audit
```

### Live camera / RTSP (explicit permission required)

Register the camera with `POST /api/cameras` to use the status and probe API. The CLI accepts a source directly. The following URIs are placeholders. Use an authorized source only and keep credentials out of command history.

```powershell
# Format-only check: never connects (status NOT_VERIFIABLE)
.\.venv\Scripts\python.exe -m store_assistant camera-check --source "rtsp://user:pass@192.168.1.50:554/stream"

# Explicit probe: opens once and decodes one frame, credentials redacted from output
.\.venv\Scripts\python.exe -m store_assistant camera-check --source "rtsp://user:pass@192.168.1.50:554/stream" --probe --allow-live

# Live pipeline (requires --allow-live; uses bounded drop-oldest frame queue + reconnect/backoff)
.\.venv\Scripts\python.exe -m store_assistant run-camera `
  --source "rtsp://user:pass@192.168.1.50:554/stream" --store-id store-1 --camera-id cam-1 --allow-live --max-frames 300
```

No real RTSP endpoint was available in this environment; live RTSP ingestion remains **NOT_VERIFIABLE** until an authorised endpoint is probed. Cameras report `NOT_VERIFIABLE` without a probe. See [docs/INTEGRATION.md](docs/INTEGRATION.md).

## Zones & dashboard

1. Start the server and open `http://127.0.0.1:8000/`.
2. Select the store/camera (defaults `store-1` / `cam-1`).
3. In **Zone editor**, click the canvas to add polygon points (right-click removes the last point).
4. Choose name, type (`entrance`, `checkout`, `shelf`, `aisle`, `restricted`, `storage`, `other`) and color, then **Save zone**.
5. Click existing zone chips to edit/delete them; **Run synthetic demo** populates analytics, evidence, findings and alerts.

Coordinates are normalized `0..1`; the API rejects polygons with fewer than 3 points, out-of-range coordinates, zero area, self-intersections or invalid zone types.

## POS CSV & audit

See [docs/POS_FORMAT.md](docs/POS_FORMAT.md) and [`config/pos_sample.csv`](config/pos_sample.csv). Example:

```powershell
.\.venv\Scripts\python.exe -m store_assistant import-pos --file config\pos_sample.csv --store-id store-1
.\.venv\Scripts\python.exe -m store_assistant audit-pos --store-id store-1
```

Supported layouts: one row per line item (transaction fields repeated) or one row per transaction. Column aliases cover English and common Vietnamese headers; timestamps accept ISO and `DD/MM/YYYY HH:MM:SS`; numbers accept `25,000`, `1,234.56`, `1.234,56` and parentheses for negatives.

Audit rules: `receipt_total_mismatch`, `duplicate_transaction`, `void_or_refund`, `zero_or_negative_total`, `excessive_discount`, `invalid_line_item`, `missing_payment_method`, `unknown_transaction_status`, plus video correlation `checkout_without_transaction` (high) and `transaction_without_customer` (low). Re-auditing a run reconciles stale findings/alerts without re-sending notifications for unchanged alerts. Audit responses include a `verifiability` block (`VERIFIABLE` / `NOT_VERIFIABLE` with reasons such as `no_pos_data`, `no_checkout_zone`, `no_camera_tracks`, `no_events`) and findings are observational signals for human review only.

### POS webhook

`POST /webhooks/pos` (enabled only when `STORE_ASSISTANT_POS_WEBHOOK_SECRET` is set):

- `X-POS-Signature: sha256=<HMAC-SHA256(secret, raw_body)>` required (`401` otherwise)
- optional `Idempotency-Key` (`200` replay with `idempotent_replay: true`; `409` on reuse with a different body)
- JSON payload with `store_id` + `transactions[]` (or single `transaction`); timestamps normalized to UTC with warnings for naive/future timestamps; content-hash upsert (`inserted`/`updated`/`unchanged`); duplicate IDs reported
- `422` validation errors, `413` too large, `503` + `Retry-After: 2` when SQLite is busy (retry is safe)

See [docs/API.md](docs/API.md) and [docs/INTEGRATION.md](docs/INTEGRATION.md) for the full contract.

## Alerts, Telegram, webhook and 429/503 handling

Configure via environment variables (or `.env` on D:, ignored by Git; see [`.env.example`](.env.example)):

- `STORE_ASSISTANT_TELEGRAM_BOT_TOKEN`, `STORE_ASSISTANT_TELEGRAM_CHAT_ID` — outbound Telegram alerts
- `STORE_ASSISTANT_TELEGRAM_WEBHOOK_SECRET` enables `POST /webhooks/telegram` and requires `X-Telegram-Bot-Api-Secret-Token`. A configured numeric chat ID limits commands to that chat.
- `STORE_ASSISTANT_WEBHOOK_URL`, `STORE_ASSISTANT_WEBHOOK_SECRET` — outbound webhook with `X-Store-Assistant-Signature: sha256=...`
- `STORE_ASSISTANT_POS_WEBHOOK_SECRET` — enables + signs the inbound POS webhook (HMAC-SHA256)
- `STORE_ASSISTANT_API_KEY` protects `/api/*` via `X-API-Key`. It is optional in loopback development, required on non-loopback binds and must be at least 16 characters in production.
- `STORE_ASSISTANT_ENV` — `demo` | `development` (default) | `production`
- `STORE_ASSISTANT_CROWD_THRESHOLD` — occupancy alert threshold (0 = disabled)
- Camera/queue/job/log settings — see [`.env.example`](.env.example) and [docs/OPERATIONS.md](docs/OPERATIONS.md)

All outbound HTTP uses a bounded retry policy (`store_assistant/resilience.py`):

- retries only transient statuses (`408, 425, 429, 500, 502, 503, 504`) and transport errors;
- honors `Retry-After` (seconds or HTTP-date) and stops if it exceeds the ceiling (default 60s);
- exponential backoff with jitter when `Retry-After` is absent;
- `Settings.http_max_retries` defaults to 2, allowing at most three attempts per outbound request.
- Transport failures are reported by exception type. Review logs and notification content before sharing them.

Telegram incoming webhook commands: `/status`, `/summary [store_id]`, `/alerts [limit]`, `/ack <alert_id>`, `/zones [store_id]`, `/help`.

## API summary

Full reference with examples: [docs/API.md](docs/API.md). Notable endpoints:

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Status, environment, component summary, DB ping and YOLO availability. Statistics require the configured key. Local paths are omitted. |
| GET | `/api/readiness` | Full configuration validation report (API key protected) |
| GET/POST | `/api/cameras`, `/api/cameras/{id}/status`, `/api/cameras/{id}/probe` | Camera list/create (URI credentials redacted), status without connecting, explicit `allow_live` probe |
| GET/POST/PUT/DELETE | `/api/zones...` | Zone editor CRUD with polygon validation |
| GET | `/api/summary` | Customer, zone, POS, conversion, audit, alert summary |
| GET | `/api/runs`, `/api/events`, `/api/tracks` | Pipeline runs, events, visitor tracks |
| POST | `/api/pos/import`, `/api/pos/audit` | Import POS CSV, run audit/correlation + `verifiability` |
| GET | `/api/pos/reconciliation` | `VERIFIABLE` / `NOT_VERIFIABLE` assessment for a store/run/camera scope |
| GET | `/api/findings`, `/api/pos/transactions` | Audit findings and POS data |
| GET | `/api/evidence`, `/api/evidence/{id}/image` | Evidence metadata and JPEG bytes (private, no-store) |
| GET/POST | `/api/alerts`, `/api/alerts/{id}/ack` | Alerts and acknowledgement |
| POST | `/api/pipeline/run` | Run pipeline on a data-dir video (sync `wait=true` or persistent background job) |
| GET | `/api/pipeline/jobs...` | Persisted background job status/results/errors (bounded pending queue) |
| POST | `/api/demo/run` | Explicitly synthetic demo (disabled in production) |
| POST | `/webhooks/telegram` | Telegram bot webhook |
| POST | `/webhooks/pos` | HMAC-authenticated POS webhook with idempotency |

## Tests

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m pytest -q
```

CP08-F finished with **136 passed**, 0 failed and 0 skipped in 249.42 seconds. All 82 baseline tests and 54 CP08 tests ran. Coverage includes domain/config/zones/resilience, production config validation/readiness (`DEMO/SIMULATION/LIVE/NOT_CONFIGURED/NOT_VERIFIABLE/ERROR`), log sanitization/rotation, security hardening (production guards, Telegram chat permissions, public health data, headers, size limits, ID/color/URI validation, credential redaction, backup/restore), SQLite, ingestion/video round-trip, mocked RTSP lifecycle (timeouts, reconnect/backoff, decode failure, lost source, bounded queue, clean shutdown), YOLO adapter (fake + real model on blank frame), ByteTrack, analytics, POS parser/auditor/service reconciliation, POS webhook (HMAC, idempotency, validation, timestamp normalization, busy retry), `NOT_VERIFIABLE` verifiability handling, persistent jobs (SQLite lifecycle, crash/restart non-duplication, queued resume, queue limits, error sanitization), evidence files/cleanup/path safety, alerts/Telegram/webhook retry semantics, pipeline failure persistence, API endpoints/API key/Telegram webhook, CLI (including ops commands), performance benchmarks and a Windows-native subprocess E2E (serve → health → demo → terminate → stale PID recovery). See [reports/test-results.md](reports/test-results.md).

## Performance benchmark

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant

# Full CP08 suite: synthetic pipeline, YOLO CPU, bounded queue, evidence export, long-running stability
.\.venv\Scripts\python.exe -m store_assistant benchmark --suite full --frames 60 --queue-frames 300 --evidence-snapshots 30 --stability-frames 600

# Individual suites
.\.venv\Scripts\python.exe -m store_assistant benchmark --suite pipeline --frames 120 --detector synthetic
.\.venv\Scripts\python.exe -m store_assistant benchmark --suite pipeline --frames 60 --detector yolo --model models\yolov8n.pt
.\.venv\Scripts\python.exe -m store_assistant benchmark --suite queue --frames 300
.\.venv\Scripts\python.exe -m store_assistant benchmark --suite evidence --evidence-snapshots 30
.\.venv\Scripts\python.exe -m store_assistant benchmark --suite stability --stability-frames 600
```

Two Windows verification runs used 16 logical CPUs, `torch 2.16.0+cpu` and the local YOLOv8n weights. CUDA was unavailable. Both used 640×360 synthetic input. See [all three measurements](reports/benchmark-results.md#cp08-e-windows-verification) and the [raw data](reports/cp08-benchmark-20261227.json).

| Metric | First verification | Repeat |
|---|---:|---:|
| Scripted pipeline p95 / wall FPS | 1.227 ms / 12.49 | 1.121 ms / 40.22 |
| Warm YOLOv8n CPU p95 / wall FPS | 36.848 ms / 25.45 | 33.584 ms / 28.77 |
| Queue p95 / dropped out of 300 | 19.810 ms / 78 | 20.035 ms / 77 |
| JPEG + DB write p95 | 485.808 ms | 491.999 ms |
| Stability over 600 frames, RSS growth | +0.03 MiB | +0.01 MiB |

The first verification missed 15 wall FPS on the scripted pipeline. Both YOLO p95 results were under 50 ms. The **original CP08 run** below exceeded the target, so latency varies across runs.

| Suite | Result |
|---|---|
| Synthetic pipeline (60 frames, 640×360) | p50 0.96 ms / p95 1.17 ms; 29.3 FPS wall; meets 50 ms target for **synthetic only** |
| Real YOLOv8n CPU (60 frames, 640×360, warm) | p50 51.6 ms / **p95 61.3 ms**; 16.3 FPS; **does NOT meet 50 ms p95** on CPU; CUDA not available |
| Bounded queue (300 frames, size 8, slow consumer) | max depth 8, 79 dropped (drop-oldest), queue latency p50 18.0 ms / p95 19.7 ms, clean shutdown, RSS delta 0 MB |
| Evidence export (30 snapshots) | p50 153 ms / p95 534 ms write+DB; 12.5 KB avg JPEG; read p95 3.0 ms |
| Stability (600 frames) | 126 FPS; RSS growth 0.0 MB, traced growth +0.022 MB after warmup; 2 evidence files (bounded); memory check OK |
| RTSP ingestion | **NOT_VERIFIABLE** — no permitted RTSP endpoint was available |

Per-frame timings cover source read through analytics. Wall FPS includes evidence and database writes. Warm YOLO executed real inference with zero people detected in these synthetic frames. The sample-video test verifies detection and tracking separately. End-to-end performance on store footage still requires an authorized feed.

## Security & data rules

- The [privacy review](reports/security-privacy-review.md) found no real credentials in the reviewed files. Git ignores `.env*` except `.env.example`, runtime databases, media, weights, logs, key files and local backups.
- Application logs rotate under `logs/`. The formatter filters common credential patterns in messages and tracebacks. Pipeline and job errors are sanitized before persistence. Protect third-party logs and process output separately.
- Keep all project paths inside `D:\CF`. Settings check the configured runtime directories before creating them. Use protected Windows storage for SQLite, backups, video and evidence. The camera table stores the full URI, including any embedded credentials.
- Production (`STORE_ASSISTANT_ENV=production`): demo endpoint/CLI disabled; requires `STORE_ASSISTANT_API_KEY` (>=16 chars); non-loopback binds require an API key in every environment; strict checks for weights, HTTPS + signing for outbound webhooks, Telegram webhook secret when a bot is configured, and POS webhook secret strength; startup refuses invalid config.
- The POS webhook verifies HMAC-SHA256 over the raw body. The Telegram webhook is disabled until its secret is configured. API, health and webhook responses carry `Cache-Control: private, no-store`. The middleware rejects oversized declared bodies. Use an ingress size limit and TLS for network access.
- Video path validation for `/api/pipeline/run` only accepts files inside the project data directory with known video extensions; evidence path resolution rejects traversal; evidence cleanup supports retention deletion.
- Configured integrations can transmit alert details and Telegram command replies, including store metrics. The built-in notifiers send no footage or evidence images. Limit recipients and keep credentials out of URLs in logs and shell history.
- SQLite uses WAL and `synchronous=NORMAL` for crash safety on Windows; online backup/restore validates integrity and required tables before writing.
- Findings are observational signals for human review; the system does not determine fraud or criminal conduct.

## Known limitations / open items

- No real camera/RTSP stream, real POS export/webhook sender or Telegram bot credentials were supplied; adapters and tests use simulated/mocked inputs. Real RTSP ingestion performance/connection, real POS delivery and Telegram delivery remain **NOT_VERIFIABLE** until configured and probed with authorised real endpoints.
- CPU latency varies. Across three CP08 runs YOLOv8n p95 ranged from 33.584 to 61.328 ms. The 50 ms target is unconfirmed for live stores. This installation has CPU-only torch.
- Only the JSON boolean `true` authorizes a camera probe. The API exposes camera status and probe routes. For live processing use the CLI `run-camera --allow-live`.
- CSV import, POS audit and reconciliation have automated tests. A signed POS fixture was sent twice over loopback in production mode. Exactly one local transaction was recorded.
- The dashboard itself is static HTML/JS; protect `/api/*` with `STORE_ASSISTANT_API_KEY` when exposed beyond localhost (production requires it).
- OCR of receipts, multi-camera cross-tracking and product recognition are out of scope for this MVP.

## Checkpoint policy

Every completed chunk follows `IMPLEMENT → TEST → COMMIT → PUSH → VERIFY REMOTE`. The project state is written to [reports/RESUME_STATE.md](reports/RESUME_STATE.md) so a new session can resume after provider 503/429 interruptions without losing work. See the checkpoint table in [reports/progress.md](reports/progress.md).
