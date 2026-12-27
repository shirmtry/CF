# CP09 · Đánh giá YOLO và chuẩn bị huấn luyện trên Kaggle

Ngày 27/12/2026 · **BLOCKED** · Giữ nguyên YOLOv8n production.

Phiên tiếp tục không tìm thấy tệp được phép `C:\.kaggle\kaggle.json`. Chưa gọi API bằng tệp này. HTTP 401 thuộc lần kiểm tra **trước** CP09-E. Chưa gửi job, chưa tải dữ liệu lên Kaggle và chưa huấn luyện model mới. Số liệu dưới đây là kết quả YOLOv8n gốc trên Windows CPU với dữ liệu mô phỏng công khai. [Hướng dẫn chạy lại và tiếp tục](../../training/README.md) · [Cấu hình](../../configs/cp09.json) · [Nguồn và SHA-256](../../configs/cp09-sources.json).

## Trạng thái kiểm chứng

| Nội dung | Kết quả ngày 27/12/2026 |
|---|---|
| Khôi phục CP08 | `D:\CF`, `main` sạch, origin `shirmtry/CF`. HEAD, origin/main, GitHub API và `ls-remote` cùng trả `d45820498cb7743a846e87d4f372ef71e55aef37` trước khi sửa |
| Khôi phục CP09-D | `main`, `origin/main` và `git ls-remote` trùng `c8794b73e86b9d77522bacb04452849590dc9f1a`. Đã xác minh các tổ tiên CP08, CP09-A/B/C. Hai README CP09 chưa được Git theo dõi ở D. Cả hai tệp cấu hình đã được theo dõi |
| Xác thực Kaggle | `BLOCKED`. CLI 2.2.6 chạy được trong môi trường D, kagglesdk 0.1.40. Thiếu tệp được cấp phép. Không dùng lại biến có sẵn hay thử đường dẫn khác. Không có mã HTTP mới |
| Kaggle GPU | `NOT_VERIFIABLE`. Chưa xác nhận quyền tài khoản, GPU, VRAM, thời lượng phiên hay quota. T4 và 7.200 giây chỉ là yêu cầu của script |
| Training | `BLOCKED`. Chưa có run ID Kaggle, loss, log epoch, đánh giá overfit, metrics ứng viên, `best.pt`, `last.pt` hay SHA-256 ứng viên |
| Kaggle GPU inference | `NOT_VERIFIABLE` cho cả hai model. Chưa có so sánh CPU trước và sau fine-tune |
| Windows GPU | `NOT_VERIFIABLE`. Máy báo Intel UHD Graphics, torch 2.16.0+cpu, CUDA false |
| Windows CPU | Đã đo baseline và hai bản xuất ONNX. Cả ba chạy qua pipeline, xem bên dưới |
| Regression trước CP09-E | 163/163 PASS trong 208,75 giây. 136 test trước CP09, 27 test CP09. Đã đối chiếu log và JUnit `.cache/cp09/check-5f0bf7ee2e59462ab84f2d7fed0ff8e7/regression.*`. Không có lỗi hay bỏ qua |

Không lưu thông tin xác thực mới. Mã tạo job, kiểm tra GPU, xác minh tệp và xử lý lỗi đã được kiểm thử ngoại tuyến. Chưa xác minh việc thực thi từ đầu đến cuối trên hạ tầng Kaggle. Tiếp tục từ bước `check` sau khi có tệp JSON hợp lệ tại đúng đường dẫn được phép. Không gửi khóa trong chat.

### CP09-E · Kiểm tra tài khoản ngày 27/12/2026

| Hạng mục | Trạng thái | Bằng chứng |
|---|---|---|
| Credential file exists | FAIL | `Test-Path -LiteralPath`, `Get-Item -Force` và lệnh `check` đều báo thiếu tệp được phép |
| JSON structure | FAIL | Thiếu đầu vào để kiểm tra. Chưa kết luận về cú pháp |
| API authentication | FAIL | Dừng trước khi gửi yêu cầu. Không có phản hồi HTTP trong lần này |
| Kaggle account accessible | FAIL | Chưa thể xác minh tài khoản, không có bằng chứng bị khóa |
| GPU availability | NOT_VERIFIABLE | Chưa cấp runtime, chưa có phép tính CUDA |
| GPU quota availability | NOT_VERIFIABLE | Chưa gọi được `quota_view` |

FAIL ở ba bước phụ thuộc tệp nghĩa là chưa vượt qua bước bắt buộc. CLI `--version` đã chạy thành công. Sau khi thoát, hai biến xác thực đều trống. 37/37 test CP09 PASS trong 1,64 giây, gồm kiểm tra redaction, xử lý HTTP 401/403/429/5xx và quota thiếu, bằng 0 hoặc còn thời gian. Các test tài khoản dùng dữ liệu giả lập trong bộ nhớ. Bằng chứng tại `.cache/cp09/check-3cfe8383b2/`.

## Nguồn dữ liệu và giới hạn

CP08 có `models/yolov8n.pt`, ảnh mẫu để kiểm tra chạy thật và dữ liệu thử nghiệm cục bộ. Không có bộ train/validation được gán nhãn kèm quyền sử dụng phù hợp. Không sử dụng evidence hay POS nội bộ.

Nguồn được chọn là [NVIDIA Physical AI Smart Spaces, MTMC_Tracking_2024](https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces/blob/d38193be60906679124732a4be9a6516821e2bed/README.md), © NVIDIA, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Chỉ dùng phần mô phỏng 2024. Đã tải 9 MP4 và 7 tệp ground truth, tổng 2.554.929.848 byte, đối chiếu dung lượng và SHA-256 từng tệp với nguồn. ID chuẩn bị `eval02`. Dữ liệu gốc ở `.cache/cp09/nvidia/` và bản chuyển đổi ở `.cache/cp09/eval02/dataset/`. Cả hai nằm ngoài Git.

Ngày 27/12/2026 đã đối chiếu lại thẻ dữ liệu NVIDIA và metadata của đúng revision. Hai nguồn đều ghi `cc-by-4.0`, cả 16/16 SHA-256 LFS và dung lượng khớp cấu hình và tệp cục bộ. SHA-256 README gốc là `cdba2b672c8ac8deed29f9b26ea1bf2df52f91898d73bc7f59cd6c7b542150ab`. Khi chia sẻ dữ liệu hoặc bản chuyển đổi, ghi công NVIDIA, dẫn nguồn và giấy phép, giữ các thông báo đi kèm, nêu thay đổi, tránh ám chỉ bảo trợ và không áp đặt hạn chế bổ sung trái với giấy phép. Chưa phân phối dữ liệu hay trọng số.

Biến đổi đã thực hiện gồm lấy mẫu giữa từng khoảng thời gian đều nhau từ frame 2, giảm từ 1920×1080 về 960×540, ghi JPEG chất lượng 95 và chuyển MOT sang YOLO. Bản gốc có camera, ID người, frame, x, y, rộng, cao, tọa độ thế giới. Nhãn mới là `0 xc yc w h` chuẩn hóa theo kích thước ảnh. Không dùng ID người hay tọa độ thế giới để học. Chỉ lớp `0 = person` tương thích đầu vào của ByteTrack.

| Tập gốc NVIDIA | Cảnh | Camera | Ảnh | Hộp người | Ảnh nền | Cắt biên 1 px | Hộp nhỏ | Cặp gần trùng nội bộ |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Train | 001, 011, 023, 036 | 0001, 0097, 0210, 0316 | 384 | 3.304 | 0 | 471 | 667 | 1 |
| Validation | 041, 052 | 0363, 0364, 0457 | 144 | 744 | 9 | 103 | 341 | 2 |
| Test bán lẻ | 072 | 0655, 0656 | 48 | 262 | 5 | 29 | 107 | 1 |

- Giữ nguyên split chính thức. Không có cảnh hoặc camera chung giữa các tập. Không phát hiện ảnh giống hệt bằng SHA-256 ảnh đã giải mã và thu nhỏ. Không có cặp khác tập với khoảng cách Hamming dHash 256 bit ≤ 4. Có bốn cặp gần giống trong cùng tập. Kiểm tra này không loại trừ mọi trường hợp tái sử dụng bối cảnh hay nhân vật ảo.
- Kiểm tra định dạng, miền giá trị, biên, nhãn, ID trùng và ghép đúng frame. Đã xem ảnh có hộp mẫu từ chín góc máy và 14 ảnh không có nhãn người. Ghi rõ các frame nền đã duyệt trong cấu hình. Không tự suy diễn mọi frame thiếu nhãn là âm tính. [Chi tiết từng camera](dataset-audit.json).
- Một lớp nên không có tỷ lệ giữa các lớp. Dữ liệu vẫn lệch về cảnh kho đông người, train thiếu ảnh nền. Hộp nhỏ có diện tích dưới 32² pixel khi cạnh dài là 640. Tỷ lệ hộp nhỏ ở validation khoảng 46%, cao hơn train khoảng 20%. Camera 0655 bị cột che khuất. Bản mẫu chỉ có hai góc nhìn của một cảnh bán lẻ.
- Tập này dùng để thử phát hiện người. Không có nhãn vai trò thu ngân/khách, thời gian chờ, hàng đợi hay giao dịch. Chưa có căn cứ đánh giá accuracy nghiệp vụ ở cửa hàng. Không dùng validation để cập nhật trọng số. Job chỉ lấy train và validation, không nhận ảnh retail test.

### CP09-F · Tái lập dữ liệu và kiểm tra trước khi dùng quota

- Đã tái tạo độc lập từ 9 video và 7 tệp MOT tại `.cache/cp09/recheck-f9ace4ed87/dataset/`. Kết quả trùng `eval02` đến từng byte của 576 JPEG và 576 tệp nhãn. SHA-256 của `samples.json` là `a5223102e5597a3924bb095b224473a77a20b4d10bb995283659cea17d5bf6cf`. [Kiểm tra lại sau khi giải mã JPEG](recheck-f9ace4ed87.json) ghi 4.310 hộp thuộc lớp person, 14 ảnh nền đã duyệt, 0 ảnh hỏng, 0 nhãn sai, 0 ảnh trùng và 0 cặp gần trùng khác tập. Sau nén JPEG có 3/5/1 cặp gần trùng nội bộ train/val/test theo cùng ngưỡng dHash, khác 1/2/1 trước nén ở bảng trên.
- Tải lại trọng số gốc từ bản phát hành v8.3.0 vào thư mục riêng. Dung lượng và SHA-256 trùng model production. Đối chiếu tài liệu Ultralytics về YOLOv8, mặc định AGPL-3.0 cho model huấn luyện từ trọng số này. Cần rà soát quyền sử dụng trước khi phân phối hay triển khai đóng mã nguồn.
- PyPI trả HTTP 404 cho phiên bản `idna==3.23` trong script cũ. Đổi sang `3.22` như bản khóa Windows. Kiểm tra metadata thành công cho cả 10 phiên bản. Đã tạo và tuần tự hóa yêu cầu riêng tư bằng SDK 0.1.40 ngoại tuyến, biên dịch script và kiểm tra loại trừ nguồn test. Bộ test CP09 đạt 40/40 trong 2,53 giây tại `.cache/cp09/check-003b3664a6/`.
- Bước kiểm tra CUDA nay yêu cầu nhân ma trận trên `cuda:0`, đồng bộ và xác minh kết quả trước khi tải dữ liệu hoặc huấn luyện. Chỉ có kiểm thử ngoại tuyến cho bước này. Chưa có `gpu-smoke.json` thực tế. Nếu runtime gián đoạn, giữ các tệp có thể lấy lại tách khỏi model hợp lệ. Không tự gửi lại job.

## Windows CPU và ONNX Runtime

Intel Core i7-11850H, Python 3.11.9, Ultralytics 8.4.262, OpenCV 5.1.0, ONNX 1.24.0 và ONNX Runtime 1.32.0 CPU. Nguồn gồm [lần chạy vuông](windows-baseline.json), [lần chạy ngang](windows-wide.json) và [hai lượt lặp đảo thứ tự](windows-repeat.json). Mỗi backend chạy trong tiến trình riêng. Bỏ 5 lượt làm nóng rồi đo 144 ảnh validation, batch 1, FP32, chỉ lớp 0, confidence 0,35 và IoU NMS 0,45. Đo từ `predict` đến khi nhận hộp trên CPU. Loại thời gian đọc ảnh, khởi tạo model, tracking, SQLite và evidence. FPS tính bằng số ảnh chia tổng thời gian suy luận. RAM là RSS lớn nhất lấy mẫu sau mỗi ảnh.

| YOLOv8n gốc | p50 ms | p95 từng lượt, ms | p95 trung vị, ms | FPS | RSS MiB |
|---|---:|---|---:|---:|---:|
| PyTorch vuông, đối chứng 1 lượt | 46,440 | 57,387 | 57,387 | 21,321 | 301,30 |
| PyTorch tự đệm theo tỷ lệ ảnh | 34,333 | 39,480 / 44,259 / 49,201 | 44,259 | 28,560 | 294,76 |
| ONNX 640×640 | 50,913 | 65,138 / 58,746 / 60,807 | 60,807 | 19,478 | 328,17 |
| ONNX 384×640 | 30,527 | 42,925 / 34,831 / 38,574 | 38,574 | 32,276 | 303,01 |

Các cột tóm tắt dùng trung vị giữa các lượt, không gộp mẫu. ONNX ngang giảm **36,6% p95** so với ONNX vuông trên bộ này. Bản ngang xử lý ít vùng đệm hơn ở video 16∶9. Cả ba lượt ngang dưới 50 ms, nhưng không thể suy ra SLA của pipeline nhiều camera. Đo thăm dò trước khi đóng gói tại `.cache/cp09/eval02/trial-{pt,onnx}/` cho p95 vuông 55,268 và 67,475 ms. Không gộp các lượt thăm dò vào bảng.

### Chất lượng phát hiện người

Ultralytics `val`, batch 1, chỉ lớp 0, ngưỡng thu thập 0,001 và IoU NMS 0,70. Precision và recall do bộ đánh giá chọn trên đường cong F1, khác điểm vận hành confidence 0,35 dùng khi đo tốc độ. Cả hai lần chạy PyTorch đều đánh giá chất lượng với đầu vào vuông làm mốc cố định. ONNX dùng kích thước tĩnh của từng bản xuất.

| Dữ liệu mô phỏng | Backend | Precision | Recall | mAP50 | mAP50–95 |
|---|---|---:|---:|---:|---:|
| Validation kho | PyTorch / ONNX vuông | 0,9015 | 0,8078 | 0,8754 | 0,6538 |
| Validation kho | ONNX ngang | 0,9011 | 0,8051 | 0,8739 | 0,6540 |
| Test bán lẻ | PyTorch / ONNX vuông | 0,9150 | 0,8168 | 0,8926 | 0,6698 |
| Test bán lẻ | ONNX ngang | 0,9105 | 0,8151 | 0,8919 | 0,6721 |

ONNX ngang có recall và mAP50 thấp hơn nhẹ. Chênh lệch nhỏ trên một tập mô phỏng chưa đủ để thay mặc định. Khi chạy theo ngưỡng ứng dụng, PyTorch và ONNX ngang cùng phát hiện 539 hộp trên 144 ảnh. Hai bản vuông trong phép đo cưỡng bức đầu vào vuông phát hiện 545 hộp.

### Pipeline ứng dụng

Dùng 12 frame liên tiếp đầu video 0656 với `source_label` đánh dấu `SIMULATION`, ByteTrack và luật CP08. Vùng checkout thử nghiệm phủ toàn ảnh để kích hoạt đối soát, không nạp POS. PyTorch và ONNX ngang cho 77 detection mỗi lượt, ONNX vuông cho 79. Detector ứng dụng dùng cách đệm mặc định cho PyTorch. Cả ba tạo 6 track, 6 visit_start, 6 visit_end, 6 zone_enter, 6 zone_exit, 6 phát hiện POS mô phỏng và 12 snapshot đọc lại đúng SHA-256. Chỉ kiểm tra khả năng kết nối các bước. Không suy diễn thất thoát hay giao dịch thật từ các con số này.

## Danh mục model ngoài Git

Cả hai bản xuất đều đến từ [YOLOv8n pretrained COCO](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt), 80 lớp. Nguồn model dùng [điều khoản Ultralytics YOLOv8](https://docs.ultralytics.com/models/yolov8/#what-license-does-yolov8-use), mặc định AGPL-3.0, có lựa chọn Enterprise. Giấy phép CC BY 4.0 áp dụng cho tập NVIDIA. Chưa xác minh điều kiện triển khai thương mại của dự án. Chưa có lần fine-tune CP09.

| Tệp dưới `models/` | Run đánh giá | Byte | SHA-256 |
|---|---|---:|---|
| `yolov8n.pt` | CP08, dùng lại nguyên vẹn | 6549796 | `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36` |
| `cp09/cpu01/yolov8n.onnx` | cpu01 | 12824182 | `f80c475dcb40e28560ab73fe67423189c0297c3579640511d381f7ffa7be36d7` |
| `cp09/cpu-wide01/yolov8n.onnx` | cpu-wide01 | 12756982 | `941a896dc8d9d9ed95b3d2be210eadb390bdfb6f79f5383caeafccf5802e2825` |
| `cp09/baseline-01/yolov8n.onnx` | xuất thử, vuông | 12824182 | `943fd05ab1f02c69a5719615654c025ab14483ace8d2f1b92b928508621af916` |

ONNX opset 17, FP32, NMS ngoài model. Đầu vào BCHW 1×3×640×640 hoặc 1×3×384×640. Đầu ra lần lượt 1×84×8400 và 1×84×5040. ONNX checker và CPUExecutionProvider đã chạy. Sai lệch tuyệt đối lớn nhất khi đối chiếu tensor thô trên một ảnh là 0,001801 và 0,001343, trong phép thử kết hợp `rtol=1e-4`, `atol=1e-3`. Tải lại model gốc, tái xuất, chọn model riêng cho lần thử và rollback theo [hướng dẫn](../../training/README.md). Không thay đường dẫn production.
