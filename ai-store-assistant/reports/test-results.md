# Test Results — AI Store Assistant

## CP09-G.1 · Kiểm tra Windows ngày 27/12/2026

- **Giai đoạn E** (mã nền `dbc947b`): toàn bộ **188 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** trong 213,92 giây; JUnit ghi 213,803 giây với 188 bài trong 24 tệp. Thư mục `.cache/cp09/check-g1-e-c41e5a4a5704489785b2a2ca8639cc5d/`; `regression.xml` SHA-256 `f97e4369b6aac7708ba786bcc0b6373cf05b51fa1ed4f7ea935eb74b5009c40b`, `regression.txt` SHA-256 `d84cc771bc40bbfb4de987845ca2b47af4983ffbc74c3b13b5553cfc9e384146`. Bộ gồm Windows E2E, YOLO thật, ONNX CPU, kiểm thử logic provider/DirectML, detection, ByteTrack, POS mô phỏng/audit/webhook, evidence SHA-256, analytics, API/dashboard, privacy và rào chắn production-vs-demo. Ngoài pytest đã chạy thật 12 lượt provider xen kẽ (CPU 8 luồng/Intel UHD DirectML) và benchmark ONNX vuông/ngang; kết quả ở [windows-providers-g1.json](cp09/windows-providers-g1.json), [g1-baseline](cp09/g1-baseline/windows.json), [g1-candidate](cp09/g1-candidate/windows.json), [g1-cand-wide](cp09/g1-cand-wide/windows.json).
- **Giai đoạn D** (mã nền `c5905c4`): bộ CP09 đạt **52 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** trong 12,18 giây; JUnit ghi 12,042 giây. Thư mục `.cache/cp09/check-g1-d-6ba48fb3/`; `cp09.xml` SHA-256 `c95df73a37607ee5bbaee43e69455bfa8f50ce31c5c61dff267e0b5fbd22cd1b`, `cp09.txt` SHA-256 `808bdc90fe81d06ab790d58e2e9dfc6a9fa2d9334e47f50628d7637292c8a818`. Ngoài pytest đã chạy thật `training.windows eval02 g1-baseline --retail` và `... g1-candidate --candidate cp09-5e059256317d --retail`; cả hai hoàn tất PT + ONNX + tích hợp, xem [windows.json](cp09/g1-baseline/windows.json) và [windows.json](cp09/g1-candidate/windows.json).
- **Giai đoạn C** (mã nền `b76d0b4`): bộ CP09 đạt **52 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** trong 2,84 giây; JUnit ghi 2,731 giây. Thư mục `.cache/cp09/check-g1-c-618fb6ec/`; `cp09.xml` SHA-256 `6865a81ab1cb230ad6b40af887254eea30ccc63996892ef975fb0233650597d1`, `cp09.txt` SHA-256 `0450149bc62bb5110a83d5e11177f3d4c083209feb5cb9933de69ed0797a7a13`. `collect` đã kiểm tra `gpu-smoke.json`, `metrics.json`, đường cong 19 epoch và SHA-256 từng artifact.
- **Giai đoạn B** (mã nền `df921f4`): bộ CP09 đạt **52 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** trong 2,62 giây; JUnit ghi 2,501 giây. Thư mục `.cache/cp09/check-g1-b-fdf7a938/`; `cp09.xml` SHA-256 `acc515f41e0564c3cac82659a7d1b330a10df1fcf27c51effc9e1375cd5b2666`, `cp09.txt` SHA-256 `8d9e0b97ce60c9172281d9cddd2ffca4b6cda85fb6dc7c9662b49eb030bcc267`. Bằng chứng GPU là `gpu-smoke.json` thật từ worker Kaggle (không phải test mô phỏng).
- **Giai đoạn A** (mã nền `e619070`): bộ CP09 gồm `test_cp09_data.py`, `test_cp09_gpu.py`, `test_cp09_sources.py`, `test_cp09_providers.py` đạt **52 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** trong 18,05 giây; JUnit ghi 17,940 giây. Thư mục `.cache/cp09/check-g1-a-f5402e85/`; `cp09.xml` SHA-256 `fe4474691ad7a3a5e7afdc912b4f3fb9c1c683bbf33b83ae11608fe0aad927e5`, `cp09.txt` SHA-256 `ca09bb702d2dd583969ecb096b7139e8ece9650c8991010b67d83ef38c7d4029`.

## CP09-G · Kiểm tra Windows ngày 27/12/2026

**188 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** trên `ea964ce` trong 198,92 giây. JUnit ghi 198,795 giây, 188 tên duy nhất trong 24 tệp, 136 bài nền và 52 bài CP09. Bộ test gồm kiểm tra lệnh `status` chỉ đọc đúng phiên bản và từ chối mã khác bản cục bộ. Đã chạy `status` thật với phiên bản 1. Bằng chứng trong `.cache/cp09/check-g-ba39c78a1a/`, `regression.xml` SHA-256 `4bd2f5ef942842b41a99c0fe0cbbbe9deb2f82d0b548340207840cebe3863d04`, `regression.txt` SHA-256 `9e37beecae0adff65ea075cd43bb8fafb8ade109809dfae3d28a2636728b504e`.

**187 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** ở `9a38898`. Pytest mất 205,59 giây. JUnit ghi 205,477 giây và 187 tên bài duy nhất thuộc 24 tệp, gồm 136 bài nền và 51 bài CP09. Đã chạy Windows E2E và YOLO thật. Thư mục `.cache/cp09/check-g-056ece5ce5/` có `regression.xml` SHA-256 `ea6312e0c104b07acc387aa9cbd15a4dce41769168862cca8b39ffbb38d42e83` và `regression.txt` SHA-256 `c45b32115a7416b78f04029dafc33de8a6fd04af977b5ae5443035b96b33b76c`.

- `cdd229e` đạt 49/49 bài CP09 trong 9,36 giây tại `.cache/cp09/check-g-41d727fefd/`. Kiểm tra tài khoản thật và quota là các lệnh riêng ngoài pytest.
- `9a38898` đạt 51/51 bài CP09 trong 2,08 giây tại `.cache/cp09/check-g-414bf22d85/`. Hai lượt chạy thật trên [CPU và DirectML](cp09/windows-pipeline-g.json) xác minh thêm pipeline trên camera validation. Các bài kiểm tra CUDA giả lập không thay thế phép tính thật.

## Trước CP09-G · Windows 27/12/2026

**180 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** trong 208,85 giây theo pytest. JUnit ghi 208,721 giây, 180 tên bài duy nhất trong 24 tệp. Trên Windows, Python 3.11.9, pytest 9.2.0. Mã đã kiểm tra tại `1c0d436937b34192965e2bf1a6e302a7adcadc32`. Tổng gồm 136 test nền và 44 test CP09.

| Lượt | PASS | Thời gian pytest | Thư mục trong `.cache/cp09/` |
|---|---:|---:|---|
| Bản trước CP09-E, xác minh từ JUnit và log cũ | 163 | 208,75 s | `check-5f0bf7ee2e59462ab84f2d7fed0ff8e7` |
| CP09-E, nhóm CP09 | 37 | 1,64 s | `check-3cfe8383b2` |
| CP09-F, nhóm CP09 | 40 | 2,53 s | `check-003b3664a6` |
| CP09-H/I, toàn bộ regression | 180 | 208,85 s | `check-277d1d3b91` |

- Đã chạy Windows E2E trên loopback, restart, hai bài YOLO thật, ByteTrack, shared pipeline, analytics, POS audit, evidence và các test đối chiếu số liệu. Không cộng dồn các lượt con. SHA-256 của `regression.xml` là `6acdab47f753fba2fce6474ae5e6216682f59d4713374acab7edd86d2909e425`. SHA-256 của `regression.txt` là `203c222151ff3f89c6bf8d07747aeefc2e8a3867bf04ca1e40ac36e969a3ad2d`.
- Các test Kaggle dùng mock trong bộ nhớ, kiểm tra JSON, dọn biến, che lỗi, backoff, quota, thiết bị CUDA, cấu hình, yêu cầu riêng tư và đầu ra khi bị gián đoạn. Lệnh kiểm tra tài khoản thật dừng vì thiếu tệp đã cấp phép. Chưa có kết quả trên runtime Kaggle hoặc model fine-tuned.
- Bên ngoài pytest đã [kiểm toán nguồn và dữ liệu](cp09/recheck-f9ace4ed87.json), chạy [đánh giá và tích hợp](cp09/README.md) với model baseline, ONNX Runtime CPU và xác minh [suy luận DirectML](cp09/windows-providers.json) bằng trace. Không dùng kết quả test mô phỏng để kết luận về độ chính xác nghiệp vụ thật.

Để chạy lại, dùng một thư mục hoàn toàn mới. Lệnh dưới đây tách dữ liệu, log, cấu hình và thư mục tạm khỏi các lượt cũ.

```powershell
Set-Location -LiteralPath D:\CF\ai-store-assistant
. .\scripts\cp09-env.ps1
$run = Join-Path $PWD ('.cache\cp09\check-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $run | Out-Null
$env:STORE_ASSISTANT_ENV = 'development'
$env:STORE_ASSISTANT_DATA_DIR = Join-Path $run 'data'
$env:STORE_ASSISTANT_LOG_DIR = Join-Path $run 'logs'
$env:STORE_ASSISTANT_CONFIG_DIR = Join-Path $run 'config'
$env:STORE_ASSISTANT_YOLO_DEVICE = 'cpu'
$env:PYTHONPATH = "$cp09\onnx"
$env:TEMP = (New-Item -ItemType Directory -Path "$run\tmp").FullName
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:YOLO_CONFIG_DIR = (New-Item -ItemType Directory -Path "$run\ultralytics").FullName
& $python -m pytest -o addopts= -o "cache_dir=$run\pytest-cache" --basetemp "$run\temp" --junitxml "$run\regression.xml" -v --tb=short | Tee-Object -FilePath "$run\regression.txt"
if ($LASTEXITCODE) { throw 'Regression failed' }
```

## CP08-F · Windows 27/12/2026

**136 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** trong 249,42 giây trên Windows `win32`, Python 3.11.9 và pytest 9.2.0. Đối chiếu từng báo cáo JUnit với số tên test PASS duy nhất trong log. Cả 20 tệp `test_*.py` đều đã chạy. Không sửa bài E2E có sẵn hoặc 82 test nền.

| Lần chạy | PASS | FAIL / lỗi / bỏ qua | Thời gian pytest | Log cục bộ |
|---|---:|---:|---:|---|
| CP08-E hiệu năng, tích hợp, pipeline, evidence, camera | 30 | 0 / 0 / 0 | 59,77 s | `cp08-e.txt` |
| CP08-F Windows E2E độc lập | 1 | 0 / 0 / 0 | 22,74 s | `cp08-f-e2e.txt` |
| CP08-F quyền riêng tư, readiness, API, POS webhook, jobs, camera, alerts, retry | 66 | 0 / 0 / 0 | 100,25 s | `cp08-f-review.txt` |
| Toàn bộ regression | 136 | 0 / 0 / 0 | 249,42 s | `cp08-f-regression.txt` |

Các nhóm chạy riêng cũng nằm trong regression. Tổng số test duy nhất là 136. Mốc 131 trong bản README đang dở gồm 82 test nền và 49 test CP08. Lần xác minh này bổ sung 5 test quyền riêng tư.

| Phần bổ sung so với CP07 | Số test PASS |
|---|---:|
| `test_cp08_readiness.py` | 10 |
| `test_cp08_ops.py` | 5 |
| `test_cp08_jobs.py` | 7 |
| `test_cp08_camera.py` | 11 |
| `test_cp08_pos_webhook.py` | 8 |
| `test_cp08_perf.py` | 7 |
| `test_cp08_windows_e2e.py` | 1 |
| `test_cp08_privacy.py` | 5 |
| **Tổng CP08** | **54** |

### Dữ liệu kiểm chứng

- `test_windows_native_serve_health_demo_shutdown_and_stale_pid_recovery` chạy server thật qua HTTP trên `127.0.0.1`, kiểm tra dashboard, readiness, demo 20 frame, ảnh JPEG và danh sách job. Sau khi dừng đột ngột, tiến trình mới đọc lại được dữ liệu run và evidence trong cùng SQLite. Đây là kiểm tra HTTP và nội dung trang. Chưa tự động hóa thao tác trên trình duyệt.
- `test_real_yolo_model_runs_on_blank_frame` và `test_real_yolo_pipeline_on_sample_video` đều PASS. Video thử nghiệm lặp ảnh mẫu thành ba frame và kiểm tra detection, track cùng evidence. Các bài camera trực tiếp dùng mock.
- Kiểm tra riêng trên loopback ở chế độ production xác nhận quyền API, chặn demo, webhook Telegram chưa cấu hình, giao dịch POS mô phỏng có chữ ký và replay. Xem [báo cáo quyền riêng tư](security-privacy-review.md). Không tính lần kiểm tra riêng này vào 136 test.
- Log và JUnit cùng tên trong `.cache/cp08-20261227-2021/`. SHA-256 của `cp08-f-regression.txt` là `57406054ae392fdc9376de5029c6963cfd1aa4ed92d542fd020f1dee12b876fd`. SHA-256 của `cp08-f-regression.xml` là `eb3757ee40ef079daf034c982887620cdea016301e83d5f71093a93727634507`.
- Các ngưỡng hiệu năng được đánh giá riêng trong [báo cáo CP08-E](benchmark-results.md#cp08-e-windows-verification). Có lần YOLO CPU vượt 50 ms p95 và có lần pipeline mô phỏng dưới 15 FPS.

### Chạy lại toàn bộ test trên Windows

```powershell
. D:\CF\tools\env.ps1
Set-Location -LiteralPath D:\CF\ai-store-assistant
$run = Join-Path $PWD ('.cache\cp08-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $run | Out-Null
$env:STORE_ASSISTANT_ENV = 'development'
$env:STORE_ASSISTANT_DATA_DIR = Join-Path $run 'data'
$env:STORE_ASSISTANT_LOG_DIR = Join-Path $run 'logs'
$env:STORE_ASSISTANT_CONFIG_DIR = Join-Path $run 'config'
$env:STORE_ASSISTANT_YOLO_DEVICE = 'cpu'
.\.venv\Scripts\python.exe -m pytest -o addopts= -o "cache_dir=$run\pytest-cache" --basetemp "$run\temp" --junitxml "$run\regression.xml" -v --tb=short
```

Dùng thư mục trống mới mỗi lần vì pytest quản lý nội dung `--basetemp`. Giữ thông tin xác thực thật ngoài môi trường test. Cần có `models/yolov8n.pt` và `.cache/samples/bus.jpg` để chạy đủ các test YOLO.

## Lịch sử CP06

Ngày 27/12/2026, lệnh `.\.venv\Scripts\python.exe -m pytest -q` đạt **82 passed** ở CP06.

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
