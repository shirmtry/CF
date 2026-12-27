# RESUME STATE — AI Store Assistant

Cập nhật: 2026-12-27 (UTC). Đọc file này cùng `progress.md`, `blockers.md`, `test-results.md` trước khi tiếp tục.

## Mục tiêu dự án

Xây dựng AI Store Assistant: ingest camera/video, phát hiện người bằng YOLO, theo dõi bằng ByteTrack, pipeline dùng chung, phân tích khách hàng, kiểm toán POS, lưu SQLite, quản lý bằng chứng, FastAPI, dashboard, cảnh báo Telegram/webhook, zone editor, integration tests, benchmark và tài liệu. Chỉ chạy Windows-native, dữ liệu trên D:, không dùng Linux/WSL/Docker, không truy cập C:.

## Workspace & Git

- Workspace: `D:\CF`
- Project: `D:\CF\ai-store-assistant`
- Git repo root: `D:\CF` (project là thư mục con)
- Branch hiện tại: `main`
- Commit hiện tại: (cập nhật sau CP00)
- Commit đã push gần nhất: `b484dcc` — `Initial commit` trên `origin/main`
- Remote URL: `https://github.com/shirmtry/CF.git`
- Push status: CP00 pending
- Remote verification: CP00 pending

## Đã hoàn thành

- Khảo sát workspace, xác nhận không có mã nguồn/môi trường/git cục bộ trước khôi phục.
- Xác định remote public `shirmtry/CF` qua GitHub CLI (tài khoản `shirmtry`).
- Khởi tạo Git tại `D:\CF`, truy vết `origin/main`, giữ nguyên commit remote.
- Tạo báo cáo recovery, progress, blockers, test-results, RESUME_STATE.

## Đang làm

- CP00: commit + push báo cáo khôi phục và xác minh remote.

## Chưa làm

- CP01: Python 3.11 portable trên D:, `.venv`, `pip.ini`, cache, FFmpeg portable.
- CP02+: Toàn bộ mã nguồn theo thứ tự ưu tiên: ingestion, YOLO, ByteTrack, pipeline, analytics, POS audit, SQLite, evidence, FastAPI, dashboard, Telegram/webhook, zone editor, integration tests, benchmark, docs.

## Test results

- Chưa có test ứng dụng. Xem `test-results.md`.

## Blockers

- API 503/429 trước đó không có log cục bộ; phiên hiện tại hoạt động bình thường.
- Chưa có credential camera/POS/Telegram; dùng dữ liệu mô phỏng.
- Chưa có Python/FFmpeg trên D: (đang xử lý CP01).

## Dependencies

- Git for Windows 2.52.0 (đã xác minh), GitHub CLI (đã đăng nhập `shirmtry`).
- Python 3.11 Windows-native trên D: (chưa cài).
- FFmpeg portable trên D: (chưa cài).
- Dự kiến: numpy, opencv-python-headless, scipy, fastapi, uvicorn, pydantic, httpx, pytest; YOLO backend tùy chọn (ultralytics/torch) nếu cài đặt khả thi.

## Lệnh tiếp theo

1. Commit CP00 và push `main`, xác minh remote.
2. Tải Python 3.11.9 Windows-native (nguồn chính thức) vào `D:\CF\tools\python311`.
3. Tạo `.venv`, `D:\CF\tools\pip.ini`, cache trên D:, kiểm tra `sys.executable`, `sys.prefix`, `pip cache dir`.
4. Tải FFmpeg portable vào `D:\CF\tools\ffmpeg`, xác minh SHA-256, `ffmpeg -version`.
5. Bắt đầu CP02.

## Quy tắc bảo vệ dữ liệu

- Chỉ ghi trong `D:\CF`; đặt `TEMP`/`TMP` về `D:\CF\ai-store-assistant\.cache\tmp`.
- Không đọc/ghi file dự án trên C:, không dùng Python/FFmpeg trên C:.
- Không Linux/WSL/Docker/container.
- Không `git clean`, không `git reset --hard`, không force push, không xóa file chủ dự án.
- Không commit secrets; cấu hình nhạy cảm qua biến môi trường/`.env` (đã ignore).
- Không tạo repo thứ hai; dùng `shirmtry/CF`.
- Commit + push sau mỗi checkpoint, kể cả khi test fail (ghi rõ lỗi).
