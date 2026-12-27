# API Reference — AI Store Assistant

Base URL for local server: `http://127.0.0.1:8000`

Interactive docs: `GET /docs` (Swagger UI) and `GET /openapi.json`.

## Authentication

If `STORE_ASSISTANT_API_KEY` is set, every `/api/*` request must send:

```http
X-API-Key: <your-key>
```

Missing/wrong key returns `401 {"detail": "Invalid or missing API key"}`. `/health`, `/`, `/assets/*`, `/docs` and `/webhooks/telegram` are not protected by the API key; the Telegram webhook uses `X-Telegram-Bot-Api-Secret-Token` when `STORE_ASSISTANT_TELEGRAM_WEBHOOK_SECRET` is set.

Error responses use FastAPI format: `{"detail": "message"}` with status `400`, `401`, `404`, `413`, `422` or `500`.

## System

### `GET /api/readiness`

(API key protected.) Runs configuration validation for the current environment and returns `environment`, `mode` (`DEMO` / `DEVELOPMENT` / `LIVE`), `valid`, `errors[]`, `warnings[]`, `components{name: {status, kind, detail, ...}}` and `statuses{name: status}`. Component status values: `LIVE`, `NOT_CONFIGURED`, `NOT_VERIFIABLE`, `ERROR`. No credential values or raw camera URIs are returned.

### `GET /health`

Returns status, version, time, environment, mode, component status summary, `config_valid`, DB ping, table counts, YOLO availability and public settings (secrets redacted). `/health`, `/`, `/assets/*`, `/docs` and webhooks are not protected by the API key.

```json
{
  "status": "ok",
  "version": "0.1.0",
  "db": true,
  "stats": {"stores": 1, "cameras": 1, "zones": 2, "pipeline_runs": 1, "events": 6, "evidence": 2},
  "yolo": {"installed": true, "version": "8.4.262", "weights_path": "D:\\CF\\ai-store-assistant\\models\\yolov8n.pt", "weights_present": true},
  "settings": {"api_key_configured": false, "telegram_configured": false, "webhook_configured": false}
}
```

## Stores and cameras

| Method | Path | Body / Query | Notes |
|---|---|---|---|
| GET | `/api/stores` | — | List stores |
| POST | `/api/stores` | `{"store_id": "store-1", "name": "Store 1", "address": "", "timezone": "Asia/Ho_Chi_Minh"}` | Insert or update (201) |
| GET | `/api/cameras?store_id=` | — | List cameras (`source_uri` credentials are redacted as `<REDACTED>`) |
| POST | `/api/cameras` | `{"camera_id": "cam-1", "store_id": "store-1", "name": "Entrance", "source_uri": "rtsp://...", "location": "front"}` | Insert or update (201); `source_uri` scheme/host/port validated |
| GET | `/api/cameras/{camera_id}/status` | — | Camera configuration status without connecting (`LIVE` / `NOT_CONFIGURED` / `NOT_VERIFIABLE` / `ERROR`) |
| POST | `/api/cameras/{camera_id}/probe` | `{"allow_live": false, "timeout_seconds": 5}` | Validates status; connects to the camera **only** when `allow_live=true`; URI credentials are never returned |

Zones and pipeline runs auto-create stores/cameras if missing. IDs are validated as 1–64 chars of letters, digits, `.`, `_`, `-`; zone colors must be `#RRGGBB`; request bodies are capped by `STORE_ASSISTANT_MAX_REQUEST_BYTES` (413).

## Zones (Zone Editor)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/zones?store_id=&camera_id=` | List zones |
| POST | `/api/zones` | Create zone (201) |
| PUT | `/api/zones/{zone_id}` | Update name/zone_type/polygon/color |
| DELETE | `/api/zones/{zone_id}` | Delete zone |

Create request:

```json
{
  "store_id": "store-1",
  "camera_id": "cam-1",
  "name": "Checkout",
  "zone_type": "checkout",
  "polygon": [[0.66, 0.45], [0.99, 0.45], [0.99, 0.99], [0.66, 0.99]],
  "color": "#22c55e"
}
```

Validation: at least 3 points; coordinates finite and normalized in `[0, 1]`; non-zero area; no self-intersection; `zone_type` in `entrance, checkout, shelf, aisle, restricted, storage, other`.

```powershell
$zone = @{
  store_id="store-1"; camera_id="cam-1"; name="Checkout"; zone_type="checkout"; color="#22c55e"
  polygon=@(@(0.66,0.45), @(0.99,0.45), @(0.99,0.99), @(0.66,0.99))
} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/zones -ContentType 'application/json' -Body $zone
```

## Analytics

### `GET /api/summary`

Query: `store_id` (default `store-1`), `camera_id`, `run_id`, `since`, `until` (ISO), `window_seconds` (checkout correlation window).

Response fields include: `unique_visitors`, `avg_visit_seconds`, `peak_occupancy`, `avg_occupancy`, `visits_per_hour`, `peak_hour`, `zones[]` (entries/exits/unique_visitors/total_dwell_ms/avg_dwell_ms), `pos` (transactions/completed/void/refunded/revenue/avg_ticket/currency), `checkout` (configured/checkout_visitors/matched_transactions/conversion_rate/window_seconds), `audit` (findings/by_severity/by_rule), `alerts.open`, `event_count`, `events_truncated`, `data_window`.

### Runs / events / tracks

- `GET /api/runs?store_id=&limit=50`
- `GET /api/runs/{run_id}`
- `GET /api/events?store_id=&camera_id=&run_id=&event_type=&start=&end=&limit=200&offset=0&ascending=false`
- `GET /api/tracks?store_id=&camera_id=&run_id=&limit=500`

## POS

### `POST /api/pos/import`

`multipart/form-data`: `store_id` (form field), `file` (CSV upload, max 10 MB), optional `default_currency` (default `VND`).

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/pos/import `
  -Form @{ store_id="store-1"; file=Get-Item .\config\pos_sample.csv }
```

Response: `row_count`, `transactions_imported`, `duplicates`, `errors[]`, `warnings[]`, `findings_created`, `store_id`, `filename`.

### `POST /api/pos/audit`

Body:

```json
{"store_id": "store-1", "camera_id": "cam-1", "run_id": "run_...", "window_seconds": 120, "dispatch_alerts": true}
```

Runs transaction rules against in-window POS transactions and video correlation against stored tracks/events/zones. Re-audit reconciles previous findings/alerts for the same scope. Response: `{"findings": [...], "count": n}`.

### `GET /api/pos/transactions?store_id=&start=&end=&status=&limit=500`

Returns POS transactions with items.

### `GET /api/findings?store_id=&run_id=&severity=&min_severity=&rule=&limit=200`

## Evidence

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/evidence?store_id=&camera_id=&run_id=&track_id=&event_type=&limit=200` | Metadata list |
| GET | `/api/evidence/{evidence_id}` | Single metadata record |
| GET | `/api/evidence/{evidence_id}/image` | JPEG bytes (`image/jpeg`) |
| POST | `/api/evidence/cleanup?retention_days=30` | Delete old files + DB rows |

Evidence image paths are relative to `data/evidence`; path traversal is rejected. Cleanup returns `removed`, `bytes_freed`, `errors`, `cutoff`, `retention_days`.

## Alerts

- `GET /api/alerts?store_id=&status=open&limit=200`
- `POST /api/alerts/{alert_id}/ack` → `{"alert_id", "acknowledged": bool, "status"}`

## Pipeline runs

### `POST /api/pipeline/run`

Body:

```json
{
  "video_path": "store.mp4",
  "store_id": "store-1",
  "camera_id": "cam-1",
  "max_frames": null,
  "fps_override": null,
  "auto_pos_audit": true,
  "pos_audit_window_seconds": 120,
  "wait": false
}
```

- Relative `video_path` resolves under `data/videos`; absolute paths must be inside the data directory or on the same drive as the workspace (D:), with extension `.mp4/.avi/.mov/.mkv/.webm/.m4v`.
- `wait=true` runs synchronously and returns `{"job": null, "result": {...}}`.
- `wait=false` returns `202 {"job": {"job_id", "status": "queued", ...}}`.

### Background jobs

- `GET /api/pipeline/jobs` — list persisted jobs (newest first)
- `GET /api/pipeline/jobs/{job_id}` — status `queued/running/completed/failed`, timestamps, `run_id`, `result`, `error`

Job state is persisted in SQLite table `pipeline_jobs` (options, timestamps, error, result JSON). Across a server restart:

- jobs left `running` are marked `failed` with an interruption error and are **not** re-run automatically (prevents duplicate work);
- pipeline runs left `running` are also marked `failed` with an interruption error;
- jobs still `queued` are resumed exactly once (atomic `queued -> running` transition);
- completed/failed jobs and their results remain queryable.

Submitting when the bounded pending queue is full returns `503` with `Retry-After: 2`. Concurrency/pending limits: `STORE_ASSISTANT_JOB_MAX_CONCURRENT` (default 1), `STORE_ASSISTANT_JOB_MAX_PENDING` (default 16), `STORE_ASSISTANT_JOB_MAX_HISTORY` (default 200).

### `POST /api/demo/run`

Body: `{"store_id": "store-1", "camera_id": "cam-1", "frames": 40, "fps": 10, "create_pos": true, "create_restricted_zone": false}`

`frames` must be in `[20, 600]`. Response includes `simulation: true`, `run`, `summary`, `findings`, `alerts`. This uses synthetic frames and a scripted detector.

## Telegram webhook

### `POST /webhooks/telegram`

If `STORE_ASSISTANT_TELEGRAM_WEBHOOK_SECRET` is set, require header `X-Telegram-Bot-Api-Secret-Token: <secret>`.

Accepts a standard Telegram update with `message.text` and `message.chat.id`. Commands:

| Command | Reply |
|---|---|
| `/status` | DB counts and open alert count |
| `/summary [store_id]` | Visitors, occupancy, avg visit, zone entries, revenue, conversion, findings, open alerts |
| `/alerts [limit]` | Latest open alerts |
| `/ack <alert_id>` | Acknowledge alert |
| `/zones [store_id]` | Configured zones |
| `/help` or `/start` | Command list |

The endpoint returns `{"ok": true, "reply": "...", "chat_id": ..., "delivery": ...}`. When `STORE_ASSISTANT_TELEGRAM_BOT_TOKEN` is configured, the reply is also sent via Telegram Bot API `sendMessage` using the incoming chat ID.

## Example: end-to-end with curl

```powershell
# health
curl.exe -s http://127.0.0.1:8000/health

# run demo
curl.exe -s -X POST http://127.0.0.1:8000/api/demo/run -H "Content-Type: application/json" `
  -d '{"store_id":"store-1","camera_id":"cam-1","frames":40,"fps":10,"create_pos":true}'

# summary
curl.exe -s "http://127.0.0.1:8000/api/summary?store_id=store-1&camera_id=cam-1"
```
