# CP10-D · Camera and POS Integration Readiness

Date: 2026-12-28 (UTC) · Branch `cp10/real-store-readiness` · No real camera, POS device, or external credentials were used. Everything below is either **local/mock E2E** or explicitly **NOT_VERIFIABLE** for real devices.

## 1. Changes implemented in CP10-D

- **Camera ingestion observability/safety** (`store_assistant/ingestion/frame_source.py`):
  - Live timestamps are clamped to be non-decreasing if the host clock steps backward; `timestamp_regressions` counted.
  - Consecutive duplicate live frames detected with a low-cost sampled fingerprint and counted (`duplicate_frames`); frames are **not dropped** by default (configurable/documented behavior unchanged for recorded/synthetic sources).
  - `QueuedFrameSource.stats_dict()` now exposes nested `source_stats` from the decoded source (so `decode_failures`, `reconnect_*`, `duplicate_frames`, `timestamp_regressions` are visible in `run.metrics.ingestion`).
- **Human review states and audit trail** (`store_assistant/domain.py`, `storage/database.py`, `api/app.py`):
  - `audit_findings` gains neutral review fields (`review_status` default `pending_review`, `reviewed_at`, `reviewed_by`, `review_note`) plus `finding_reviews` history table; schema version bumped to 4 with additive migrations for existing DBs.
  - Database/API: `GET /api/findings/{id}`, `POST /api/findings/{id}/review` (`pending_review|reviewed|dismissed|escalated`, validated reviewer/note lengths, 404/422), `GET /api/findings/{id}/reviews`. Every review action appends an immutable history row with timestamp/reviewer/note.
  - Review labels are neutral workflow states; no labels imply theft, fraud or misconduct. `NOT_VERIFIABLE` handling unchanged.
- **Docs updated**: `docs/API.md` (review endpoints, receipt retention), `docs/INTEGRATION.md` (camera stats/timestamp/duplicate notes, late POS re-audit and review workflow).
- **Tests**: new `tests/test_cp10_integration.py` (8 tests) covering the list below.

## 2. Camera readiness matrix

| Requirement | Status (mock/local) | Verification / notes | Real camera |
|---|---|---|---|
| RTSP URL / configuration validation | **PASS** | Existing `validate_camera_uri`: scheme allowlist (`rtsp/rtsps/rtmp/http/https`), host, port range, no control chars, webcam index; rejects `ftp`, empty, bad port, malformed host; credentials accepted in userinfo; API masks credentials. Existing tests + affected suite pass. | `NOT_VERIFIABLE` |
| Authentication failure handling | **PASS** | Mock open failure with credentials in URI: single probe attempt (`reconnect_attempts=0`), returns `ERROR`, credentials absent from result; live open retries bounded by policy and raises sanitized `FrameSourceError`. No credential echo in stats/errors. OpenCV does not expose a structured 401/403 code; auth failures are treated as bounded open failures. | `NOT_VERIFIABLE` (probe result depends on camera/NVR response) |
| Connection timeout | **PASS** | Mock asserts `CAP_PROP_OPEN_TIMEOUT_MSEC` / `CAP_PROP_READ_TIMEOUT_MSEC` passed to `cv2.VideoCapture(..., CAP_FFMPEG, params)` from settings; probe timeout validated (`>0` via API schema/config bounds). | `NOT_VERIFIABLE` (actual timeout behavior depends on backend) |
| Reconnection and backoff | **PASS** | Existing tests: open retry with exponential backoff, bounded attempts, reconnect after decode failure, lost source after max consecutive failures; `run.metrics.ingestion` records reconnect counters. | `NOT_VERIFIABLE` |
| Stream interruption recovery | **PASS** | Mock decode failure followed by reconnect and successful frame; `source_stats` now confirms `decode_failures`/`reconnect_successes` through queued source. | `NOT_VERIFIABLE` |
| Frame timestamp integrity | **PASS** | Live timestamp uses UTC host clock, clamped non-decreasing when clock steps back (`timestamp_regressions` counter); test feeds backward clock and gets `[t1, t1, t2]` with one regression counted; timestamps are timezone-aware; recorded sources derive timestamps from start time + frame index/fps and `POS_MSEC`. | `NOT_VERIFIABLE` (host clock/PTS behavior on real stream) |
| Duplicate frame handling | **PASS (observability)** | Consecutive identical live frames counted in `duplicate_frames` (sampled fingerprint, low cost); test sends `[f, f, other]` and gets count 1; frames still processed (no silent dropping). Real stream duplicate patterns not characterized. | `NOT_VERIFIABLE` |
| One decode per stream | **PASS** | `OpenCVFrameSource` single capture reader; `QueuedFrameSource` single reader thread; test asserts 1 capture created, `cap.read()` called exactly 5 times for 5 processed frames, and release on completion. | `NOT_VERIFIABLE` |
| One inference per processed frame | **PASS** | Counting detector test: 5 processed frames → 5 `detect()` calls; pipeline calls detector once per frame (no multi-pass). | `NOT_VERIFIABLE` |
| Persistent tracking | **PASS (unit/integration)** | Existing ByteTrack tests (ID persistence, occlusion recovery, low-score stage) and pipeline/evidence tests pass; synthetic static detection creates tracks/events/evidence. Real-scene track continuity not measured. | `NOT_VERIFIABLE` |
| Multiple stream isolation | **PASS (data level) / partial architecture** | Concurrent test runs two `SharedPipeline` streams (different store/camera, 7 vs 11 frames) against one SQLite DB: both complete, runs/events filtered by camera, evidence IDs disjoint, no cross-store rows. Architecture is one process/pipeline per stream; there is no single-process multi-camera scheduler (documented; existing design). | `NOT_VERIFIABLE` |
| Memory and file-descriptor cleanup | **PASS** | Existing repeated open/close thread-leak test passes; new test opens/reads/closes a real local AVI 8 times and asserts process handle growth ≤ 6 after warm-up; `close()` releases capture and is idempotent. | `NOT_VERIFIABLE` (long-run resource behavior on live streams) |
| Graceful shutdown | **PASS** | `QueuedFrameSource.close()` signals reader, closes inner, joins bounded; `clean_shutdown` flag and no leaked threads verified; E2E real server shutdown/restart passes; pipeline always calls `source.close()` in `finally`. | `NOT_VERIFIABLE` (RTSP driver teardown) |
| Real camera / RTSP E2E | **NOT_VERIFIABLE** | No authorized camera endpoint, network path, or credentials available; explicit live probe not executed. Do not treat simulation as real-device validation. | `NOT_VERIFIABLE` |

## 3. POS readiness matrix

| Requirement | Status (mock/local) | Verification / notes | Real POS |
|---|---|---|---|
| Webhook signature verification | **PASS** | HMAC-SHA256 over raw body with constant-time compare; `sha256=<64 hex>` required; wrong secret, malformed header, missing header → 401; signature checked before idempotency lookup (known key does not bypass auth). Existing tests pass. | `NOT_VERIFIABLE` (real sender implementation) |
| Authentication | **PASS** | Endpoint disabled `503` unless secret configured; all invalid auth `401`; no secret echoed in responses; production readiness validates secret length. | `NOT_VERIFIABLE` |
| Idempotency | **PASS** | `Idempotency-Key`: same key/same body replays cached response (`idempotent_replay: true`), same key/different body → `409`; receipts persisted with bounded retention (CP10-C pruning). | `NOT_VERIFIABLE` |
| Duplicate transaction handling | **PASS** | In-payload duplicate IDs keep first and report `duplicates[]`; cross-delivery dedupe/upsert by content hash (`inserted`/`updated`/`unchanged`); retry without key is safe. Tests pass. | `NOT_VERIFIABLE` |
| Event ordering | **PASS (contract) / manual re-audit** | New test sends later transaction first then earlier one; both stored with normalized timestamps, replay is no-op, reconciliation uses timestamps and matches (`matched_transactions >= 1`). Arrival order does not corrupt data. Late POS arrival after an audit requires re-running `POST /api/pos/audit` (not automatic). | `NOT_VERIFIABLE` |
| Timestamp / timezone handling | **PASS** | ISO-8601 offsets normalized to UTC; naive timestamps treated as UTC with `naive_timestamp_assumed_utc` warning; future skew beyond tolerance warns with `skew_seconds`; naive/offset/future tests pass. | `NOT_VERIFIABLE` |
| Schema validation | **PASS** | Strict transaction fields, identifier regex, finite numeric checks (booleans/NaN rejected), item limits, currency 3-letter, max 1000 transactions, body size limit 413; partial errors reported while valid transactions import; all-invalid → 422. | `NOT_VERIFIABLE` |
| Retry behavior | **PASS (server side)** | SQLite busy → `503` with `Retry-After: 2`, no partial writes/receipt; retry with same key succeeds once; outbound alert notifiers have bounded retry/backoff (existing tests). Client-side retry policy is operator responsibility, documented. | `NOT_VERIFIABLE` (real POS retry behavior) |
| Invalid payload handling | **PASS** | Invalid JSON → 422; missing store_id/shape errors → 422; non-object entries reported in `errors[]`; oversized body 413; database busy 503. Tests pass. | `NOT_VERIFIABLE` |
| Audit trail | **PASS** | Findings persisted with detected_at/metadata; transaction rule findings and correlation findings linked to run/transaction/evidence; webhook idempotency receipts retained; `finding_reviews` table records every review action (status/reviewer/note/timestamp); structured sanitized logs. | `NOT_VERIFIABLE` (site retention policy) |
| Human review states | **PASS** | Default `pending_review`; `POST /api/findings/{id}/review` supports `reviewed`/`dismissed`/`escalated`; reviewer/note length validation; history endpoint; invalid status/types 422; missing 404. Tested end-to-end with neutral notes. | `NOT_VERIFIABLE` (operator workflow adoption) |
| Observed interaction ≠ verified discrepancy | **PASS (guardrails)** | Verifiability block distinguishes `VERIFIABLE` vs `NOT_VERIFIABLE` with reasons; unverifiable findings annotated; response note explicitly says observational-only and not fraud proof; new test asserts note contains observational/fraud wording; review statuses are neutral. | `NOT_VERIFIABLE` (human policy) |
| Real POS / export / webhook E2E | **NOT_VERIFIABLE** | No real POS system, export file, or webhook sender/credentials available. CSV fixtures and signed synthetic payloads are the only evidence. | `NOT_VERIFIABLE` |

## 4. Mock E2E vs real-device separation

| Evidence class | Result |
|---|---|
| Local/mock E2E (camera capture mocked, synthetic/local video, POS signed webhook + demo) | **PASS** — new CP10-D tests 8/8 passed; affected existing suite 65 passed in 105.66 s (camera, POS webhook, pipeline, database, POS, API, CP10-C hardening, CP10-D) |
| Local file/video decode (real OpenCV codec path) | **PASS** — local AVI decode/read/close cycles, FD growth bounded |
| Real RTSP/NVR camera (auth, timeouts, reconnects, FPS, timestamps) | **NOT_VERIFIABLE** — requires authorized store camera/network |
| Real POS hardware/software export or webhook sender | **NOT_VERIFIABLE** — requires store POS access |
| Store-level accuracy/queue/dwell/POS matching rates | **NOT_VERIFIABLE** — requires authorized store footage + labels + POS data (CP10-E protocol) |

No real-device integration is claimed. Nothing in this checkpoint fabricates successful hardware connectivity.

## 5. Gaps / limitations to carry into pilot plan

1. **No in-process multi-stream orchestrator**: one pipeline/process per stream is the supported isolation model; sizing CPU/GPU per stream is required.
2. **Live timestamps depend on host clock**: monotonic clamp prevents negative deltas but clock drift/NTP accuracy must be verified on the pilot host; NTP recommended.
3. **Duplicate frames are counted, not dropped**: high duplicate rates would inflate processing time; site stream characteristics must be measured.
4. **Late POS events require manual re-audit**: no background reconciliation scheduler; operator procedure needed.
5. **Authentication failure classification is generic**: OpenCV does not provide structured auth codes; alerts/logs report sanitized open failure with bounded retries.
6. **Camera credentials stored in SQLite in plain text** unless host encryption/ACL applied (CP10-C controls).
7. **Review workflow is API/DB only**: dashboard UI does not yet surface review buttons; operators can use API/PowerShell (`Invoke-RestMethod`) or extend dashboard later.

## 6. Checkpoint D result

- Camera and POS mock/local integration readiness verified with new automated tests; safeguards added for timestamp monotonicity, duplicate-frame observability, nested source stats, human review states and review audit trail.
- Production model unchanged; no real hardware, store data or credentials used.
- Real-device and store-accuracy claims remain `NOT_VERIFIABLE` pending authorized pilot hardware/data.
