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
| CP07 | Báo cáo cuối và đối chiếu CP06 | `a8ff5c5` | PUSHED | Tổ tiên của `004cfb2` trên GitHub |
| CP08-A | Cấu hình, readiness và nhật ký | `907e42c` | PUSHED | Trong lịch sử `main` |
| CP08-A2 | Script Windows, backup và restore | `ed11bea` | PUSHED | Trong lịch sử `main` |
| CP08-B | Hàng đợi job SQLite và phục hồi sau restart | `cf7af68` | PUSHED | Trong lịch sử `main` |
| CP08-C | Timeout, kết nối lại camera và hàng đợi frame | `b7acea9` | PUSHED | Trong lịch sử `main` |
| CP08-D | POS webhook, đối soát và trạng thái xác minh | `36ef846` | PUSHED | Trong lịch sử `main` |
| CP08-E | Bộ benchmark CPU, RAM, queue, evidence và độ ổn định | `004cfb2` | PUSHED | `git ls-remote origin refs/heads/main` |
| CP08-E | Xác minh trên Windows và lưu ba báo cáo JSON | `cd3065f` | PUSHED | SHA trùng `refs/heads/main` |
| CP08-F | Bảo mật, quyền riêng tư, Windows E2E, regression và tài liệu API | `8b433f9` | PUSHED | SHA trùng `refs/heads/main` và GitHub API |

## CP08-F xác minh và tổng kết

- Commit mã `8b433f9cbbb4b2accedb25419fac3dec3a3e1287` có cha là `cd3065f9eb0b7fb6191649dfda70f7daf5d2bb4f`. Ngày 27/12/2026 lúc 13:58 UTC, GitHub API `GET /repos/shirmtry/CF/commits/main` trả `200` với đúng hai SHA này. `git ls-remote --symref origin HEAD refs/heads/main` xác nhận nhánh mặc định `main` tại cùng commit.
- [Kiểm tra quyền riêng tư](security-privacy-review.md) bao gồm 102 tệp, 17 đường dẫn cần bỏ qua, giới hạn thông tin ở health, webhook Telegram, quyền mở camera và lọc nhật ký. Đã giữ nguyên bài E2E người dùng có sẵn và thêm 5 test riêng.
- [Regression Windows](test-results.md) đạt **136 PASS, 0 FAIL, 0 bỏ qua** trong 249,42 giây. Bài E2E chạy riêng đạt PASS trong 22,74 giây. Kiểm tra riêng chế độ production trên loopback cũng PASS. Các bài chạy riêng trùng với một phần bộ regression, không cộng dồn.
- Không có dữ liệu thật để xác nhận RTSP, POS bên ngoài, Telegram và webhook đi. Không xác nhận hiệu năng trên GPU. Các giới hạn khác được ghi tại [blockers.md](blockers.md).

## CP08-E kiểm tra lại trên Windows

- Khi tiếp tục, `main` và GitHub cùng trỏ tới `004cfb2b679eea6832519d2141f0c3e71760a2ae`. `git merge-base --is-ancestor` xác nhận CP07 là `a8ff5c51bfdc806edb42e27931aa13c79681e125`.
- Giữ thay đổi `psutil>=5.9` trong `requirements.txt` và đồng bộ `pyproject.toml` với bản khóa `7.2.2`. README và bài E2E có sẵn dành cho CP08-F.
- Hai lần đo mới hoàn thành cả năm phần cục bộ. Xem [kết quả và dữ liệu gốc](benchmark-results.md#cp08-e-windows-verification) để đối chiếu với lần trước. RTSP chưa xác minh.
- `pytest` cho `test_cp08_perf.py`, `test_integration.py`, `test_pipeline.py`, `test_evidence.py` và `test_cp08_camera.py` đạt **30 PASS, 0 FAIL, 0 bỏ qua** trong 59,77 giây. Test YOLO trên video mẫu đã chạy. Log và JUnit nằm ở `.cache/cp08-20261227-2021/cp08-e.{txt,xml}`.

## Lịch sử CP06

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
- CP07 sau đó đã ghi nhận SHA CP06 tại `a8ff5c5`.

## Lịch sử trước CP06 (chi tiết ngắn)

- CP00: phát hiện project chỉ có `.gitattributes`, `.gitignore`, 2 file reports; không có `.git`/mã nguồn/môi trường. Khởi tạo Git tại `D:\CF`, fetch/checkout `origin/main` không reset/force, commit + push báo cáo.
- CP01: cài Python 3.11.9 bằng gói NuGet chính thức vào `D:\CF\tools\python311`, tạo `.venv`, `pip.ini`, `env.ps1`, cache D:, tải FFmpeg 9.1 portable + đối chiếu SHA-256, cài dependencies, tải `yolov8n.pt`, xác minh 4 person trên ảnh mẫu.
- CP02: domain/config/zones/database/resilience + 21 test đầu tiên.
- CP03: ingestion + YOLO adapter (test model thật trên ảnh trắng) + ByteTrack (ID ổn định, occlusion, low-score stage, buffer) + 16 test.
- CP04: analytics engine + service, POS parser/auditor/service, evidence manager, retry-aware Telegram/webhook notifiers, shared pipeline + 68 test tổng cộng.
- CP05: FastAPI đầy đủ, dashboard + zone editor canvas, background jobs, Telegram webhook, CLI, demo + 79 test tổng cộng.
- CP06: hoàn thiện integration/real-YOLO/benchmark/docs + 82 test.
