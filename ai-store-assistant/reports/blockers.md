# Theo dõi trở ngại — Blockers

Cập nhật: 2026-12-27 (UTC).

## Đã xử lý (RESOLVED)

- **CP09-G · Phiên GPU**. Job riêng tư `cp09-5e059256317d` phiên bản 1 đã `COMPLETE` (không lỗi, không hủy). Quota đã dùng 601 s, còn 107.399 s. `collect` xác minh `gpu-smoke.json`, `metrics.json`, `best.pt` SHA-256 `e084631d06ee62e85ad9daa481d921342fe68fd8422a07b1afc06a08664b56b6`. Mốc `QUEUED→RUNNING` chính xác `NOT_VERIFIABLE`; thời gian chờ ước tính khoảng 2 giờ 18 phút. Không gửi lại job. [Báo cáo CP09](cp09/README.md).

- **CP09-G · Xác thực Kaggle**. Tệp được chỉ định đã qua kiểm tra PowerShell và JSON. SDK xác nhận đúng tài khoản, đọc được notebook cá nhân và quota. Lúc gửi, tài khoản còn 30 giờ GPU. Kaggle xác nhận job riêng tư, mã nguồn khớp với mã cục bộ. [Thông tin phiên](cp09/README.md).

- **CP08-B · Job qua restart**. SQLite lưu job và kết quả. Job đang chạy khi tiến trình bị dừng được đánh dấu thất bại, job còn chờ được nhận lại một lần. Bảy test job đã PASS. Vận hành một tiến trình quản lý hàng đợi trên mỗi DB.
- **CP08-E/F · Kiểm thử Windows**. Đã chạy hai lần benchmark mới, 30 test liên quan CP08-E, E2E độc lập, 66 test liên quan quyền riêng tư và toàn bộ 136 test. Đã kiểm tra lại các đường dẫn ignore bằng đối số trực tiếp sau khi gặp lỗi xuống dòng ở stdin của PowerShell.
- **CP00 · Ổ C:/công cụ** — Đã xác định và tuân thủ: toàn bộ dữ liệu, Python, FFmpeg, cache, temp cho tiến trình con nằm trên `D:\CF` (đặt qua `D:\CF\tools\env.ps1`). PowerShell/Git/GitHub CLI là công cụ hệ thống được phép; không đọc/ghi file dự án, không dùng Python/FFmpeg trên C:. Lưu ý: tiến trình công cụ/IDE có thể tự ghi log nội bộ ngoài tầm kiểm soát của dự án.
- **CP00 · Remote GitHub** — Đã xác định `https://github.com/shirmtry/CF` (public, nhánh `main`, tài khoản `shirmtry` đã đăng nhập). Dùng repo hiện có, không tạo repo thứ hai. Tất cả checkpoint CP00–CP05 đã push và xác minh bằng GitHub API.
- **CP01 · Python/FFmpeg trên D:** — Đã cài Python 3.11.9 (NuGet chính thức) tại `D:\CF\tools\python311`, `.venv`, `pip.ini`, cache D:; FFmpeg 9.1 essentials tại `D:\CF\tools\ffmpeg` với SHA-256 khớp; YOLOv8n CPU inference đã kiểm chứng.
- **CP00/CP06 · Xử lý HTTP 429/503** — Đã triển khai `store_assistant/resilience.py`: retry có giới hạn, tôn trọng `Retry-After` (seconds/HTTP-date), exponential backoff + jitter, dừng nếu `Retry-After` vượt ngưỡng, không vòng lặp vô hạn; áp dụng cho Telegram/webhook và có test mock 429/503. Không tạo API key, không fan-out agent, không retry cùng prompt lớn.
- **CP00 · Lỗi AI provider 503/429 phiên trước** — Không có log cục bộ để xác minh; phiên khôi phục hiện tại hoạt động bình thường và không gặp lỗi provider. Không tuyên bố đã khắc phục provider; chỉ ghi nhận phiên hiện tại tiếp tục được và có cơ chế checkpoint (`RESUME_STATE.md`).

## Đang mở (OPEN)

- **CP09-G.1 · Ứng viên `NOT_APPROVED`**. Ứng viên `cp09-5e059256317d` vượt baseline trên validation và retail test mô phỏng (retail mAP50–95 0,7155 so với 0,6698) và chạy được ONNX CPU/DirectML; regression 188/188 PASS. Chưa đủ bằng chứng để thay production: dữ liệu mô phỏng một lớp người, giảm nhẹ validation→retail (−0,0304 mAP50–95), cờ `possible_overfit=true`, chưa có dữ liệu cửa hàng thật, chưa rà soát giấy phép AGPL-3.0, đo DirectML/CPU biến động trên 144 ảnh. GPU utilization và hiệu năng cửa hàng thật `NOT_VERIFIABLE`. Model production `models/yolov8n.pt` (SHA-256 `f59b3d83…`) không đổi.
- **CP09-H/I**. [Pipeline mô phỏng Windows](cp09/windows-pipeline-g.json) đã chạy trên CPU và Intel UHD qua DirectML với baseline. Cần xác minh checkpoint và đánh giá ứng viên trước khi cân nhắc sử dụng. Chưa xác minh hiệu năng tại cửa hàng và điều kiện sử dụng model khi phân phối.
- **Phạm vi dữ liệu**. 576 ảnh mô phỏng với đúng một lớp người, train không có ảnh nền. Dữ liệu không chứng minh độ chính xác cho nghiệp vụ cửa hàng. Chưa dùng dữ liệu khách hàng. Tập retail test được giữ riêng khỏi training và lựa chọn tham số.

- **Hiệu năng CPU chưa ổn định**. `torch.cuda.is_available() == False`. Sau lần CP06 đo 10 frame (p95 88,9 ms), ba lần CP08 đo 60 frame lần lượt đạt p95 61,328 / 36,848 / 33,584 ms. Lần CP08 đầu **FAIL** mốc 50 ms. Hai lần sau dưới ngưỡng trên dữ liệu mô phỏng. Chưa đo tải video cửa hàng hay nhiều camera. Xem [benchmark](benchmark-results.md#cp08-e-windows-verification).
- **Không có dữ liệu thật** — Chưa được cấp camera/RTSP stream, file POS thật hay Telegram bot token/chat ID. Adapter đã sẵn sàng; kiểm thử dùng dữ liệu mô phỏng/mock. Demo đánh dấu rõ `simulation: true`.
- **Bảo vệ tại nơi triển khai**. SQLite và backup chứa URI camera đầy đủ. Phân quyền Windows, mã hóa lưu trữ, TLS, giới hạn kích thước luồng HTTP và quy trình lưu/xóa dữ liệu cần được xác minh tại cửa hàng. Xem [đánh giá quyền riêng tư](security-privacy-review.md).
- **Mẫu YOLO không track trong Git** — `models/yolov8n.pt` và `.cache/samples/bus.jpg` bị ignore để tránh binary/ảnh trong repo; test real YOLO tự skip nếu thiếu, hướng dẫn tải nằm trong `docs/WINDOWS_SETUP.md`.
- **Thông lượng và lưu evidence**. Lần đo lại thứ nhất đạt 12,49 FPS mô phỏng, **FAIL** mốc 15 FPS. Lần tiếp theo đạt 40,22 FPS. p95 ghi JPEG và metadata SQLite là 485,808 và 491,999 ms. Các con số này gồm chi phí ngoài thời gian xử lý từng frame.

## Không còn là blocker

- CP09 đã xác minh 16 tệp NVIDIA tại revision khóa, tái lập từng ảnh và nhãn, sửa phiên bản phụ thuộc không tồn tại trên PyPI và chạy [180/180 test Windows](test-results.md). Các vấn đề xác thực bên trên vẫn mở.
- Regression CP08-F đạt [136/136](test-results.md), gồm toàn bộ 82 test nền.
- GitHub xác nhận commit CP08-E `cd3065f` và mã CP08-F `8b433f9` sau từng lần push.
