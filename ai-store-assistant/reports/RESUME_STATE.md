# RESUME STATE — AI Store Assistant

Cập nhật: 2026-12-27 (UTC), sau CP06. Đọc file này cùng `progress.md`, `blockers.md`, `test-results.md` trước khi tiếp tục.

## Mục tiêu dự án

AI Store Assistant: ingest camera/video → YOLO person detection → ByteTrack → shared pipeline → customer analytics, POS audit, SQLite, evidence manager, FastAPI, dashboard, Telegram/webhook, zone editor, integration tests, benchmark, tài liệu. Chỉ Windows-native, dữ liệu trên `D:\CF`, không C:, không Linux/WSL/Docker.

## Workspace & Git

- Workspace: `D:\CF`
- Project: `D:\CF\ai-store-assistant`
- Git repo root: `D:\CF` (project là thư mục con `ai-store-assistant/`)
- Branch hiện tại: `main` (tracking `origin/main`)
- Remote URL: `https://github.com/shirmtry/CF.git` (public; dùng repo có sẵn, không tạo repo mới)
- Commit đã push gần nhất (verified): `9773b598472265f132fe8dd570ab31f5213d4e12` — `feat(release): add integration tests, benchmark, docs, config examples and SQLite tuning` (CP06)
- CP07: commit báo cáo cuối (file này) — push sau khi commit; xác minh bằng `git rev-parse HEAD origin/main` + GitHub API.
- Các commit đã push & verified: `121b9c1` (CP00), `a0815ce` (CP01), `5ddaffb` (CP02), `5ea91af` (CP03), `e913275` (CP04), `c2b4c21` (CP05), `9773b59` (CP06); remote khởi tạo `b484dcc`.
- Lưu ý: luôn kiểm tra `git status`, `git log --oneline -5`, `git rev-parse HEAD origin/main`; không reset/clean/force push.

## Đã hoàn thành

- CP00: khôi phục, nối remote, báo cáo.
- CP01: Python 3.11.9 tại `D:\CF\tools\python311\tools\python.exe`; `.venv` tại `D:\CF\ai-store-assistant\.venv`; `pip.ini` tại `D:\CF\tools\pip.ini`; `env.ps1`; cache D:; FFmpeg 9.1 tại `D:\CF\tools\ffmpeg` (SHA-256 khớp); `models/yolov8n.pt`; YOLO CPU verify.
- CP02: domain/config/zones geometry/SQLite/resilience.
- CP03: ingestion, YOLO detector, ByteTrack.
- CP04: analytics, POS parser/auditor/service, evidence manager, Telegram/webhook notifiers, shared pipeline.
- CP05: FastAPI + dashboard + zone editor + jobs + CLI + demo.
- CP06: integration tests (82 passed), real YOLO sample-video test, benchmark, docs (`README.md`, `docs/`), config examples, `.env` loader, SQLite tuning (`synchronous=NORMAL`), final reports.

## Đang làm / bước tiếp theo

1. CP06 đã commit (`9773b59`), push và xác minh remote thành công.
2. CP07: commit cập nhật báo cáo cuối (file này + `progress.md` + `resume-recovery-report.md`), push `main`, xác minh `git rev-parse HEAD origin/main` và GitHub API.
3. Kiểm tra `git status` sạch, không có secret/binary lớn trong commit (đã scan: `SECRET_SCAN_CLEAN`, không file tracked > 200KB).
4. Dự án ở trạng thái có thể khôi phục ngay; không còn công việc bắt buộc nào chưa commit.

## Chưa làm / hướng phát triển (không chặn MVP)

- GPU/CUDA inference (hiện CPU-only, YOLOv8n warm p50 ~71 ms, p95 ~89 ms).
- Kết nối camera/RTSP trực tiếp qua API (code ingestion đã hỗ trợ webcam/RTSP; API hiện chạy video file + demo).
- Job queue bền vững qua restart (hiện in-memory).
- Cross-camera tracking, OCR hóa đơn, nhận diện sản phẩm.
- Credentials thật cho POS/camera/Telegram do chủ dự án cấp.

## Test results (cuối)

- Lệnh: `.\.venv\Scripts\python.exe -m pytest -q` trong `D:\CF\ai-store-assistant`.
- Kết quả: **82 passed**, 0 failed, 0 skipped (môi trường hiện tại có weights + ảnh mẫu nên real-YOLO test đã chạy).
- Chi tiết: `reports/test-results.md`.
- Live server check: `/health` ok, `/` 200, `/api/demo/run` completed, `/api/summary` khớp.
- Benchmark: `reports/benchmark-results.md` (synthetic p95 ~1.7 ms PASS; YOLO CPU p95 ~89 ms FAIL mục tiêu 50 ms).

## Blockers (chi tiết trong `blockers.md`)

- CPU-only (`torch 2.16.0+cpu`, `cuda=False`) → YOLO chậm hơn mục tiêu p95 50 ms.
- Không có camera/POS/Telegram thật → chỉ dữ liệu mô phỏng/mock, demo ghi `simulation: true`.
- Mẫu `models/yolov8n.pt` và `.cache/samples/bus.jpg` bị ignore, không nằm trong Git (hướng dẫn tải trong `docs/WINDOWS_SETUP.md`).
- Lỗi AI provider 503/429 phiên trước không có log cục bộ; phiên này hoạt động bình thường. Retry 429/503 cho outbound HTTP đã triển khai + test.

## Dependencies / môi trường

- Python 3.11.9 (`D:\CF\tools\python311`), venv `.venv`, pip 26.3.1, `PIP_CONFIG_FILE=D:\CF\tools\pip.ini`, cache `D:\CF\cache\pip`.
- `ultralytics 8.4.262`, `torch 2.16.0+cpu`, `torchvision 0.29.2`, `opencv-python 5.1.0.95`, `numpy 2.4.6`, `scipy 1.17.1`, `fastapi 0.168.5`, `uvicorn 0.58.0`, `pydantic 2.14.4`, `httpx 0.29.0`, `pytest 9.2.0`.
- FFmpeg 9.1 essentials `D:\CF\tools\ffmpeg\bin\ffmpeg.exe`.
- Shell setup: `. D:\CF\tools\env.ps1` (bắt buộc trước khi chạy Python/pip/test).

## Lệnh chạy nhanh

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m store_assistant demo
.\.venv\Scripts\python.exe -m store_assistant serve --host 127.0.0.1 --port 8000
# Dashboard: http://127.0.0.1:8000/  · Swagger: http://127.0.0.1:8000/docs
```

## Cấu trúc chính

- `store_assistant/`: config, domain, resilience, storage, zones, ingestion, detection, tracking, analytics, pos, evidence, alerts, pipeline, api, dashboard, benchmarks, demo, cli.
- `tests/`: 12 file, 82 test.
- `docs/`: ARCHITECTURE.md, API.md, WINDOWS_SETUP.md, POS_FORMAT.md.
- `config/`: zones.example.json, pos_sample.csv.
- `reports/`: progress.md, blockers.md, test-results.md, benchmark-results.md, environment-report.md, resume-recovery-report.md, RESUME_STATE.md.

## Quy tắc bảo vệ dữ liệu (bắt buộc)

- Chỉ ghi/đọc dữ liệu dự án trong `D:\CF`; đặt `TEMP`/`TMP` về `D:\CF\ai-store-assistant\.cache\tmp` qua `env.ps1`.
- Không đọc/ghi file dự án trên C:, không dùng Python/FFmpeg trên C:.
- Không Linux/WSL/WSL2/Ubuntu/Docker/Linux containers/VM Linux.
- Không `git clean`, không `git reset --hard`, không checkout đè thay đổi chưa commit, không force push, không xóa file chủ dự án.
- Không commit secrets/API keys/tokens; dùng biến môi trường hoặc `.env` (ignored; mẫu ở `.env.example`).
- Không tạo repo thứ hai; dùng `https://github.com/shirmtry/CF`.
- Checkpoint sau mỗi phần: IMPLEMENT → LOCAL TEST → COMMIT → PUSH → VERIFY REMOTE → CONTINUE. Nếu test fail: ghi rõ, commit, push, tiếp tục phần khác.
- Nếu AI provider 429/503 tái diễn: tôn trọng `Retry-After`, backoff có jitter, giới hạn retry, không fan-out agent né rate limit, lưu checkpoint, tiếp tục tác vụ local độc lập.
