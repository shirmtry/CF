# Theo dõi trở ngại — Blockers

Cập nhật: 2026-12-27 (UTC).

## Đã xử lý (RESOLVED)

- **CP00 · Ổ C:/công cụ** — Đã xác định và tuân thủ: toàn bộ dữ liệu, Python, FFmpeg, cache, temp cho tiến trình con nằm trên `D:\CF` (đặt qua `D:\CF\tools\env.ps1`). PowerShell/Git/GitHub CLI là công cụ hệ thống được phép; không đọc/ghi file dự án, không dùng Python/FFmpeg trên C:. Lưu ý: tiến trình công cụ/IDE có thể tự ghi log nội bộ ngoài tầm kiểm soát của dự án.
- **CP00 · Remote GitHub** — Đã xác định `https://github.com/shirmtry/CF` (public, nhánh `main`, tài khoản `shirmtry` đã đăng nhập). Dùng repo hiện có, không tạo repo thứ hai. Tất cả checkpoint CP00–CP05 đã push và xác minh bằng GitHub API.
- **CP01 · Python/FFmpeg trên D:** — Đã cài Python 3.11.9 (NuGet chính thức) tại `D:\CF\tools\python311`, `.venv`, `pip.ini`, cache D:; FFmpeg 9.1 essentials tại `D:\CF\tools\ffmpeg` với SHA-256 khớp; YOLOv8n CPU inference đã kiểm chứng.
- **CP00/CP06 · Xử lý HTTP 429/503** — Đã triển khai `store_assistant/resilience.py`: retry có giới hạn, tôn trọng `Retry-After` (seconds/HTTP-date), exponential backoff + jitter, dừng nếu `Retry-After` vượt ngưỡng, không vòng lặp vô hạn; áp dụng cho Telegram/webhook và có test mock 429/503. Không tạo API key, không fan-out agent, không retry cùng prompt lớn.
- **CP00 · Lỗi AI provider 503/429 phiên trước** — Không có log cục bộ để xác minh; phiên khôi phục hiện tại hoạt động bình thường và không gặp lỗi provider. Không tuyên bố đã khắc phục provider; chỉ ghi nhận phiên hiện tại tiếp tục được và có cơ chế checkpoint (`RESUME_STATE.md`).

## Đang mở (OPEN)

- **CPU-only inference** — `torch 2.16.0+cpu`, `torch.cuda.is_available() == False`. YOLOv8n CPU đạt p50 ~70.9 ms/frame, p95 ~88.9 ms (10 frame warm, 640×360) → dưới mục tiêu p95 ≤ 50 ms. Chưa kiểm tra GPU phần cứng; không có tuyên bố CUDA. Khuyến nghị GPU/CUDA, model nhỏ hơn/lượng tử hóa hoặc sampling frame cho triển khai nhiều camera.
- **Không có dữ liệu thật** — Chưa được cấp camera/RTSP stream, file POS thật hay Telegram bot token/chat ID. Adapter đã sẵn sàng; kiểm thử dùng dữ liệu mô phỏng/mock. Demo đánh dấu rõ `simulation: true`.
- **Job manager trong bộ nhớ** — `PipelineJobManager` không bền qua restart server; phù hợp MVP single-process.
- **Mẫu YOLO không track trong Git** — `models/yolov8n.pt` và `.cache/samples/bus.jpg` bị ignore để tránh binary/ảnh trong repo; test real YOLO tự skip nếu thiếu, hướng dẫn tải nằm trong `docs/WINDOWS_SETUP.md`.
- **Thời gian commit SQLite trên D:** — Dao động (một số lần commit ~70–200 ms), làm wall-clock FPS synthetic dao động 30–52 FPS dù thời gian xử lý/frame p95 chỉ 1–2 ms. Đã giảm bằng WAL + `synchronous=NORMAL`; không ảnh hưởng độ đúng dữ liệu.

## Không còn là blocker

- Không có test FAIL tại thời điểm kết thúc: 82/82 test pass.
- GitHub auth hoạt động; push thành công.
