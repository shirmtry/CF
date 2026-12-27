# Môi trường — Environment Report (CP00 → CP08)

Workspace: `D:\CF`. Project: `D:\CF\ai-store-assistant`. Tất cả môi trường và cache được cài riêng trên ổ `D:`; không sử dụng Python/FFmpeg trên `C:`, không dùng Linux/WSL/Docker.

## CP08 · Xác minh ngày 27/12/2026

- Giữ môi trường sẵn có. `sys.platform` là `win32`, `platform.platform()` trả `Windows-10-10.0.26100-SP0`. Chạy `D:\CF\ai-store-assistant\.venv\Scripts\python.exe` với Python 3.11.9 tại `D:\CF\tools\python311\tools`. Kiểm tra các mục `sys.path` đều thuộc `D:\CF`.
- SQLite 3.45.1, psutil 7.2.2, pytest 9.2.0, httpx 0.29.0, FastAPI 0.168.5, Uvicorn 0.58.0, ultralytics 8.4.262 và torch 2.16.0+cpu. Cả ba báo cáo CP08 có 16 CPU logic, `cuda_available=false`.
- Nạp `D:\CF\tools\env.ps1` rồi tách các thư mục dữ liệu, log, cấu hình tạm và kết quả trong `.cache\cp08-20261227-2021`. Mỗi nhóm pytest dùng thư mục tạm, cache và JUnit riêng. Không cài lại thư viện hay tải model.
- SHA-256 của `models/yolov8n.pt` là `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36`. SHA-256 của `.cache/samples/bus.jpg` là `c02019c4979c191eb739ddd944445ef408dad5679acab6fd520ef9d434bfbc63`. Các tệp vẫn nằm ngoài Git.
- [Kết quả kiểm thử](test-results.md) và [benchmark](benchmark-results.md) ghi riêng số liệu mới với dữ liệu cũ bên dưới.

## CP00 — Khảo sát ban đầu (trước khôi phục)

- `D:\CF\ai-store-assistant` chỉ có `.gitattributes`, `.gitignore`, `reports/blockers.md`, `reports/environment-report.md`.
- Không có `.git`, không có mã nguồn, không có `.venv`.
- Remote xác định qua GitHub CLI (`shirmtry`): `https://github.com/shirmtry/CF` (public, nhánh `main`).
- Không có URL/credentials camera, POS, Telegram.

## CP01 — Môi trường đã cài và xác minh

| Hạng mục | Giá trị đã xác minh |
|---|---|
| Python | `3.11.9` (tags/v3.11.9:de54cf5, Apr 2 2024) 64-bit, Windows-native |
| Python base | `D:\CF\tools\python311\tools\python.exe`, prefix `D:\CF\tools\python311\tools` |
| Nguồn Python | Gói NuGet chính thức của Python Software Foundation: `https://www.nuget.org/api/v2/package/python/3.11.9` |
| SHA-256 gói Python | `9283876D58C017E0E846F95B490DA3BCA0FC0A6EE1134B2870677CFB7EEC3C67` |
| Virtualenv | `D:\CF\ai-store-assistant\.venv\Scripts\python.exe`, prefix `D:\CF\ai-store-assistant\.venv` |
| pip | `26.3.1` (trong `.venv`); `pip cache dir` = `D:\CF\cache\pip` |
| pip config | `PIP_CONFIG_FILE=D:\CF\tools\pip.ini`; cache-dir `D:/CF/cache/pip`, timeout 60, retries 2 |
| Biến môi trường | `D:\CF\tools\env.ps1`: `TEMP/TMP` → project `.cache\tmp`, `HF_HOME`, `TORCH_HOME`, `YOLO_CONFIG_DIR`, `MPLCONFIGDIR`, `XDG_CACHE_HOME`, `PYTHONPYCACHEPREFIX` đều trên `D:\CF\cache` |
| FFmpeg | `9.1-essentials_build-www.gyan.dev`; `D:\CF\tools\ffmpeg\bin\ffmpeg.exe` |
| Nguồn FFmpeg | `https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip` (portable Windows build) |
| SHA-256 FFmpeg | Expected = Actual = `b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd` |
| YOLO backend | `ultralytics 8.4.262`, `torch 2.16.0+cpu`, `torchvision 0.29.2` |
| YOLO weights | `D:\CF\ai-store-assistant\models\yolov8n.pt` (tải từ `ultralytics/assets` v8.3.0) |
| Kiểm chứng YOLO | Ảnh mẫu `bus.jpg`: 6 detection, 4 person (class 0), classes `[0, 5, 11]` |
| Ultralytics settings | `D:\CF\cache\ultralytics\Ultralytics\settings.json`; `runs_dir`, `weights_dir`, `datasets_dir` đều trên `D:` |
| OpenCV / NumPy / SciPy | `opencv-python 5.1.0.95`, `numpy 2.4.6`, `scipy 1.17.1` |
| FastAPI stack | `fastapi 0.168.5`, `uvicorn 0.58.0`, `pydantic 2.14.4`, `httpx 0.29.0`, `python-multipart 0.0.37` |
| Test | `pytest 9.2.0` |
| CUDA / GPU | `torch.cuda.is_available() == False` (CPU-only). Chưa kiểm tra phần cứng NVIDIA. |
| Git | Git for Windows `2.52.0.windows.1`; repo tại `D:\CF\.git`; remote `origin` = `https://github.com/shirmtry/CF.git` |
| GitHub CLI | Đăng nhập `shirmtry` (keyring), scope có `repo` |
| Dữ liệu nhạy cảm | Không có token/secret trong repo; chỉ dùng biến môi trường/`.env` (ignored) |

## Ghi chú giới hạn

- Quy tắc cấm ổ `C:` được áp dụng cho dữ liệu dự án: không đọc/ghi file dự án, không dùng Python/FFmpeg trên `C:`. PowerShell/Git/GitHub CLI là công cụ hệ thống được phép; tiến trình công cụ có thể tự ghi log/cache nội bộ ngoài tầm kiểm soát.
- `requirements.lock.txt` ghi lại phiên bản chính xác đã cài trong `.venv`.

## CP06 — Kiểm chứng cuối

- `pytest -q`: **82 passed** (gồm test YOLO thật trên video mẫu 3 frame và full API flow).
- Server thực tế `python -m store_assistant serve --host 127.0.0.1 --port 8017`: `GET /health` → `status=ok`, `db=True`, `yolo=8.4.262`, `weights=True`; `GET /` → 200 dashboard có zone editor; `POST /api/demo/run` → completed 40 frames / 1 visitor / 1 finding / 1 alert; `GET /api/summary` khớp.
- Benchmark: synthetic 120 frames p95 xử lý/frame 1.72 ms (PASS mục tiêu ≤ 50 ms); YOLO CPU 10 frames warm p50 70.9 ms / p95 88.9 ms (FAIL mục tiêu 50 ms do CPU-only). Chi tiết `reports/benchmark-results.md`.
- SQLite dùng WAL + `synchronous=NORMAL` để giảm độ trễ commit trên `D:`. Tất cả dữ liệu benchmark tạm được tạo/xóa trong `data/benchmarks`.
