# RESUME STATE — AI Store Assistant

Cập nhật ngày 27/12/2026. **CP09 BLOCKED** ở bước xác thực Kaggle. **180 PASS, 0 FAIL, 0 bỏ qua** cho Windows. Xem [báo cáo CP09](cp09/README.md), [tiến độ](progress.md), [test](test-results.md), [benchmark](benchmark-results.md), [quyền riêng tư](security-privacy-review.md) và [giới hạn triển khai](blockers.md).

## Tiếp tục CP09 từ đây

1. Kiểm tra Git theo lệnh bên dưới. Khi khôi phục, đầu `main` là `c8794b73e86b9d77522bacb04452849590dc9f1a`. Đã xác minh CP08 `d45820498cb7743a846e87d4f372ef71e55aef37` và CP09-A đến D trong lịch sử GitHub. Hai README có sẵn đã được push tại `0ad9a3b`, tiếp theo là E `73b7157`, F `488df3e` và H/I phần baseline `1c0d436937b34192965e2bf1a6e302a7adcadc32`. Báo cáo J là commit kế tiếp. Không tạo lại repository hay xóa đầu ra cũ.
2. Tại 15:39 UTC ngày 27/12/2026, lệnh `check` vẫn trả `FileNotFoundError` trước API. Chỉ đọc `C:\.kaggle\kaggle.json` để xác thực, không dò tệp hoặc tìm thông tin đăng nhập khác. Khi tệp đã được cung cấp, chạy `& .\scripts\cp09-kaggle.ps1 -Action check` từ thư mục dự án. Không gửi thông tin đăng nhập qua chat. Chưa có quota hoặc GPU đã xác minh. Không suy ra hết hạn mức từ HTTP 401 cũ.
3. Chưa gửi job, không có run ID để `collect`. Theo [hướng dẫn training](../training/README.md), chỉ `submit` một lần khi xác thực hợp lệ và còn đủ thời gian. Yêu cầu GPU T4 trong tối đa 7.200 giây. Worker phải kiểm tra phép tính CUDA trước khi train. Giữ `.cache/cp09/submissions/` và `.cache/cp09/downloads/` nếu kết nối gián đoạn. Nếu job đã được cấp phiên bản, tiếp tục bằng `collect` thay vì gửi thêm job.
4. Dùng `eval02` hoặc `recheck-f9ace4ed87` trong `.cache/cp09/`, hai bản có cùng SHA-256 danh mục. Tập NVIDIA 2024 CC BY 4.0, 384/144/48 ảnh train/val/test, lớp duy nhất person. [Cấu hình](../configs/cp09.json) seed 9027, YOLOv8n, 640 px, batch 8, AdamW, 20 epoch tối đa. Không dùng retail test để chọn model. Không tái sử dụng tên thư mục đầu ra. Bản sao báo cáo trước khi cập nhật nằm trong `.cache/cp09/resume-67ee480962/`.
5. Chưa có `best.pt` hoặc `last.pt`. Chỉ sau khi xác minh đầu ra GPU mới so sánh A/B/C/D cùng điều kiện, kiểm tra Windows và đánh giá lại regression. Các bản baseline mới ở `models/cp09/win-f9a1-square/` và `models/cp09/win-f9a1-wide/`. DirectML được đo riêng trên Intel UHD, không được kích hoạt trong ứng dụng. Model mặc định vẫn là `models/yolov8n.pt` với SHA-256 `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36`. Rollback bằng cách bỏ tùy chọn model thử nghiệm. Chưa phê duyệt thay model.

## Mục tiêu dự án

AI Store Assistant xử lý camera/video qua YOLO person detection, ByteTrack, shared pipeline, customer analytics, POS audit, SQLite, evidence manager, FastAPI, dashboard, Telegram/webhook và zone editor. Chỉ Windows-native, dữ liệu trên `D:\CF`. Ngoại lệ duy nhất trên C là tệp xác thực đã nêu. Không Linux/WSL/Docker.

## Workspace & Git

- Workspace duy nhất `D:\CF\ai-store-assistant`.
- Git repo root: `D:\CF` (project là thư mục con `ai-store-assistant/`)
- Branch hiện tại: `main` (tracking `origin/main`)
- Remote URL: `https://github.com/shirmtry/CF.git` (public; dùng repo có sẵn, không tạo repo mới)
- CP07 `a8ff5c51bfdc806edb42e27931aa13c79681e125` là tổ tiên của commit `004cfb2b679eea6832519d2141f0c3e71760a2ae` đang có khi tiếp tục.
- CP08-E `cd3065f9eb0b7fb6191649dfda70f7daf5d2bb4f` đã push và khớp `refs/heads/main` trên GitHub.
- CP08-F `8b433f9cbbb4b2accedb25419fac3dec3a3e1287` chứa mã đã kiểm thử. `git ls-remote` và GitHub API `commits/main` cùng xác nhận SHA này lúc 13:58 UTC. Commit chứa báo cáo tổng kết nằm sau mốc mã này. Kiểm tra đầu nhánh thực tế bằng lệnh bên dưới.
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

- CP07 ghi nhận kết quả CP06 và đối chiếu remote.
- CP08-A/A2 bổ sung kiểm tra cấu hình, readiness, script PowerShell và backup/restore. CP08-B lưu job trong SQLite và xử lý khởi động lại. CP08-C bổ sung timeout, hàng đợi và quyền truy cập camera. CP08-D bổ sung POS webhook có chữ ký, chống ghi trùng và báo cáo khả năng đối soát.
- CP08-E lưu ba lần đo trong [JSON](cp08-benchmark-20261227.json). CP08-F bổ sung kiểm soát quyền riêng tư, kiểm tra dữ liệu Git, E2E Windows và regression. Các log thô và bản sao ba tệp trước khi tiếp tục nằm trong `.cache/cp08-20261227-2021/`.

## Đối chiếu khi tiếp tục

```powershell
Set-Location -LiteralPath D:\CF\ai-store-assistant
. .\scripts\cp09-env.ps1
$git = "$cp09\mingit\cmd\git.exe"
$env:GIT_CONFIG_NOSYSTEM = '1'
$env:GIT_CONFIG_GLOBAL = "$cp09\no-global.gitconfig"
$env:GIT_TERMINAL_PROMPT = '0'
& $git status --short --branch
& $git log -10 --oneline
& $git rev-parse HEAD origin/main
& $git -c http.sslBackend=schannel ls-remote origin HEAD refs/heads/main
& $git merge-base --is-ancestor 1c0d436937b34192965e2bf1a6e302a7adcadc32 HEAD
```

Đối chiếu SHA local và GitHub trước khi làm tiếp. Không khởi tạo lại. Khi cần chạy test, dùng [hướng dẫn trên Windows](test-results.md) với thư mục tạm mới.

## Chưa làm / hướng phát triển (không chặn MVP)

- Xác minh thông lượng trên video cửa hàng và phần cứng đích. PyTorch hiện chỉ chạy CPU, đã đo riêng ONNX qua DirectML trên Windows.
- API hỗ trợ đăng ký, xem trạng thái và probe một frame khi có quyền. Xử lý liên tục dùng CLI `run-camera --allow-live`. Chưa xác minh nguồn thật.
- Cross-camera tracking, OCR hóa đơn, nhận diện sản phẩm.
- Credentials thật cho POS/camera/Telegram do chủ dự án cấp.

## Kết quả CP08

- Chạy toàn bộ 20 tệp test bằng Python 3.11.9 trong `.venv`. 82 test nền và 54 test CP08 đều PASS trong 249,42 giây. Cả hai test YOLO thật và bài Windows E2E đều chạy.
- E2E Windows khởi động server hai lần trên loopback, kiểm tra demo, ảnh và dữ liệu qua restart. Kiểm tra riêng ở chế độ production xác nhận quyền API, chặn demo, POS giả lập có chữ ký và replay chỉ tạo một bản ghi.
- Hai lần đo lại p95 của pipeline mô phỏng đạt 1,227 và 1,121 ms. YOLOv8n CPU trên khung hình mô phỏng đạt 36,848 và 33,584 ms. Lần ban đầu ở CP08 là 61,328 ms. Chưa đủ cơ sở đảm bảo 50 ms liên tục.

## Blockers (chi tiết trong `blockers.md`)

- `torch 2.16.0+cpu`, `cuda=False`. FPS và p95 giữa các lần đo biến động. Xem [số liệu gốc](benchmark-results.md#cp08-e-windows-verification).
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
- `tests/` có 24 tệp test, 180 bài kiểm thử. `training/` chứa quy trình CP09 độc lập với ứng dụng.
- `docs/` có ARCHITECTURE.md, API.md, WINDOWS_SETUP.md, POS_FORMAT.md, INTEGRATION.md và OPERATIONS.md.
- `config/`: zones.example.json, pos_sample.csv.
- `reports/` có tiến độ, giới hạn, kết quả test, benchmark và JSON, kiểm tra bảo mật, môi trường và thông tin khôi phục.

## Quy tắc bảo vệ dữ liệu (bắt buộc)

- Chỉ ghi/đọc dữ liệu dự án trong `D:\CF`; đặt `TEMP`/`TMP` về `D:\CF\ai-store-assistant\.cache\tmp` qua `env.ps1`.
- Không đọc/ghi file dự án trên C:, không dùng Python/FFmpeg trên C:. Chỉ cho phép đọc đúng tệp xác thực Kaggle nêu trên. Không sao chép hoặc ghi khóa vào bất kỳ tệp nào.
- Không Linux/WSL/WSL2/Ubuntu/Docker/Linux containers/VM Linux.
- Không `git clean`, không `git reset --hard`, không checkout đè thay đổi chưa commit, không force push, không xóa file chủ dự án.
- Không commit secrets/API keys/tokens; dùng biến môi trường hoặc `.env` (ignored; mẫu ở `.env.example`).
- Không tạo repo thứ hai; dùng `https://github.com/shirmtry/CF`.
- Checkpoint sau mỗi phần: IMPLEMENT → LOCAL TEST → COMMIT → PUSH → VERIFY REMOTE → CONTINUE. Nếu test fail: ghi rõ, commit, push, tiếp tục phần khác.
- Nếu AI provider 429/503 tái diễn: tôn trọng `Retry-After`, backoff có jitter, giới hạn retry, không fan-out agent né rate limit, lưu checkpoint, tiếp tục tác vụ local độc lập.
