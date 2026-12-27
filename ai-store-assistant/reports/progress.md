# Progress — AI Store Assistant

Cập nhật: 2026-12-27 (UTC). Remote: `https://github.com/shirmtry/CF.git` (public) · Branch: `main`.

## Tổng quan checkpoint

| Checkpoint | Nội dung | Commit | Push | Remote verified |
|---|---|---|---|---|
| CP00 | Khôi phục workspace, nối remote `shirmtry/CF`, báo cáo recovery | `121b9c1` | PUSHED | VERIFIED (`repos/shirmtry/CF/commits/main`) |
| CP01 | Python 3.11.9 + `.venv` + `pip.ini` + cache trên D:, FFmpeg 9.1 (SHA-256), YOLOv8n CPU verify | `a0815ce` | PUSHED | VERIFIED |
| CP02 | Domain models, SQLite repository, zone geometry, config, retry policy 429/503 | `5ddaffb` | PUSHED | VERIFIED |
| CP03 | Camera/video ingestion, Ultralytics YOLO detector, ByteTrack | `5ea91af` | PUSHED | VERIFIED |
| CP04 | Customer analytics, POS parser/auditor/service, Evidence Manager, alert notifiers, shared pipeline | `e913275` | PUSHED | VERIFIED |
| CP05 | FastAPI, dashboard + zone editor, pipeline jobs, Telegram webhook, CLI, demo mode | `c2b4c21` | PUSHED | VERIFIED |
| CP06 | Integration tests, real YOLO sample-video test, benchmark, docs/config examples, SQLite tuning, final reports | `9773b59` | PUSHED | VERIFIED (`repos/shirmtry/CF/commits/main` = `9773b59`) |
| CP07 | Cập nhật báo cáo với SHA CP06 + xác minh remote lần cuối | (HEAD cuối) | PUSHED | VERIFIED bằng `git rev-parse` + GitHub API |

## CP06 chi tiết

- Mission: Hoàn thiện integration tests, benchmark, tài liệu, cấu hình mẫu, tối ưu SQLite và báo cáo cuối.
- Branch: `main`
- Remote URL: `https://github.com/shirmtry/CF.git`
- Files changed (chính):
  - Code: `store_assistant/config.py` (`.env` loader), `store_assistant/storage/database.py` (`synchronous=NORMAL`, `temp_store=MEMORY`), `store_assistant/pipeline/shared.py` (frame timings p50/p95/max), `store_assistant/api/app.py` + `schemas.py` (demo frames ≥ 20), `store_assistant/demo.py` (restricted zone path + alerts in response), `store_assistant/benchmarks/{__init__,benchmark}.py`.
  - Tests: `tests/test_integration.py` (full API flow, real YOLO sample-video pipeline, benchmark cleanup).
  - Docs/config: `README.md`, `docs/{ARCHITECTURE,API,WINDOWS_SETUP,POS_FORMAT}.md`, `.env.example`, `config/zones.example.json`, `config/pos_sample.csv`, `reports/benchmark-results.md`.
  - Reports: cập nhật `progress.md`, `blockers.md`, `test-results.md`, `RESUME_STATE.md`, `resume-recovery-report.md`.
- Tests passed: **82 passed** (`pytest -q`) — xem `test-results.md`.
- Tests failed: none.
- Live server check: `GET /health` 200 (`status=ok`, `db=True`, YOLO 8.4.262, weights present), `GET /` 200 dashboard, `POST /api/demo/run` completed 40 frames / 1 visitor / 1 finding / 1 alert, `GET /api/summary` khớp dữ liệu.
- Benchmark:
  - Synthetic 120 frames: p50 0.94 ms, p95 1.72 ms (target ≤ 50 ms PASS), wall 30–52 FPS tùy độ trễ commit SQLite.
  - YOLOv8n CPU 10 frames warm: p50 70.9 ms, p95 88.9 ms (target 50 ms FAIL trên CPU-only), ~11 FPS.
- Known issues:
  - CUDA không khả dụng (`torch 2.16.0+cpu`) → YOLO CPU dưới mục tiêu p95 50 ms.
  - Không có camera/RTSP, POS thật, Telegram credentials → adapter và test dùng dữ liệu mô phỏng/mock; demo ghi rõ `simulation: true`.
  - Job manager pipeline lưu trong bộ nhớ, không bền qua restart.
  - `models/yolov8n.pt` và ảnh mẫu `.cache/samples/bus.jpg` không track trong Git (hướng dẫn tải trong `docs/WINDOWS_SETUP.md`).
- Next task: CP07 — cập nhật báo cáo với SHA CP06, commit + push, xác minh remote lần cuối và xác nhận working tree sạch.

## Lịch sử trước CP06 (chi tiết ngắn)

- CP00: phát hiện project chỉ có `.gitattributes`, `.gitignore`, 2 file reports; không có `.git`/mã nguồn/môi trường. Khởi tạo Git tại `D:\CF`, fetch/checkout `origin/main` không reset/force, commit + push báo cáo.
- CP01: cài Python 3.11.9 bằng gói NuGet chính thức vào `D:\CF\tools\python311`, tạo `.venv`, `pip.ini`, `env.ps1`, cache D:, tải FFmpeg 9.1 portable + đối chiếu SHA-256, cài dependencies, tải `yolov8n.pt`, xác minh 4 person trên ảnh mẫu.
- CP02: domain/config/zones/database/resilience + 21 test đầu tiên.
- CP03: ingestion + YOLO adapter (test model thật trên ảnh trắng) + ByteTrack (ID ổn định, occlusion, low-score stage, buffer) + 16 test.
- CP04: analytics engine + service, POS parser/auditor/service, evidence manager, retry-aware Telegram/webhook notifiers, shared pipeline + 68 test tổng cộng.
- CP05: FastAPI đầy đủ, dashboard + zone editor canvas, background jobs, Telegram webhook, CLI, demo + 79 test tổng cộng.
- CP06: hoàn thiện integration/real-YOLO/benchmark/docs + 82 test.
