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
| CP08 | Tổng kết CP08 | `d458204` | PUSHED | Tổ tiên của CP09-D |
| CP09-A | Nguồn công khai và chuẩn bị xác thực | `156e918` | PUSHED | Tổ tiên của CP09-D |
| CP09-B | Kiểm toán dữ liệu và đối chứng CPU | `acfb022` | PUSHED | Tổ tiên của CP09-D |
| CP09-C | Job riêng tư và kiểm tra đầu ra | `a076623` | PUSHED | Tổ tiên của CP09-D |
| CP09-D | ONNX 384×640 và đo lặp | `c8794b7` | PUSHED | Khớp HEAD và `refs/heads/main` lúc tiếp tục |
| CP09-D tài liệu | Đưa hai README có sẵn vào Git, đối chiếu cấu hình đã có | `0ad9a3b` | PUSHED | VERIFIED |
| CP09-E | Sửa đường dẫn, tách xác thực và quota. Thiếu tệp | `73b7157` | PUSHED | VERIFIED |
| CP09-F | Tái lập tập ảnh, đối chiếu nguồn, chặn training nếu thiếu phép tính CUDA | `488df3e` | PUSHED | VERIFIED |
| CP09-G lần đầu | Chưa có tệp tại đường dẫn được cấp phép khi đó | — | — | Lịch sử trước khi tiếp tục |
| CP09-H/I một phần | Đo lại baseline CPU và DirectML, ma trận nhầm lẫn, pipeline, queue, evidence | `1c0d436` | PUSHED | VERIFIED |
| CP09-J | Báo cáo trước khi tiếp tục | `67a417c` | PUSHED | Khớp HEAD, origin/main và GitHub |
| CP09-G | Đọc đúng tệp, xác thực trong tiến trình, kiểm tra quota và chạy phép tính CUDA trước cài đặt | `cdd229e` | PUSHED | VERIFIED |
| CP09-G Windows | Thử nghiệm CPU và DirectML trong SharedPipeline trên cùng 12 frame | `9a38898` | PUSHED | VERIFIED |
| CP09-G báo cáo | Biên nhận job và 187 test | `da8931b` | PUSHED | VERIFIED |
| CP09-G theo dõi | Kiểm tra riêng phiên bản, mã script và bằng chứng GPU. Toàn bộ 188 test đạt | `ea964ce` | PUSHED | VERIFIED |
| CP09-G.1-A | Khôi phục job `COMPLETE`, xác minh nguồn/quota/artifacts; 52/52 test CP09 PASS | `df921f4` | PUSHED | VERIFIED |
| CP09-G.1-B | Xác minh GPU T4, CUDA 13.0, VRAM 14.912 MiB và smoke test `cuda:0` PASS | `b76d0b4` | PUSHED | VERIFIED |
| CP09-G.1-C | Training 19/20 epoch, early stop, `best.pt` epoch 14; lưu provenance JSON có SHA-256 | `c5905c4` | PUSHED | VERIFIED |
| CP09-G.1-D | Đánh giá Windows validation + retail: candidate vượt baseline nhưng giảm nhẹ trên retail; `NOT_APPROVED` | `dbc947b` | PUSHED | VERIFIED |
| CP09-G.1-E | DirectML/CPU 12 lượt, regression 188/188 PASS; candidate `NOT_APPROVED`, production giữ nguyên | `HEAD` | PUSHED | VERIFIED |

## CP09-G.1 · Khôi phục job Kaggle và đánh giá ứng viên (27/12/2026 UTC)

- **Giai đoạn A — PASS.** Trước khi sửa, `HEAD`, `origin/main` và `git ls-remote origin refs/heads/main` cùng `e61907074c30d2015c917a1528968456ea0a9d38`; working tree sạch.
- Job riêng tư `cp09-5e059256317d` phiên bản 1 tồn tại ở runtime `COMPLETE`, `failure_message` trống. Metadata xác nhận private, GPU bật, `NvidiaTeslaT4`; source khớp `kernel_source()` ở HEAD với SHA-256 `82651b2d80cd74b8a130e07fdbcd3d97afb5cebe412f5bbf5b56d22f4f26d577`.
- Quota 108.000 s; đã dùng 601 s; đặt trước 0 s; còn 107.399 s. Biên nhận: intent `15:53:44Z`, accepted `15:53:46Z`. Output trên Kaggle ghi `18:22 UTC`; trừ 601 s phiên GPU ước tính queue khoảng 2 giờ 18 phút (trần 2 giờ 28 phút). Mốc `QUEUED→RUNNING` chính xác `NOT_VERIFIABLE` qua API.
- `collect` xác minh `best.pt` SHA-256 `e084631d06ee62e85ad9daa481d921342fe68fd8422a07b1afc06a08664b56b6`; artifacts nằm ở `models/cp09/cp09-5e059256317d/` (ngoài Git). Không submit job mới, không hủy job, không đổi model production.
- Bộ test CP09 đạt 52/52 PASS trong 18,05 giây tại `.cache/cp09/check-g1-a-f5402e85/`. Xem [báo cáo CP09](cp09/README.md) và [kiểm thử](test-results.md).
- **Giai đoạn B — PASS.** GPU `cuda:0` Tesla T4, CUDA 13.0, `torch 2.11.0+cu130`, 14.912 MiB VRAM (14.807 MiB trống), smoke test ma trận đúng `[[7,10],[15,22]]`, không CPU fallback. GPU utilization `NOT_VERIFIABLE`. Bộ CP09 52/52 PASS.
- **Giai đoạn C — PASS.** Training 19/20 epoch, early stop, best epoch 14, `best.pt` `e084631d…`, `last.pt` `c435d05c…`; `possible_overfit=true` theo luật đường cong; validation GPU candidate mAP50–95 0,7459 so với baseline 0,6538; provenance ở [cp09-5e059256317d.json](cp09/cp09-5e059256317d.json). Bộ CP09 52/52 PASS.
- **Giai đoạn D — PASS (candidate `NOT_APPROVED`).** Windows CPU validation/retail: candidate vượt baseline nhưng thấp hơn validation (−0,0304 mAP50–95); evidence/tích hợp 12 frame đạt cả bốn lượt; bộ CP09 52/52 PASS. Xem [g1-baseline](cp09/g1-baseline/windows.json) và [g1-candidate](cp09/g1-candidate/windows.json).
- **Giai đoạn E — PASS, candidate `NOT_APPROVED`.** 12 lượt provider xen kẽ (CPU 8 luồng / Intel UHD DirectML) xác minh trace; candidate DirectML p95 trung vị 31,795 ms / 35,567 FPS, CPU 41,350 ms / 28,919 FPS; baseline DirectML 36,104 ms / 32,423 FPS, CPU 38,020 ms / 30,099 FPS. Regression **188/188 PASS** trong 213,92 giây. Model production `f59b3d83…` không đổi. [benchmark provider](cp09/windows-providers-g1.json).

## Tiếp tục CP09-G ngày 27/12/2026

Đã khớp tài khoản và kiểm tra quyền đọc notebook cá nhân, quota trước khi gửi là 30 giờ. Kaggle đã nhận job `cp09-5e059256317d` phiên bản 1, riêng tư, GPU T4, tối đa 7.200 giây. Đã đối chiếu mã nguồn từ server. [Báo cáo](cp09/README.md) và [hướng dẫn tiếp tục](RESUME_STATE.md).

## Lịch sử CP09-J trước khi tiếp tục ngày 27/12/2026

Đã xác minh SHA từng lần push với `git ls-remote origin refs/heads/main` và kiểm tra tổ tiên CP08 đến `1c0d436937b34192965e2bf1a6e302a7adcadc32`. Bản tổng kết J nằm sau mốc mã đã test. Khi tiếp tục cần đọc [trạng thái](RESUME_STATE.md) và kiểm tra đầu nhánh mới nhất.

- [180/180 regression PASS](test-results.md). Dựng lại 576 ảnh, 4.310 hộp person. Dữ liệu mô phỏng giới hạn ở phát hiện người. Model sản xuất và logic ứng dụng giữ nguyên.
- [Đã đo lại trên Windows](benchmark-results.md). Có bằng chứng Intel UHD thực thi graph ONNX qua DirectML. Chưa phê duyệt sử dụng trong production.
- Tại mốc CP09-J, xác thực dừng trước API vì thiếu tệp. CP09-G đã giải quyết vấn đề sau khi nhận đường dẫn chính xác.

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
