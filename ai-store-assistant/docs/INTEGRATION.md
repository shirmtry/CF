# Integration Guide — Camera/RTSP, POS, Telegram & Webhooks

This document explains how to connect real store systems and what can be verified without real devices/credentials.

> Enable integrations only with the store owner's approval. Configured notifiers can transmit alert details and Telegram command replies, including store metrics. Keep them disabled when working with fixtures. See the [privacy review](../reports/security-privacy-review.md).

## 0. Status vocabulary

`readiness.py` and the dashboard use these statuses:

- `DEMO` — application running in `STORE_ASSISTANT_ENV=demo`.
- `SIMULATION` — data from synthetic frames / scripted detector (demo, benchmarks, tests).
- `LIVE` — component operational/verified, or data from a live camera source.
- `NOT_CONFIGURED` — optional component not configured.
- `NOT_VERIFIABLE` — configuration present but not verified (no probe permission, no credentials test, no live endpoint).
- `ERROR` — invalid configuration or failed verification.

Run `.\scripts\validate-config.ps1` or `GET /api/readiness` for current component statuses.

## 1. Cameras / RTSP

### Supported sources

| Source | `source_uri` example | Notes |
|---|---|---|
| RTSP | `rtsp://user:pass@192.168.1.50:554/Streaming/Channels/101` | FFmpeg backend; open/read timeouts; reconnect |
| RTSPS | `rtsps://camera.local:322/stream` | TLS handled by OpenCV/FFmpeg |
| HTTP(S) stream | `http://camera.local/mjpeg` | depends on codec support in OpenCV build |
| RTMP | `rtmp://camera.local/live` | via FFmpeg |
| Webcam index | `0` | local device; avoid on servers |
| Video file (pipeline only) | `data\videos\store.mp4` | uploaded/API runs, recorded data (`RECORDED`) |

### Register a camera

```powershell
$body = @{
  camera_id="cam-entrance"; store_id="store-1"; name="Entrance"
  source_uri="rtsp://user:pass@192.168.1.50:554/Streaming/Channels/101"; location="front"
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/cameras -ContentType 'application/json' -Body $body
```

- `source_uri` is validated (scheme must be `rtsp/rtsps/rtmp/http/https` with host + valid port, or numeric webcam index 0–64).
- SQLite and its backups contain the full camera URI. Restrict file permissions. The camera response and run label mask user information and omit query strings and fragments. Do not embed credentials in URL paths or shell history.
- A format check does not connect. The status and readiness endpoints return `NOT_VERIFIABLE` for a valid unprobed URI. A successful explicit probe reports `LIVE` for that request. Use the JSON boolean `true` for `allow_live`. Other types return `422`.

### Explicit probe (connect only with permission)

```powershell
# Validate only (no connection):
.\scripts\validate-config.ps1
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/cameras/cam-entrance/status

# Probe (connects once, decodes one frame):
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/cameras/cam-entrance/probe `
  -ContentType 'application/json' -Body '{"allow_live": true, "timeout_seconds": 5}'
# or
.\.venv\Scripts\python.exe -m store_assistant camera-check `
  --source "rtsp://user:pass@192.168.1.50:554/stream" --probe --allow-live --timeout 5
```

Returned status: `LIVE` (opened + one frame decoded, includes width/height/fps/latency), `NOT_VERIFIABLE` (no permission), `ERROR` (invalid/unreachable), `NOT_CONFIGURED` (empty URI).

### Live pipeline run

```powershell
.\.venv\Scripts\python.exe -m store_assistant run-camera `
  --source "rtsp://user:pass@192.168.1.50:554/Streaming/Channels/101" `
  --store-id store-1 --camera-id cam-entrance --allow-live `
  --max-frames 300 --auto-pos-audit
```

- `--allow-live` is mandatory; without it the CLI exits 2 and never connects.
- Frames go through `QueuedFrameSource` (bounded queue, drop-oldest) so slow CPU inference cannot grow memory unbounded; drops and queue latency percentiles are recorded in `run.metrics.ingestion` (including nested `source_stats` with `duplicate_frames` and `timestamp_regressions` for live sources).
- Live timestamps are host-clock based and clamped to be non-decreasing; consecutive duplicate frames are counted (observability only, not dropped by default). One reader thread decodes each stream once; inference runs once per processed frame. Multi-camera deployments run one process/pipeline per stream; SQLite records are keyed by `store_id`/`camera_id`/`run_id`.
- Camera lifecycle controls (environment variables):
  - `STORE_ASSISTANT_CAMERA_RECONNECT_ATTEMPTS` (default 3)
  - `STORE_ASSISTANT_CAMERA_RECONNECT_BASE_DELAY` / `_MAX_DELAY` (0.25 / 2.0 s)
  - `STORE_ASSISTANT_CAMERA_OPEN_TIMEOUT_SECONDS` / `_READ_TIMEOUT_SECONDS` (5 s each)
  - `STORE_ASSISTANT_CAMERA_MAX_CONSECUTIVE_FAILURES` (default 3)
  - `STORE_ASSISTANT_CAMERA_QUEUE_SIZE` (default 8)
- For RTSP over TCP you can set `OPENCV_FFMPEG_CAPTURE_OPTIONS=rtsp_transport;tcp` in the server environment before starting.
- Run source labels are redacted (`rtsp://<REDACTED>@...`) and classified `LIVE` in the dashboard; synthetic/demo evidence is classified `SIMULATION`.
- Shutdown: closing the source releases the capture and stops the reader thread; interrupted jobs/runs are marked failed on next start (not re-run).

### What is NOT verified here

No real RTSP URL/camera was provided or permitted in this environment. All connection/reconnect/timeout/queue behaviour is verified with mocked OpenCV captures and local synthetic/file sources, **not** against a real camera. To declare a camera LIVE you must run a probe/run against the real endpoint and check the result.

## 2. POS integration

### CSV import (offline)

`POST /api/pos/import` (multipart: `store_id`, `file`) or CLI `import-pos --file <csv> --store-id <id>`. Parser tolerates English/Vietnamese headers, `, ; \t |` delimiters and common number/date formats (see `docs/POS_FORMAT.md`). Naive timestamps without offset are treated as UTC; prefer ISO-8601 with offset for reconciliation.

### POS webhook (near real-time)

See `docs/API.md` section "POS webhook" for the full contract. Summary:

- Endpoint: `POST /webhooks/pos`
- Disabled until `STORE_ASSISTANT_POS_WEBHOOK_SECRET` is configured (returns `503` otherwise).
- Authentication: `X-POS-Signature: sha256=<hex hmac_sha256(secret, raw_body)>`; missing/invalid → `401`.
- Idempotency: optional `Idempotency-Key` header. Same key + same body → cached response with `idempotent_replay: true`; same key + different body → `409`. Transaction IDs are also deduplicated/upserted by content hash (`unchanged` / `updated` / `inserted`).
- Timestamps: ISO-8601 with offset is normalized to UTC; naive timestamps are treated as UTC; future timestamps beyond `STORE_ASSISTANT_POS_CLOCK_TOLERANCE_SECONDS` produce a warning.
- Invalid JSON or a wholly invalid payload returns `422`. Check `errors[]` on partial imports. Oversize payloads return `413`. For SQLite busy (`503` with `Retry-After: 2`), use a bounded retry with the same body and idempotency key.
- Audit: `POST /api/pos/audit` / CLI `audit-pos` correlates checkout-zone visits with completed transactions within `±window_seconds` (default 120 s). Responses include a `verifiability` block:
  - `VERIFIABLE` — checkout zone, camera tracks/events and POS data exist for the store; misses produce `checkout_without_transaction` / `transaction_without_customer` findings.
  - `NOT_VERIFIABLE` — no POS data has been received for the store, or no checkout zone/tracks exist. Findings are annotated with `metadata.verifiability = "NOT_VERIFIABLE"` and remain **observational only**.
- Findings are operational signals for human review. They never establish fraud or criminal conduct.
- Late or out-of-order deliveries are accepted; reconciliation uses transaction timestamps, not arrival order, so run `POST /api/pos/audit` again after late POS data arrives. Duplicate deliveries are safe (content-hash upsert).
- Human review workflow: findings default to `review_status = "pending_review"`. Use `POST /api/findings/{finding_id}/review` with `status` in `pending_review|reviewed|dismissed|escalated`, optional `reviewer`/`note`; each action is appended to `finding_reviews` for an audit trail (`GET /api/findings/{finding_id}/reviews`). Keep unverifiable cases marked `NOT_VERIFIABLE`.

## 3. Telegram

Outbound alerts:

- `STORE_ASSISTANT_TELEGRAM_BOT_TOKEN` (format `<digits>:<token>`)
- `STORE_ASSISTANT_TELEGRAM_CHAT_ID`

Incoming bot webhook (`POST /webhooks/telegram`):

- Set `STORE_ASSISTANT_TELEGRAM_WEBHOOK_SECRET` and send it as `X-Telegram-Bot-Api-Secret-Token`. Without a configured secret the endpoint is disabled (`503`). An absent or incorrect header returns `401`. If a chat ID is configured only that numeric chat can issue commands (`403` otherwise). Limit the membership of that chat.
- Commands: `/status`, `/summary [store_id]`, `/alerts [limit]`, `/ack <alert_id>`, `/zones [store_id]`, `/help`.
- Token/chat id format is validated by readiness, but no test message is sent automatically (`NOT_VERIFIABLE`). To verify, configure real credentials in `.env`, run `validate-config`, then trigger an alert (`POST /api/pos/audit` with `dispatch_alerts=true` or a restricted-zone demo/run) and confirm delivery. Do not commit `.env`.

## 4. Generic outbound webhook

- `STORE_ASSISTANT_WEBHOOK_URL`, `STORE_ASSISTANT_WEBHOOK_SECRET`.
- Sends JSON alert with headers `X-Store-Assistant-Event: alert`, `X-Store-Assistant-Delivery: <alert_id>` and (when a signing credential is set) `X-Store-Assistant-Signature: sha256=<hmac>`. Receiver must verify HMAC over raw body.
- Bounded retries for `408, 425, 429, 500, 502, 503, 504` and transport errors; honors `Retry-After` (seconds/HTTP-date), exponential backoff with jitter, limited attempts. Production requires `https` and a signing credential.
- Only alert metadata is sent; evidence images and videos are not uploaded.

## 5. Minimum requirements for a real store connection

To move from simulated to real operation you need:

1. At least one authorised RTSP/HTTP camera URL reachable from the Windows host, with network/firewall access and a successful `camera-check --probe --allow-live`.
2. Checkout/entrance/restricted zones drawn in the dashboard for that camera (normalized polygons).
3. A real POS feed: either scheduled CSV exports or the POS webhook with a shared HMAC secret; validate with a real (non-synthetic) transaction and confirm reconciliation.
4. Optional Telegram bot token/chat id and/or HTTPS alert webhook with signing credential.
5. `.env` on D:\CF\ai-store-assistant with secrets (never committed), `STORE_ASSISTANT_API_KEY` >= 16 chars, and `STORE_ASSISTANT_ENV=production` only after `validate-config` is valid and a real camera probe succeeds. Production disables the demo endpoint.
