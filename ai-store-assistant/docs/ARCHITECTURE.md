# Architecture — AI Store Assistant

## 1. Component map

| Layer | Module(s) | Responsibility |
|---|---|---|
| Config | `config.py` | D:-safe defaults, environment variables, `.env` loader (ignored), public settings redaction |
| Domain | `domain.py` | Dataclasses for BBox, Detection, TrackedObject, Zone, Event, VisitorSession, EvidenceRecord, POS, AuditFinding, Alert, PipelineResult, FramePacket |
| Resilience | `resilience.py` | Bounded HTTP retry policy for 429/5xx with `Retry-After` and exponential backoff + jitter |
| Storage | `storage/database.py` | SQLite schema/repository: stores, cameras, zones, runs, tracks, events, evidence, POS, findings, alerts |
| Zones | `zones/geometry.py` | Normalized polygon validation, self-intersection test, point-in-polygon, bbox center membership |
| Ingestion | `ingestion/frame_source.py` | `FrameSource` interface; OpenCV camera/RTSP/video with open/read timeouts, reconnect/backoff, decode-failure recovery and counters; `QueuedFrameSource` bounded drop-oldest queue with latency percentiles; image folder; synthetic; video writer helper |
| Cameras | `cameras.py` | Camera URI validation, credential redaction, readiness items and explicit-permission probe |
| Detection | `detection/base.py`, `detection/yolo.py` | Detector interface; Ultralytics YOLO person adapter (class 0) with result post-processing |
| Tracking | `tracking/byte_track.py` | Kalman filter + ByteTrack-style two-stage IoU association |
| Analytics | `analytics/engine.py`, `analytics/service.py` | Per-frame visits/zone events; aggregated SQLite-backed summaries |
| POS | `pos/parser.py`, `pos/audit.py`, `pos/service.py`, `pos/webhook.py` | CSV parsing/grouping; audit rules; video correlation; verifiability assessment; reconciliation and alert dispatch; authenticated POS webhook with idempotency |
| Evidence | `evidence/manager.py` | JPEG crop/full snapshots, SHA-256, metadata, safe paths, retention cleanup |
| Alerts | `alerts/notifier.py` | Telegram and HMAC-signed webhook notifiers, dispatcher, bounded retry handling |
| Pipeline | `pipeline/shared.py`, `pipeline/jobs.py` | Shared frame pipeline with persistence and failure handling; SQLite-backed background job manager with restart recovery and bounded concurrency/queue |
| Status / Readiness | `statuses.py`, `readiness.py`, `cameras.py` | Canonical status vocabulary (`DEMO/SIMULATION/LIVE/NOT_CONFIGURED/NOT_VERIFIABLE/ERROR`), environment-specific configuration validation, camera URI validation/redaction and explicit probe |
| Logging | `logging_setup.py` | Rotating file handler under `logs/` with credential sanitization filter |
| API | `api/app.py`, `api/schemas.py` | FastAPI endpoints, API key, Telegram webhook, dashboard hosting |
| Dashboard | `dashboard/index.html`, `app.js`, `styles.css` | Vanilla JS dashboard + zone editor canvas |
| Demo/CLI | `demo.py`, `cli.py`, `benchmarks/benchmark.py` | Explicit synthetic demo, CLI commands, performance benchmark |

## 2. Data flow

```text
FrameSource.open() → read() → FramePacket(frame_index, timestamp, frame, fps)
        │
        ▼
detector.detect(frame) → list[Detection]  (class 0 only)
        │
        ▼
ByteTrack.update(detections, frame_rate=fps) → list[TrackedObject]
        │
        ▼
AnalyticsEngine.update(tracks, frame_index, timestamp, width, height) → list[Event]
        │
        ├─ EvidenceManager.save_snapshot(...) for visit_start and checkout/restricted zone_enter
        │     └─ event.metadata["evidence_id"] set before persistence (includes data_mode SIMULATION/LIVE/RECORDED)
        ├─ Alert handling: restricted zone entry, crowd threshold (30s throttle)
        ├─ Database.insert_events(events)
        └─ periodic Database.upsert_run(result) every 50 frames
        │
        ▼
finally: AnalyticsEngine.finalize() → close zones/visits → insert final events
         Database.upsert_tracks(all sessions)
         Database.upsert_run(final metrics incl. ingestion stats + data_mode)
         source.close()
```

Camera ingestion lifecycle (`OpenCVFrameSource` + `QueuedFrameSource`):

- RTSP/HTTP live sources pass `CAP_PROP_OPEN_TIMEOUT_MSEC` / `CAP_PROP_READ_TIMEOUT_MSEC` to the FFmpeg backend when available.
- Open failures retry with bounded exponential backoff; read/decode failures trigger bounded reconnects and are counted (`decode_failures`, `reconnect_attempts/successes/failures`, `consecutive_failures`).
- After `camera_max_consecutive_failures` the source raises a sanitized `FrameSourceError` so the run is marked failed instead of silently ending.
- `QueuedFrameSource` decouples capture from inference with a bounded queue (`camera_queue_size`, default 8), drop-oldest under load, per-frame queue latency percentiles and a clean thread shutdown; queue depth/drops are persisted in `metrics.ingestion`.
- A live connection is only opened by `SharedPipeline.run_camera(..., allow_live=True)` / CLI `run-camera --allow-live` / `POST /api/cameras/{id}/probe {"allow_live": true}`; all other checks are format-only (`NOT_VERIFIABLE`). Credentials in URIs are redacted in logs, API responses, run sources and errors.

Failure semantics:

- Any frame/source/detector/pipeline exception is appended to `result.errors`; status becomes `failed`.
- The `finally` block still finalizes analytics, persists partial tracks/events, closes the source, records metrics and upserts the run as `failed`. Partial work is never discarded.
- Evidence failures do not fail the run; they are recorded in `errors` and processing continues.
- Notifier failures are isolated per channel and never break the pipeline.

## 3. ByteTrack implementation

State per track: Kalman state `[cx, cy, aspect, height, vx, vy, va, vh]`, covariance, score, class, label, hits, age, `time_since_update`.

Per frame:

1. Filter detections by `min_box_area` and `score >= low_thresh`; split into high (`>= track_thresh`) and low.
2. Predict all tracked and lost tracks with the constant-velocity Kalman filter.
3. **First association**: high detections vs (tracked + lost) pool, cost `1 - IoU`, class mismatch cost 1.0; Hungarian assignment (`scipy.optimize.linear_sum_assignment`) with gate `cost <= match_thresh` (default 0.8 → IoU ≥ 0.2).
4. **Second association**: unmatched tracked tracks vs low-score detections with gate `second_match_thresh` (default 0.5 → IoU ≥ 0.5). This keeps tracks alive through detector confidence dips.
5. Unmatched tracked tracks become `lost`; unmatched lost tracks age and are removed after `max_time_lost = int(frame_rate / 30 * track_buffer)` (min 1). Matched lost tracks keep their original ID.
6. Unmatched high detections create new tracks with monotonically increasing IDs.
7. Only tracks updated this frame are returned.

## 4. Customer analytics

`AnalyticsEngine` (per run) owns sessions and zone state:

- New track → `visit_start`; final/expired track → `visit_end` with duration, hits, zones visited.
- Track bbox center is normalized to the frame and tested against camera zones.
- Zone membership changes emit `zone_enter` / `zone_exit`; exits include `dwell_ms`, zone name/type and enter/exit timestamps.
- Sessions not seen longer than `session_timeout_seconds` are finalized at their last-seen timestamp; a returning track resumes the same session (`resumed: true`).
- `finalize()` closes all active zones and visits at each session's last-seen time.

`AnalyticsService.summary()` aggregates SQLite data (optionally scoped by run/camera/time):

- unique visitors/visits, average/total visit seconds;
- peak and time-weighted average occupancy from session intervals;
- zone entries/exits/unique visitors/total and average dwell;
- visits per hour and peak hour;
- POS totals, completed/void/refunded counts, revenue, average ticket;
- checkout conversion using `extract_checkout_visits` + completed POS transactions within `±window_seconds`;
- audit finding counts by severity/rule, open alerts, event truncation flag.

## 5. POS parsing, audit and reconciliation

Parser (`pos/parser.py`):

- Handles one row per item (transaction header fields repeated) or one row per transaction.
- Flexible header aliases (English + common Vietnamese), `, ; \t |` delimiters, UTF-8/BOM/CP1258/Latin-1 decoding.
- Numbers: thousands/decimal comma/dot handling, currency symbols ignored, accounting parentheses = negative.
- Timestamps: ISO-8601, `YYYY-MM-DD HH:MM[:SS]`, `DD/MM/YYYY HH:MM[:SS]`, `YYYY/MM/DD`, `DD-MM-YYYY`, compact `YYYYMMDDHHMMSS`, and split `date` + `time` columns.
- Duplicate detection: repeated transaction-level row without item values, or exact duplicate line item within a transaction; duplicate IDs are reported and omitted from transactions.
- Row errors are collected with row numbers; valid rows still import.

Auditor (`pos/audit.py`):

| Rule | Severity | Trigger |
|---|---|---|
| `receipt_total_mismatch` | high | items total ≠ subtotal (when items exist) or `subtotal - discount + tax ≠ total` |
| `duplicate_transaction` | high | duplicate transaction ID from import |
| `void_or_refund` | medium | status `void` / `refunded` |
| `zero_or_negative_total` | high | non-void transaction with total ≤ 0 and items/subtotal |
| `excessive_discount` | medium/high | discount/subtotal > 0.3 (medium) / > 0.5 (high) |
| `invalid_line_item` | medium/high | qty ≤ 0 / negative price or line total (high), line total ≠ qty × unit price (medium) |
| `missing_payment_method` | low | blank payment method |
| `unknown_transaction_status` | low | status outside `completed/void/refunded/pending` |
| `checkout_without_transaction` | high | checkout-zone track interval has no completed POS transaction within ±window |
| `transaction_without_customer` | low | completed POS transaction has no matching checkout-zone track interval |

Findings use deterministic IDs derived from scope/rule/transaction/track/timestamp, so re-auditing is idempotent. When `PosService.audit_store` re-runs for a run (or store-wide), stale findings for that scope are removed, alerts linked to removed findings are deleted, and alerts for unchanged findings are kept (no re-notification spam). High/critical findings create deterministic alerts and are dispatched to configured notifiers.

Verifiability (`PosService.assess_verifiability`, also returned by `POST /api/pos/audit` and `GET /api/pos/reconciliation`): correlation is `VERIFIABLE` only when POS data exists for the store, a checkout zone exists, camera tracks/events exist and the run completed; otherwise `NOT_VERIFIABLE` with reasons (`no_pos_data`, `no_checkout_zone`, `no_camera_tracks`, `no_events`, `run_incomplete`) and correlation findings are annotated with `metadata.verifiability` / `metadata.verifiability_reasons`. Findings are observational signals for human review, not fraud determinations.

POS webhook (`pos/webhook.py`): validates `X-POS-Signature` HMAC-SHA256 over the raw body (constant-time), enforces body/transaction/item/text/number validation (booleans/NaN rejected), normalizes timestamps to UTC (warns on naive/future timestamps), dedupes/upserts by deterministic `raw_hash` and transaction id, runs transaction-level audit rules, and stores `Idempotency-Key` receipts (`pos_webhook_receipts`) for replay (same body) or `409` (different body). SQLite busy errors map to `503` + `Retry-After: 2`; retries with the same key are safe.

## 6. Evidence Manager

- Stores JPEG snapshots under `data/evidence/<safe_store_id>/<YYYYMMDD>/<evidence_id>.jpg`.
- A track bbox is padded and cropped; without bbox the full frame is stored. Metadata records original frame size, bbox, crop rectangle and JPEG quality.
- SHA-256 is computed over the exact JPEG bytes stored on disk.
- `resolve_path` rejects traversal outside the evidence root (`Path.relative_to`).
- Cleanup deletes files and DB rows older than the retention cutoff and prunes empty directories.
- Pipeline captures at `visit_start` and at `zone_enter` for `checkout`/`restricted` zones, capped by `STORE_ASSISTANT_EVIDENCE_MAX_PER_TRACK` (default 4).

## 7. SQLite schema

Tables: `schema_meta`, `stores`, `cameras`, `zones`, `pipeline_runs`, `visitor_tracks`, `events`, `evidence`, `pos_transactions`, `pos_items`, `audit_findings`, `alerts`.

- WAL journal mode, foreign keys ON, `busy_timeout=5000`, `synchronous=NORMAL`, temp store in memory.
- Connections are short-lived per operation (thread-safe across FastAPI threadpool and background jobs).
- Timestamps stored as UTC ISO-8601 strings; JSON columns for polygons, bbox, metadata, metrics and errors.
- Indexes on store/time for events and evidence, run IDs, tracks, findings, alerts status and POS time.

## 8. Retry policy (429 / 503)

`resilience.request_with_retry`:

- retries only `status in {408, 425, 429, 500, 502, 503, 504}` and transport/timeout errors;
- if `Retry-After` present: parse seconds or HTTP-date; if greater than ceiling (`max_retry_after`, default 60s) stop immediately without waiting; otherwise sleep exactly that value;
- otherwise delay = `min(max_delay, base_delay * 2^(attempt-1))` plus jitter up to 25% ;
- never exceeds `max_retries + 1` attempts;
- returns final response even if retryable (caller treats non-2xx as failure) and preserves attempt counts.

Telegram and webhook notifiers never put tokens/URLs/secrets in error strings; transport exceptions are reported by class name only.

## 9. API, jobs, dashboard

- `create_app(settings, db, pipeline_factory, job_manager, bind_host, bind_port)` supports dependency injection for tests. Startup runs configuration validation for the selected environment (`STORE_ASSISTANT_ENV` = `demo|development|production`); production and non-loopback binds refuse to start with configuration errors.
- Production and non-loopback binds require an API key for `/api/*`. Health stays public with local paths omitted and store counts gated by the configured key. Webhooks require independent secrets. Middleware checks declared content length and sets security headers. API, health and webhook responses are marked private with caching disabled.
- `POST /api/pipeline/run`: validates video path (must resolve inside the project data directory, supported extension), runs synchronously with `wait=true` or submits to `PipelineJobManager` (persistent SQLite job state, bounded concurrency/pending queue, restart recovery).
- Dashboard is static; it loads all panels via fetch, renders a readiness panel with component statuses, environment/mode badges, run/evidence provenance badges (`SIMULATION`/`LIVE`/`RECORDED`), and a canvas zone editor with normalized coordinates.
- The Telegram webhook stays disabled until configured. It checks `X-Telegram-Bot-Api-Secret-Token` and any configured chat ID before running `/status`, `/summary`, `/alerts`, `/ack`, `/zones` or `/help`. A configured bot token enables replies through Telegram.

## 10. Demo and benchmark modes

- `demo.py` explicitly marks `simulation: true` and uses synthetic frames plus a scripted detector; the production pipeline, DB, evidence, alerts, analytics and POS audit run unchanged.
- `benchmarks/benchmark.py` creates a temporary benchmark DB/evidence folder under `data/benchmarks/bench_*`, runs the shared pipeline with frame timing capture, reports percentiles and removes the temp directory. YOLO benchmark performs a warmup inference outside the measured run.

## 11. Design tradeoffs

- **Short-lived SQLite connections** keep FastAPI/background-job thread safety simple; WAL + `synchronous=NORMAL` mitigate Windows commit latency.
- **Event-centric analytics** makes the DB the source of truth and allows re-auditing/reporting from history.
- **Normalized zone polygons** decouple zones from video resolution; checks run per frame on bbox center.
- **Detector interface + injected factories** allow deterministic tests and real YOLO without changing pipeline code.
- **SQLite-backed job manager** persists status/timestamps/errors/results, atomically transitions `queued -> running`, bounds concurrency/pending work, and on restart marks interrupted `running` jobs failed instead of replaying them (avoids duplicate runs); queued jobs resume once.
