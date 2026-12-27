# CP08-F · Bảo mật và quyền riêng tư

Ngày 27/12/2026, kiểm tra trong `D:\CF\ai-store-assistant` trên Windows. Phạm vi gồm cấu hình ứng dụng, quyền truy cập, dữ liệu lưu trữ, nhật ký, Git và luồng HTTP nội bộ. Không kết nối camera, POS ngoài cửa hàng hay Telegram. Kết quả áp dụng cho bản mã và dữ liệu kiểm thử này.

## Kiểm tra Git trước khi công bố

- Dùng `git ls-files -co --exclude-standard --full-name -- :/` để kiểm tra 102 tệp theo dõi và tệp mới trong repo. Kiểm tra tên đường dẫn trong lịch sử các ref cục bộ bằng `git rev-list --objects --all`. Không thấy đường dẫn dữ liệu vận hành, trọng số, ảnh/video, log, bản sao SQLite hay tệp khóa riêng trong phạm vi đó.
- Quét văn bản theo mẫu khóa riêng, token dịch vụ, chuỗi xác thực, thông tin đăng nhập trong URL, trường cấu hình có giá trị và thông tin liên hệ. Các mục cần xem xét thuộc ví dụ tài liệu, chú thích và dữ liệu kiểm thử. Không phát hiện bí mật thật hay bản ghi cửa hàng thật trong nội dung chuẩn bị push. `.env.example` để trống các trường thông tin xác thực. Không đưa nội dung tệp bị ignore vào báo cáo.
- `git check-ignore -v -- <danh sách đường dẫn>` đạt **17/17**. Lần đầu truyền qua stdin báo **FAIL 14/17** do PowerShell đính kèm ký tự `\r` trong tên. Đối chiếu trực tiếp từng đối số xác nhận đủ 17 đường dẫn. Không thay đổi quy tắc để ép kết quả. Ngoại lệ JSON duy nhất ở `reports/` là bộ số liệu benchmark đã kiểm tra.
- Kiểm tra theo mẫu có giới hạn. Phần kiểm tra lịch sử chỉ xét tên tệp, không chứng nhận toàn bộ nội dung từng phiên bản cũ. Git ignore không thay thế phân quyền lưu trữ.

## Kiểm soát đã kiểm chứng

| Phạm vi | Hành vi và bằng chứng |
|---|---|
| API và dashboard | Production yêu cầu khóa API. `/health` bỏ đường dẫn nội bộ và chỉ hiện thống kê khi có quyền API. Phản hồi API, health và webhook dùng `private, no-store`. Dashboard lưu khóa theo phiên trình duyệt. |
| Telegram | Thiếu cấu hình bí mật trả `503`. Header sai hoặc thiếu trả `401`. Khi đặt chat ID, chỉ nhận lệnh từ chat đó, sai chat trả `403` trước khi chạy lệnh. |
| Camera | API chỉ kết nối khi `allow_live` là giá trị JSON `true`. Các kiểu khác trả `422`. Tên nguồn và phản hồi camera che thông tin đăng nhập, bỏ query và fragment. Tất cả thử nghiệm camera dùng nguồn giả lập. |
| Nhật ký và SQLite | Bộ định dạng lọc các mẫu bí mật trong thông báo và traceback của ứng dụng. Lỗi pipeline được lọc trước khi ghi. Test dùng dữ liệu riêng để đối chiếu kết quả trả về với bản ghi SQLite. |
| Video và evidence | Kiểm tra đường dẫn video trước khi phân giải và sau khi phân giải trong thư mục dữ liệu. Ảnh evidence đi qua API với kiểm tra đường dẫn, `nosniff` và cấm cache. |
| POS và retry | Kiểm tra HMAC trên thân yêu cầu, khóa idempotency, giới hạn kích thước, lỗi SQLite bận và retry có giới hạn. Mặc định tối đa ba lần gọi HTTP đi, dừng nếu `Retry-After` vượt 60 giây. |

**Kiểm tra riêng ở chế độ production trên loopback** dùng khóa tạm trong bộ nhớ, SQLite mới và một giao dịch giả lập. Health trả `200` với `stats={}`. Readiness trả `401` khi thiếu khóa và `200` khi có khóa. Demo trả `403`. Telegram chưa cấu hình trả `503` và không gọi lại. Hai lần gửi cùng giao dịch POS có chữ ký trả `200`, lượt sau ghi nhận replay và tổng số giao dịch vẫn bằng 1. Đối soát báo `NOT_VERIFIABLE` khi thiếu camera. Đã dừng tiến trình, `PRAGMA integrity_check` trả `ok`. Không tìm thấy hai khóa tạm ở dạng văn bản trong DB hoặc log thử nghiệm.

Log cục bộ `.cache/cp08-20261227-2021/production-smoke/production-smoke.txt` có SHA-256 `e05b8a7cdad5954ab9868127de1e52c6a31eaf75bab44d79ddb7b530a4cd7067`. Xem thêm [kết quả test](test-results.md) và các bài kiểm tra `test_cp08_privacy.py`, `test_cp08_readiness.py`, `test_cp08_pos_webhook.py`, `test_cp08_jobs.py`, `test_api.py` và `test_resilience.py`.

## Điều kiện vận hành với dữ liệu thật

1. Giữ server trên loopback khi có thể. Nếu triển khai qua mạng, dùng TLS, giới hạn nguồn truy cập và giới hạn kích thước thực tế ở đầu vào HTTP. Middleware chung kiểm tra `Content-Length`. Một khóa API dùng chung cấp quyền cho toàn bộ cửa hàng và tác vụ quản trị. Giới hạn người giữ khóa, thay khóa khi thu hồi quyền và đóng phiên dashboard trên máy dùng chung.
2. Bảo vệ `.env`, SQLite, WAL, backup, video, JPEG, export và log bằng quyền truy cập Windows và lưu trữ được mã hóa. SQLite giữ URI camera đầy đủ để kết nối. Bản sao DB cũng chứa dữ liệu này. Không đặt bí mật trong đường dẫn, tên hay mô tả. Rà soát log thư viện ngoài trước khi chia sẻ.
3. Bản ghi có thể chứa hình người, mốc thời gian, mã nhân viên, chi tiết giao dịch và tín hiệu đối soát. Quy định thời hạn lưu theo từng loại. Mốc 30 ngày chỉ áp dụng khi gọi dọn evidence với cấu hình mặc định. Tệp nguồn và backup cần quy trình riêng. Không chạy dọn dẹp trên dữ liệu có sẵn trong lần xác minh này.
4. Chỉ bật tích hợp khi đã được phép. Telegram có thể gửi số liệu và chi tiết cảnh báo. Webhook đi gửi JSON cảnh báo. Kiểm tra người nhận, thành viên chat và nội dung trước khi bật. Cảnh báo cần con người đối chiếu, không kết luận hành vi gian lận.
