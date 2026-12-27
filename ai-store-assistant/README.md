# AI Store Assistant

Windows-native store analytics MVP: camera/video ingestion → YOLO person detection → ByteTrack tracking → shared event pipeline → customer analytics, POS audit, SQLite evidence, FastAPI + dashboard, Telegram/webhook alerts and a zone editor.

> **Runtime scope:** everything runs natively on Windows with all project data, Python, caches and FFmpeg on `D:` (`D:\CF`). No Linux, WSL, Docker or C:-drive project files are used.
> **Current status (2026-12-27):** 82 automated tests pass (including a real YOLOv8n CPU pipeline run on a sample video). Real camera streams, real POS exports and Telegram credentials were not provided; the demo endpoint and tests use simulated inputs explicitly labelled as such.

## Project reports

- [Progress and checkpoint history](reports/progress.md)
- [Resume state for interrupted sessions](reports/RESUME_STATE.md)
- [Test results](reports/test-results.md)
- [Benchmark results](reports/benchmark-results.md)
- [Blockers](reports/blockers.md)
- [Environment report](reports/environment-report.md)
- [Resume recovery report](reports/resume-recovery-report.md)

## Features

| Area | Implementation |
|---|---|
| Camera / video ingestion | OpenCV source for webcam indexes, RTSP/HTTP streams and video files; image-folder source; deterministic synthetic source; bounded reconnect/backoff for live streams |
| YOLO detector | Ultralytics `YOLOv8n` person detector (class 0 filter), CPU/CUDA selectable, lazy model loading, clear error when weights are missing |
| ByteTrack | Self-contained Kalman filter + two-stage IoU association (high-score first, low-score second), occlusion recovery and bounded lost-track buffer |
| Shared pipeline | One pipeline for detection, tracking, analytics, evidence, alerts, SQLite run tracking, partial-run persistence on failure, frame timing metrics |
| Customer analytics | Visits, unique visitors, visit duration, peak/average occupancy, zone entries/exits/dwell, visits per hour, peak hour, checkout conversion |
| POS audit | Flexible CSV import, line-item grouping, duplicate detection, arithmetic/discount/void/line-item checks, checkout-video correlation (`checkout_without_transaction`, `transaction_without_customer`) with reconciliation on re-audit |
| SQLite | WAL mode, foreign keys, schema for stores/cameras/zones/runs/tracks/events/evidence/POS/findings/alerts, indexes |
| Evidence Manager | JPEG snapshots (track crop or full frame), SHA-256, metadata, safe path resolution, max snapshots per track, retention cleanup |
| FastAPI | Health, zones CRUD, summary, runs, events, tracks, POS import/audit, findings, evidence + image bytes, alerts + ack, pipeline jobs, demo, Telegram webhook, API-key protection |
| Dashboard | Single-page vanilla JS dashboard with KPI cards, zone editor canvas, analytics tables, POS import/audit, findings, alerts, events, tracks, runs and evidence gallery |
| Telegram / webhook | Telegram Bot API messages + outgoing generic webhook with HMAC-SHA256 signature; bounded retries with `Retry-After`, exponential backoff + jitter for 429/503 |
| Zone editor | Normalized polygon validation (range, area, self-intersection, zone type), create/update/delete through API and dashboard canvas |
| CLI | `init-db`, `serve`, `run-video`, `demo`, `import-pos`, `audit-pos`, `cleanup-evidence`, `benchmark` |
| Tests | Unit + integration tests; real YOLO integration test runs when weights/sample are present |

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
   │  ├─ ingestion\           # FrameSource, OpenCV / synthetic / image folder
   │  ├─ detection\           # detector interface + Ultralytics YOLO adapter
   │  ├─ tracking\            # ByteTrack + Kalman filter
   │  ├─ analytics\           # AnalyticsEngine + AnalyticsService
   │  ├─ pos\                 # CSV parser, audit rules, service
   │  ├─ evidence\            # EvidenceManager
   │  ├─ alerts\              # Telegram/webhook notifiers + dispatcher
   │  ├─ pipeline\            # SharedPipeline + background job manager
   │  ├─ storage\             # SQLite schema + repository
   │  ├─ zones\               # polygon geometry/validation
   │  ├─ api\                 # FastAPI app + schemas
   │  ├─ dashboard\           # index.html, app.js, styles.css
   │  ├─ benchmarks\          # performance benchmark
   │  ├─ demo.py              # explicitly synthetic demo
   │  ├─ resilience.py        # bounded 429/503 retry policy
   │  └─ cli.py
   ├─ tests\                  # 82 tests
   ├─ config\                 # zones.example.json, pos_sample.csv
   ├─ models\                 # yolov8n.pt (ignored)
   ├─ data\                   # SQLite, evidence, videos (ignored)
   ├─ reports\                # markdown reports (tracked)
   ├─ docs\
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
- Installed stack: `ultralytics 8.4.262`, `torch 2.16.0+cpu`, `opencv-python 5.1.0.95`, `numpy 2.4.6`, `scipy 1.17.1`, `fastapi 0.168.5`, `uvicorn 0.58.0`, `pytest 9.2.0`

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt   # only if rebuilding
```

## Quick start

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant

# 1. Inspect / initialize SQLite
.\.venv\Scripts\python.exe -m store_assistant init-db

# 2. Run the synthetic demo (creates 2 zones, a tracked visitor, evidence,
#    matching POS + a mismatched receipt finding and an alert)
.\.venv\Scripts\python.exe -m store_assistant demo

# 3. Serve the API + dashboard
.\.venv\Scripts\python.exe -m store_assistant serve --host 127.0.0.1 --port 8000
# Open http://127.0.0.1:8000/  (Swagger: http://127.0.0.1:8000/docs)
```

The demo is explicitly simulated (`simulation: true`): it uses scripted synthetic frames and a deterministic detector, while exercising the production tracking, analytics, SQLite, evidence, alerting and POS audit code paths.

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

For webcam/RTSP sources use `OpenCVFrameSource` (the API currently accepts video files; a camera source can be wired through the same `SharedPipeline.run_source`).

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

Audit rules: `receipt_total_mismatch`, `duplicate_transaction`, `void_or_refund`, `zero_or_negative_total`, `excessive_discount`, `invalid_line_item`, `missing_payment_method`, `unknown_transaction_status`, plus video correlation `checkout_without_transaction` (high) and `transaction_without_customer` (low). Re-auditing a run reconciles stale findings/alerts without re-sending notifications for unchanged alerts.

## Alerts, Telegram, webhook and 429/503 handling

Configure via environment variables (or `.env` on D:, ignored by Git; see [`.env.example`](.env.example)):

- `STORE_ASSISTANT_TELEGRAM_BOT_TOKEN`, `STORE_ASSISTANT_TELEGRAM_CHAT_ID` — outbound Telegram alerts
- `STORE_ASSISTANT_TELEGRAM_WEBHOOK_SECRET` — validates `X-Telegram-Bot-Api-Secret-Token` on `POST /webhooks/telegram`
- `STORE_ASSISTANT_WEBHOOK_URL`, `STORE_ASSISTANT_WEBHOOK_SECRET` — outbound webhook with `X-Store-Assistant-Signature: sha256=...`
- `STORE_ASSISTANT_API_KEY` — optional `X-API-Key` for `/api/*` (health/dashboard stay public)
- `STORE_ASSISTANT_CROWD_THRESHOLD` — occupancy alert threshold (0 = disabled)

All outbound HTTP uses a bounded retry policy (`store_assistant/resilience.py`):

- retries only transient statuses (`408, 425, 429, 500, 502, 503, 504`) and transport errors;
- honors `Retry-After` (seconds or HTTP-date) and stops if it exceeds the ceiling (default 60s);
- exponential backoff with jitter when `Retry-After` is absent;
- bounded attempts (`STORE_ASSISTANT_HTTP_MAX_RETRIES`, default 2 → max 3 attempts);
- tokens/secrets are never logged or included in error strings.

Telegram incoming webhook commands: `/status`, `/summary [store_id]`, `/alerts [limit]`, `/ack <alert_id>`, `/zones [store_id]`, `/help`.

## API summary

Full reference with examples: [docs/API.md](docs/API.md). Notable endpoints:

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Status, DB ping, stats, YOLO availability, public settings |
| GET/POST/PUT/DELETE | `/api/zones...` | Zone editor CRUD with polygon validation |
| GET | `/api/summary` | Customer, zone, POS, conversion, audit, alert summary |
| GET | `/api/runs`, `/api/events`, `/api/tracks` | Pipeline runs, events, visitor tracks |
| POST | `/api/pos/import`, `/api/pos/audit` | Import POS CSV, run audit/correlation |
| GET | `/api/findings`, `/api/pos/transactions` | Audit findings and POS data |
| GET | `/api/evidence`, `/api/evidence/{id}/image` | Evidence metadata and JPEG bytes |
| GET/POST | `/api/alerts`, `/api/alerts/{id}/ack` | Alerts and acknowledgement |
| POST | `/api/pipeline/run` | Run real pipeline on a D: video (sync `wait=true` or background job) |
| GET | `/api/pipeline/jobs...` | Background job status |
| POST | `/api/demo/run` | Explicitly synthetic demo |
| POST | `/webhooks/telegram` | Telegram bot webhook |

## Tests

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m pytest -q
```

Current result: **82 passed**. Coverage includes domain/config/zones/resilience, SQLite, ingestion/video round-trip, YOLO adapter (fake + real model on blank frame), ByteTrack (ID stability, low-score stage, occlusion recovery, buffer expiry), analytics, POS parser/auditor/service reconciliation, evidence files/cleanup/path safety, alerts/Telegram/webhook retry semantics, pipeline failure persistence, API endpoints/API key/Telegram webhook, CLI, full API flow and real YOLO sample-video pipeline (skipped only if weights/sample are absent). See [reports/test-results.md](reports/test-results.md).

## Performance benchmark

```powershell
.\.venv\Scripts\python.exe -m store_assistant benchmark --frames 120 --detector synthetic
.\.venv\Scripts\python.exe -m store_assistant benchmark --frames 10 --detector yolo --model models\yolov8n.pt
```

Measured on this Windows machine (CPU-only, `torch.cuda.is_available() == False`): see [reports/benchmark-results.md](reports/benchmark-results.md). Real YOLOv8n CPU inference is roughly 70 ms/frame p50 on synthetic 640×360 frames (warm), which misses the 50 ms p95 target; GPU/CUDA or a smaller/quantized model is recommended for high-FPS multi-camera deployments. Synthetic pipeline stages (tracking/analytics) are ~1–2 ms/frame.

## Security & data rules

- No secrets in Git; `.env` is ignored, `.env.example` only documents variable names.
- Dashboard stores an optional API key in `sessionStorage` only.
- Evidence path resolution rejects traversal outside the evidence root.
- Video path validation for `/api/pipeline/run` only accepts files inside the project data directory or on the workspace drive (D:), with known video extensions.
- SQLite uses WAL and `synchronous=NORMAL` to reduce Windows commit latency while keeping crash safety.

## Known limitations / open items

- No real camera/RTSP stream, real POS export or Telegram bot credentials were supplied; adapters and tests use simulated/mocked inputs.
- CUDA is not available in the installed CPU torch build; CPU YOLO throughput is below the 50 ms p95 target.
- Camera ingestion supports webcam/RTSP in code but the HTTP API currently exposes file-based runs and the synthetic demo only.
- The dashboard is a lightweight static page without authentication of its own; protect the API with `STORE_ASSISTANT_API_KEY` when exposed beyond localhost.
- Live streaming ingestion jobs are not persisted/resumed across server restarts.
- OCR of receipts, multi-camera cross-tracking and product recognition are out of scope for this MVP.

## Checkpoint policy

Every completed chunk follows `IMPLEMENT → TEST → COMMIT → PUSH → VERIFY REMOTE`. The project state is written to [reports/RESUME_STATE.md](reports/RESUME_STATE.md) so a new session can resume after provider 503/429 interruptions without losing work. See the checkpoint table in [reports/progress.md](reports/progress.md).
