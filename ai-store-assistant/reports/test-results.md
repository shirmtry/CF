# Test Results — AI Store Assistant

Ngày chạy cuối: 2026-12-27 (UTC) · Lệnh: `.\.venv\Scripts\python.exe -m pytest -q` · Kết quả: **82 passed** (0 failed, 0 skipped trong môi trường hiện tại).

## Tổng hợp theo file

| File test | Số test | Nội dung chính | Kết quả |
|---|---:|---|---|
| `tests/test_domain_config_zones.py` | 8 | BBox/IoU/clip, datetime, polygon validation (self-intersect, area, bounds), zone type, Settings che secrets, domain serialization | PASS |
| `tests/test_resilience.py` | 8 | Retry-After seconds/HTTP-date, backoff+jitter, 503→200, 429→200, Retry-After vượt ceiling, bounded exhaustion, non-retryable 400, transport error | PASS |
| `tests/test_database.py` | 5 | Schema init, stores/cameras/zones CRUD, runs/tracks/events filters, POS upsert + items replace, findings/evidence/alerts ack | PASS |
| `tests/test_ingestion_detection_tracking.py` | 16 | Synthetic source, AVI video round-trip, max frames, image folder; YOLO adapter parse/fake model/missing weights/real model blank frame; ByteTrack ID stability, 2 tracks, occlusion recovery, low-score second stage, low-only ignored, buffer expiry, tiny box, reset, Kalman stability | PASS |
| `tests/test_analytics.py` | 4 | Zone enter/exit/dwell, timeout + resume, multi-track timeout, AnalyticsService summary (occupancy, zone stats, POS, conversion, findings, alerts) | PASS |
| `tests/test_pos.py` | 10 | Number formats, multi-item/duplicate parsing, transaction-level duplicates, row/header errors, semicolon/date-time/status, all transaction audit rules, duplicate deterministic IDs, checkout visit extraction, correlation rules (match/unmatched/void/bridge), PosService import/audit reconciliation | PASS |
| `tests/test_evidence.py` | 3 | Crop/full snapshot + JPEG decode + SHA-256 + metadata, traversal rejection/invalid frame, retention cleanup | PASS |
| `tests/test_alerts.py` | 8 | Alert text, disabled/repr redaction, Telegram payload, 429 Retry-After + 503 backoff, exhausted retries + API error + no token leak, transport error sanitized, webhook HMAC signature + retry, dispatcher isolation + settings factory | PASS |
| `tests/test_pipeline.py` | 6 | Synthetic end-to-end pipeline (zones/events/evidence/DB), restricted alert + dispatcher, crowd threshold throttle, failure persists partial run, auto POS audit + reconciliation, `run_video` | PASS |
| `tests/test_api.py` | 9 | Health/dashboard/assets, zones CRUD + validation, POS import/audit endpoints, pipeline run (sync + background job) + evidence image + findings/alerts ack, path validation, demo simulation (POS + no-POS/restricted), API key protection, Telegram webhook secret/commands, direct Telegram handler | PASS |
| `tests/test_cli.py` | 2 | CLI `init-db` + `demo`, `import-pos` + `audit-pos` + `cleanup-evidence` | PASS |
| `tests/test_integration.py` | 3 | Full API flow (zones → video pipeline → auto audit → POS import → re-audit reconciliation → conversion 1.0 → evidence), real YOLOv8n CPU pipeline on 3-frame sample video (detections ≥ 3, tracks ≥ 1, evidence ≥ 1), benchmark run + temp cleanup | PASS |

Tổng theo `pytest --collect-only -q`: 8+4+9+2+5+8+3+16+3+6+10+8 = **82 tests**, khớp kết quả `pytest -q` (`82 passed`).

## Kiểm tra môi trường & runtime

| Kiểm tra | Kết quả |
|---|---|
| Python 3.11.9 + venv paths | PASS — `sys.executable`/`sys.prefix` nằm trong `D:\CF` |
| pip config/cache | PASS — `PIP_CONFIG_FILE=D:\CF\tools\pip.ini`, cache `D:\CF\cache\pip` |
| FFmpeg 9.1 SHA-256 | PASS — khớp `b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd` |
| YOLOv8n ảnh mẫu `bus.jpg` | PASS — 6 detection, 4 person (class 0) |
| Real YOLO sample video test | PASS — `test_real_yolo_pipeline_on_sample_video` |
| Live FastAPI server (127.0.0.1:8017) | PASS — `/health` 200 `status=ok`, `db=True`, YOLO 8.4.262 weights present; `/` 200 có `zoneCanvas`; `/api/demo/run` completed 40 frames/1 visitor/1 finding/1 alert; `/api/summary` khớp |
| Synthetic benchmark 120 frames | PASS — p50 0.94 ms, p95 1.72 ms ≤ 50 ms; wall 30–52 FPS tùy commit latency |
| YOLO CPU benchmark 10 frames warm | p50 70.9 ms, p95 88.9 ms → FAIL mục tiêu 50 ms trên CPU-only (ghi nhận, không che giấu) |

## Lỗi đã gặp và đã sửa trong quá trình phát triển

- ByteTrack/frame timing không phải vấn đề; test ban đầu sai do truyền 3 detection/frame thay vì 1 → đã sửa test.
- Crowd alert lặp lại do dùng `utcnow()` khi frame không có event thay vì timestamp frame → đã truyền `frame_timestamp` vào `_handle_alerts` và thêm test throttle.
- POS import finding trùng với audit finding → thiết kế lại reconciliation (deterministic IDs, xóa stale findings/alerts, giữ alert nếu finding không đổi).
- Stale alert sau khi POS import khớp giao dịch → `PosService.audit_store` xóa finding/alert cũ cho run; có test hồi quy API flow.
- Benchmark synthetic paths cho ít frame tạo nhiều track do bước nhảy quá lớn → cố định walking path 40 frame cho benchmark, test pass.
- SQLite commit chậm trên D: → WAL + `synchronous=NORMAL`, giảm wall time đáng kể.

## Ghi chú

- Không có test FAIL bị bỏ qua. Test real YOLO tự `skip` nếu thiếu weights/ảnh mẫu (trong môi trường này có đủ nên đã chạy và PASS).
- Không có dữ liệu camera/POS/Telegram thật; các test dùng mock/fixture và synthetic video/ảnh mẫu.
