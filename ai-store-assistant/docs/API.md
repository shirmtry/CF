# API Reference — AI Store Assistant

Base URL for local server: `http://127.0.0.1:8000`

Interactive docs: `GET /docs` (Swagger UI) and `GET /openapi.json`.

## Authentication

If `STORE_ASSISTANT_API_KEY` is set, every `/api/*` request must send:

```http
X-API-Key: <your-key>
```

Production requires at least 16 characters. The server also requires a key for non-loopback binds. A missing or incorrect API key on a protected route returns `401`. The static dashboard, assets, API documentation and health status are public. Each webhook requires its own configured secret. API, webhook and health responses use `Cache-Control: private, no-store`.

Errors include a `detail` field. Retry only transient failures, cap attempts and honor `Retry-After`. An unconfigured webhook needs configuration before another request.

## System

### `GET /api/readiness`

(API key protected.) Runs configuration validation for the current environment and returns `environment`, `mode` (`DEMO` / `DEVELOPMENT` / `LIVE`), `valid`, `errors[]`, `warnings[]`, `components{name: {status, kind, detail, ...}}` and `statuses{name: status}`. Component status values: `LIVE`, `NOT_CONFIGURED`, `NOT_VERIFIABLE`, `ERROR`. No credential values or raw camera URIs are returned.

### `GET /health`

Returns status, version, time, environment, mode, component statuses, `config_valid`, DB ping and YOLO availability. Health omits local paths. When an API key is configured, `stats` is empty unless the client supplies a valid `X-API-Key`. An excerpt of the public response follows.

```json
{
  "status": "ok",
  "version": "0.1.0",
  "db": true,
  "stats": {},
  "yolo": {"installed": true, "version": "8.4.262", "weights_present": true},
  "settings": {"environment": "production", "demo_allowed": false}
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
| POST | `/api/cameras/{camera_id}/probe` | `{"allow_live": false, "timeout_seconds": 5}` | Only JSON `true` permits a connection. Omit or set `false` for a check without connecting. Other types return `422`. |

Zones and pipeline runs can create missing stores and cameras. Store, camera and zone creation routes validate IDs as 1–64 characters starting with a letter or digit and then letters, digits, `.`, `_` or `-`. Zone colors must be `#RRGGBB`. A declared `Content-Length` above `STORE_ASSISTANT_MAX_REQUEST_BYTES` returns `413`. Enforce a streaming size limit at the HTTP ingress as well.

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

Runs transaction rules against in-window POS transactions and video correlation against stored tracks/events/zones. Re-audit reconciles previous findings/alerts for the same scope. Response: `{"findings": [...], "count": n, "verifiability": {...}}`.

`verifiability` reports whether reconciliation is actually possible: `status` is `VERIFIABLE` or `NOT_VERIFIABLE` with `reasons` (`no_pos_data`, `no_checkout_zone`, `no_camera_tracks`, `no_events`, `run_incomplete`), counts (`pos_transactions_in_window`, `camera_tracks`, `checkout_visits`, `matched_transactions`, `checkout_visits_without_transaction`, `transactions_without_customer`) and an observational-only `note`. Correlation findings carry the same status in `metadata.verifiability` / `metadata.verifiability_reasons`. Findings are operational signals for human review only; they do not establish fraud or criminal conduct.

### `GET /api/pos/reconciliation?store_id=&camera_id=&run_id=&window_seconds=`

Returns the `verifiability` object for the given scope without creating findings.

### `GET /api/pos/transactions?store_id=&start=&end=&status=&limit=500`

Returns POS transactions with items.

### `POST /webhooks/pos` (POS webhook)

- Disabled (`503`) unless `STORE_ASSISTANT_POS_WEBHOOK_SECRET` is configured.
- Headers:
  - `Content-Type: application/json`
  - `X-POS-Signature: sha256=<hex HMAC-SHA256(secret, raw request body)>` — required; missing/invalid → `401`.
  - `Idempotency-Key: <1-200 printable chars>` — optional. Same key + same body → cached response with `"idempotent_replay": true`; same key + different body → `409`.
- Body:

```json
{
  "store_id": "store-1",
  "transactions": [
    {
      "transaction_id": "T-1001",
      "timestamp": "2026-12-27T13:00:00+07:00",
      "subtotal": 100000, "discount": 0, "tax": 0, "total": 100000,
      "cashier": "Alice", "register": "R1", "payment_method": "cash",
      "status": "completed", "currency": "VND",
      "items": [{"sku": "SKU1", "name": "Milk", "quantity": 1, "unit_price": 100000, "line_total": 100000}]
    }
  ]
}
```

  - A single transaction may be sent as `"transaction": {...}` instead of `"transactions"`.
  - Required per transaction: `transaction_id` (1–128 chars `[A-Za-z0-9._:-]`, starts alphanumeric), `timestamp` (ISO-8601 string, offset normalized to UTC; naive timestamps treated as UTC with warning), `total` (finite JSON number; booleans/strings rejected). Optional: `subtotal`, `discount`, `tax`, `payment_method`, `status` (normalized), `currency` (3 letters, default `VND`), `cashier`, `register`, `items[]` (max 200; numeric `quantity`/`unit_price`/`line_total`; line_total defaults to quantity × unit_price). `subtotal` defaults to sum of line totals or `total + discount - tax`.
  - Limits: max 1000 transactions, max body `STORE_ASSISTANT_POS_WEBHOOK_MAX_BYTES` (default 2 MiB) → `413`.
- Dedupe/upsert: each transaction is compared by content hash (`inserted` / `updated` / `unchanged`); duplicate IDs inside one payload keep the first occurrence and are listed in `duplicates`. Transaction-level audit findings are created (same rules as CSV import). Retrying the same delivery is safe even without `Idempotency-Key`.
- Timestamp reconciliation: future timestamps beyond `STORE_ASSISTANT_POS_CLOCK_TOLERANCE_SECONDS` (default 300 s) are accepted with a `future_timestamp` warning including `skew_seconds`.
- Response `200`:

```json
{
  "ok": true, "store_id": "store-1",
  "transactions_received": 1, "transactions_valid": 1, "transactions_imported": 1,
  "inserted": 1, "updated": 0, "unchanged": 0,
  "duplicates": [], "errors": [], "warnings": [],
  "findings_created": 0, "received_at": "...", "idempotent_replay": false
}
```

- Errors: invalid JSON / missing store_id / invalid transactions shape → `422` (when every transaction is invalid, `errors[]` details are returned); partial invalid transactions → `200` with `errors[]` and only valid transactions imported; SQLite busy → `503` with `Retry-After: 2` (safe to retry with the same `Idempotency-Key`).

- Idempotency receipts are stored in SQLite and pruned after `STORE_ASSISTANT_POS_WEBHOOK_RECEIPT_RETENTION_DAYS` (default 30; `0` disables pruning).

### `GET /api/findings?store_id=&run_id=&severity=&min_severity=&rule=&limit=200`

Finding records include neutral human-review fields: `review_status` (`pending_review` default, `reviewed`, `dismissed`, `escalated`), `reviewed_at`, `reviewed_by`, `review_note`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/findings/{finding_id}` | Finding with review history |
| POST | `/api/findings/{finding_id}/review` | Body `{"status": "...", "reviewer": "<=128 chars", "note": "<=1000 chars"}`; appends audit-trail row; `422` invalid, `404` missing |
| GET | `/api/findings/{finding_id}/reviews` | Review history, newest first |

Review states are workflow markers only; they do not assert theft, fraud, or misconduct. Keep `NOT_VERIFIABLE` findings annotated and require human review.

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

- Relative `video_path` starts under `data/videos`. Both absolute and relative paths must stay inside the configured data directory and use `.mp4/.avi/.mov/.mkv/.webm/.m4v`.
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

The endpoint returns `503` until `STORE_ASSISTANT_TELEGRAM_WEBHOOK_SECRET` is set. It requires the matching `X-Telegram-Bot-Api-Secret-Token` header (`401` otherwise). When `STORE_ASSISTANT_TELEGRAM_CHAT_ID` is configured, a missing or different chat ID returns `403` before any command runs. Use a numeric chat ID, including the minus sign for groups where applicable.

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
