# Theo dõi trở ngại

- CP00 · Quy tắc cấm ổ đĩa C:. Các lệnh PowerShell đặt `TEMP`/`TMP` sang `D:\CF\ai-store-assistant\.cache\tmp` sau khi shell khởi động; công cụ/IDE có thể tự ghi log nội bộ ngoài tầm kiểm soát. Không đọc/ghi file dự án trên C:, không dùng Python/FFmpeg trên C:.
- CP00 · RESOLVED · Remote GitHub đã xác định: `https://github.com/shirmtry/CF` (public), tài khoản `shirmtry` đã đăng nhập. Repository `ai-store-assistant` riêng không tồn tại; dùng repo `CF` hiện có, không tạo repo thứ hai.
- CP00 · Lỗi API 503/429 từ phiên trước: không có log cục bộ để xác minh. Phiên hiện tại đang chạy; không retry lặp, không fan-out. Nếu tái diễn sẽ lưu checkpoint, backoff có jitter, giới hạn retry.
- CP01 · RESOLVED · Python 3.11.9 và FFmpeg 9.1 đã cài riêng trên `D:\CF\tools`; `.venv`, `pip.ini`, cache đã cấu hình trên D:; YOLOv8n CPU inference đã kiểm chứng.
- CP01 · OPEN · CUDA không khả dụng (`torch.cuda.is_available() == False`), inference chạy CPU. Không ảnh hưởng chức năng, ảnh hưởng hiệu năng.
- OPEN · Không có camera, giao dịch POS hay khóa Telegram được cấp. Chỉ dùng dữ liệu mô phỏng và adapter thử nghiệm; không tự tạo API key.
