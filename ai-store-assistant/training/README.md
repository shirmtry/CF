# CP09 · Chạy lại trên Windows và tiếp tục Kaggle

Xem [kết quả đã đo](../reports/cp09/README.md), [cấu hình](../configs/cp09.json) và [khóa phiên bản nguồn](../configs/cp09-sources.json). Giữ nguyên môi trường CP08. Chạy PowerShell tại `D:\CF\ai-store-assistant`. Dùng phiên riêng cho CP09 vì script đổi biến môi trường của tiến trình, bao gồm đường dẫn công cụ. Không tạo repository hay môi trường Python thứ hai.

## Khởi tạo công cụ cục bộ

```powershell
Set-Location -LiteralPath D:\CF\ai-store-assistant
. .\scripts\cp09-env.ps1
if (!(Test-Path -LiteralPath "$cp09\cli")) {
    & $python -m pip install --target "$cp09\cli" --retries 2 --no-compile kaggle==2.2.6
    if ($LASTEXITCODE) { throw 'Kaggle installation failed' }
}
if (!(Test-Path -LiteralPath "$cp09\onnx")) {
    & $python -m pip install --target "$cp09\onnx" --no-deps --only-binary :all: --retries 2 --no-compile -r training\requirements-onnx.txt
    if ($LASTEXITCODE) { throw 'ONNX installation failed' }
}
```

Hai thư mục trên đã có trên máy CP09. Cấu hình và cache ở `D:\CF\cache\cp09`. Tệp tạm, nguồn tải về và evidence thử nghiệm ở `.cache` của dự án. Nếu thiếu trọng số, tải từ [Ultralytics v8.3.0](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt) bằng lệnh sau. Hàm tải kiểm tra cả dung lượng và SHA-256, từ chối thay tệp có sẵn khác hash.

```powershell
@'
from training.sources import ASSETS, BASELINE_SHA, ROOT, fetch
fetch(ASSETS, ROOT/'models/yolov8n.pt', dict(bytes=6549796, sha256=BASELINE_SHA))
'@ | & $python -
```

## Chuẩn bị dữ liệu và đo CPU

Dữ liệu đã chuẩn bị có ID `eval02`. Bỏ qua hai lệnh tải và chuẩn bị nếu dùng lại ID này. Khi tạo lại, dùng ID trống mới. Bản tải một phần được giữ riêng. Không dùng `data/`, camera, POS, ảnh khách hàng hay evidence nội bộ làm đầu vào.

```powershell
& $python -m training.sources
if ($LASTEXITCODE) { throw 'Source check failed' }
$id = [guid]::NewGuid().ToString('N').Substring(0,10)
& $python -m training.prepare $id
if ($LASTEXITCODE) { throw 'Dataset check failed' }
& $python -m training.audit $id "audit-$id"
if ($LASTEXITCODE) { throw 'Public metadata or JPEG audit failed' }
```

```powershell
# Nếu dùng bản có sẵn, đặt $id = 'eval02' trước các lệnh dưới đây.
$env:PYTHONPATH = "$cp09\onnx"
$trial = [guid]::NewGuid().ToString('N').Substring(0,10)
& $python -m training.windows $id "sq-$trial"
if ($LASTEXITCODE) { throw 'Square benchmark failed' }
& $python -m training.windows $id "wide-$trial" --wide
if ($LASTEXITCODE) { throw 'Wide benchmark failed' }
& $python -m training.repeat $id "sq-$trial" "wide-$trial" "again-$trial"
if ($LASTEXITCODE) { throw 'Repeat failed' }
$env:PYTHONPATH = $null
```

Dùng cùng phiên bản CP08, OpenCV 5.1.0.95 và ảnh đã xác minh. Nếu bộ giải mã tạo JPEG khác hash, kiểm tra lại nguồn, bộ giải mã và các tệp trong danh mục mẫu. Giữ nguyên bản đã kiểm toán. `training.windows` kiểm tra SHA-256 trước khi nạp trọng số, đối chiếu model với ONNX Runtime CPU, chạy hai tiến trình đo độc lập rồi ghi `reports/cp09/<run>/windows.json`. Kết quả lặp nằm trong `reports/cp09/<run>/timings.json`. Mỗi lần xuất vào `models/cp09/<run>/`. Metadata xuất có thể làm SHA-256 ONNX thay đổi giữa hai lần chạy.

Từ CP09-I, các lệnh `training.windows` chỉ chạy validation theo mặc định. Đánh giá retail cần `--retail` sau khi đã chốt model. Bài tích hợp lấy 12 frame validation camera 0364, dùng vùng giả lập và DB mới. Bảng TP/FP/FN đánh giá đúng ngưỡng vận hành, tách biệt với P/R do Ultralytics chọn khi chạy `val`. Kiểm tra danh mục ảnh không thay thế kiểm tra nguồn từ xa. `training.audit` truy cập thẻ dữ liệu và metadata công khai tại revision đã khóa, không tải lại video. Dùng ID mới mỗi lần.

### Đo ONNX Runtime CPU và DirectML trên Windows

Cần bản `--wide` của cùng model. Dùng `$id = 'recheck-f9ace4ed87'` và `$wideRun = 'win-f9a1-wide'` để chỉ định bộ dữ liệu và bản xuất đã đo trên máy hiện tại. Nếu tạo từ đầu, dùng ID đã chuẩn bị và đặt `$wideRun = "wide-$trial"`. Môi trường DirectML riêng cho Python 3.11 x64 trên Windows. Các phụ thuộc chung lấy từ môi trường CP08 và thư mục ONNX.

```powershell
. .\scripts\cp09-env.ps1
$dml = "$cp09\directml-1.24.4"
if (!(Test-Path -LiteralPath $dml)) {
    & $python -m pip install --target $dml --require-hashes --no-deps --only-binary :all: --no-compile -r training\requirements-directml.txt
    if ($LASTEXITCODE) { throw 'DirectML installation failed' }
}
$env:PYTHONPATH = "$dml;$cp09\onnx"
$tag = [guid]::NewGuid().ToString('N').Substring(0,8)
foreach ($case in @('cpu-8-v1','dml-8-v1','cpu-4-v1','cpu-4-v2','dml-8-v2','cpu-8-v2','dml-8-v3','cpu-8-v3','cpu-4-v3')) {
    $device, $threads, $pass = $case.Split('-')
    & $python -m training.providers $id $wideRun "$case-$tag" $device --threads $threads
    if ($LASTEXITCODE) { throw 'Provider execution or validation failed' }
}
$env:PYTHONPATH = $null
```

Mỗi tiến trình lưu `result.json` và trace profiler trong `.cache/cp09/providers/<run>/`. Kiểm tra model SHA-256, SHA-256 danh mục mẫu, phiên bản runtime, cấu hình và provider trước khi lấy trung vị từng chỉ số qua ba lần. Graph DirectML chỉ được chấp nhận khi có sự kiện node đúng provider và đã tắt cơ chế chuyển graph sang CPU. Tiền xử lý và NMS vẫn chạy trên CPU. Đo bộ nhớ đồ họa riêng qua `Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory`, lọc đúng PID Python chạy DirectML và tách `DedicatedUsage` với `SharedUsage`. Dùng `$cp09\onnx` riêng khi quay lại bài CPU Ultralytics. Không thay cấu hình detector sản xuất.

Từ CP09-G, `training.providers` dùng chính session đã đo để chạy `SharedPipeline` trên 12 frame 1920×1080 của camera validation 0364. Cả CPU và DirectML đều dùng cùng bước letterbox và NMS. Hộp được đổi về tọa độ của video gốc. Việc đo 144 ảnh kết thúc trước khi chạy pipeline. `integration.frame_ms_p50` và `frame_ms_p95` đo từ đọc frame đến hết analytics. `wall_seconds` đo cả lệnh `run_source` bao gồm ghi evidence và đối soát POS mô phỏng. Mỗi lượt ghi vào thư mục riêng. Không thay detector của ứng dụng.

## Khi đã có tệp xác thực hợp lệ

Từ CP09-G, chỉ đọc `C:\Users\dinht\.kaggle\kaggle.json`. PowerShell kiểm tra tệp bằng `Test-Path` và `Get-Item`. Python kiểm tra JSON, hai trường chuỗi `username` và `key`, rồi chọn một phương thức xác thực cho tiến trình hiện tại. Với access token, SDK xác nhận token còn hoạt động và tài khoản trùng khớp trước khi đọc danh sách notebook cá nhân. Với khóa cũ, kiểm tra quyền đọc bằng API. Không ghi cache định danh. Tiến trình xóa các biến khi thoát. Không chép tệp hoặc đưa thông tin đăng nhập vào lệnh, log, notebook hay Git. Khi thiếu tệp hoặc JSON không hợp lệ, dừng phần Kaggle.

```powershell
& .\scripts\cp09-kaggle.ps1 -Action check
```

Để kiểm tra một job đã gửi, dùng `status`. Lệnh chỉ đọc trạng thái theo phiên bản, kiểm tra cờ riêng tư, yêu cầu GPU và đối chiếu mã trên Kaggle với script sinh từ bản mã hiện tại. Lệnh chỉ xác nhận CUDA sau khi đã tải và kiểm tra đủ bằng chứng cho phiên bản tương ứng. `QUEUED` nghĩa là đang xếp hàng. Không gọi `submit` để kiểm tra trạng thái.

```powershell
& .\scripts\cp09-kaggle.ps1 -Action status -RunId cp09-5e059256317d -Version 1
```

Chỉ thực hiện lệnh kế tiếp khi đã xác thực và muốn sử dụng hạn mức. Mỗi lần gọi `submit` tạo **một job GPU riêng tư mới**. Lưu ID và phiên bản mà script hiển thị. Nếu phản hồi gửi job bị mất, kiểm tra tài khoản bằng ID vừa in trước khi gửi lại. Không tự động gửi lại lệnh tạo job.

```powershell
& .\scripts\cp09-kaggle.ps1 -Action submit
```

- SDK nhận mã Python và cấu hình theo danh sách cố định trong `submission.py`. Chỉ gửi mã và metadata cần thiết để tạo job riêng tư. Kernel cần Internet để lấy gói Python, trọng số gốc và nguồn công khai theo hash. Không gắn nguồn dữ liệu của tài khoản. Tập retail test không được tải vào job.
- Yêu cầu T4 và tối đa 7.200 giây. Trừ cả thời gian đã dùng và thời gian đang đặt trước khỏi quota. Nếu thiếu dữ liệu quota hoặc thời gian còn lại không đủ, dừng trước khi gửi. Chỉ runtime mới xác nhận được GPU thực tế. Khi máy được cấp, worker kiểm tra CUDA, PyTorch, tên GPU, VRAM, tối thiểu 6.144 MiB trống và phép nhân ma trận trên CUDA trước khi cài gói và tải dữ liệu. Kiểm tra lại VRAM và chữ ký tập nhãn trước khi train. Không tự động chuyển sang CPU. Thời gian của phiên GPU có thể tính vào quota ngay từ khi cấp máy.
- Fine-tune YOLOv8n với một lớp `person`. Giữ cố định 10 lớp đầu, 640 px, batch 8, AdamW, lr0 0,001, tối đa 20 epoch, patience 5, tắt mosaic cho 5 epoch cuối, seed 9027, deterministic, workers 0, FP32. Tham số đầy đủ được lưu vào `args.yaml`. Ghi nhận phiên bản CUDA, PyTorch, OpenCV và Ultralytics. Có thể khác biệt số học giữa các máy.
- Đọc trạng thái mỗi 60 giây, tối đa 150 lượt và giới hạn theo thời gian. HTTP 401 là lỗi xác thực, 403 cần kiểm tra quyền tài nguyên hoặc chính sách tài khoản. Các lệnh đọc gặp 429/5xx được thử lại tối đa hai lần. Với 429 cần kiểm tra giới hạn tốc độ và quota. Tôn trọng `Retry-After` dạng số giây hoặc ngày HTTP, dừng nếu giá trị không hợp lệ hoặc vượt 60 giây. Lệnh tạo job chỉ gửi một lần để tránh nhân đôi lượt chạy.
- Nếu mất kết nối sau khi gửi, kiểm tra `.cache/cp09/submissions/<run>/`. Tệp `intent.json` chỉ ghi ý định gửi. Khi đã có `accepted.json`, dùng `collect` trên đúng phiên bản. Nếu chưa nhận phản hồi thì xác minh trạng thái job trước khi gửi lại. Tệp thô nằm trong `.cache/cp09/downloads/`, không commit log thô. Sau khi xác minh, `models/cp09/<run>/` chứa `best.pt`, `last.pt`, `results.csv`, `args.yaml`, `audit.json`, `samples.json`, `gpu-smoke.json`, `metrics.json` và `manifest.json`. Manifest ghi nguồn, giấy phép, cấu hình, kích thước, SHA-256 và trạng thái chưa phê duyệt. Chỉ nạp checkpoint do job riêng đã xác minh tạo ra.
- Khi train, Ultralytics lưu tệp đang chạy tại `fit/` trong thư mục đầu ra của job, có bản định kỳ mỗi 5 epoch. Nếu Kaggle trả về đầu ra sau khi phiên lỗi, `collect` giữ phần có thể tải xuống cùng `partial.json`, không đưa phần đó vào `models/`. Cần xác minh checkpoint có trạng thái optimizer và epoch phù hợp trước khi khôi phục. Nếu dịch vụ không giữ đầu ra thì không thể bảo đảm phục hồi. Không có cơ chế tự chạy lại training khi phiên lỗi.
- Cảnh báo overfit khi ở epoch cuối, loss train thấp hơn, loss validation cao hơn và mAP50–95 thấp hơn so với epoch tốt nhất theo mAP50–95. Dưới ba epoch trả về `null`. Luôn đọc toàn bộ đường cong trong CSV trước khi kết luận.

```powershell
# Chỉ chạy collect để tiếp tục một job chưa được tải và xác minh thành công.
$runId = Read-Host 'Run ID'
$version = [int](Read-Host 'Version')
& .\scripts\cp09-kaggle.ps1 -Action collect -RunId $runId -Version $version
```

## Kiểm tra ứng viên và rollback

Sau khi tải job thành công, đặt `$runId` bằng ID đã xác minh. So sánh CPU trong cùng điều kiện với baseline. Chỉ dùng test retail sau khi đã chọn trọng số dựa trên validation.

```powershell
. .\scripts\cp09-env.ps1
$env:PYTHONPATH = "$cp09\onnx"
$trial = [guid]::NewGuid().ToString('N').Substring(0,10)
& $python -m training.windows eval02 "before-$trial"
if ($LASTEXITCODE) { throw 'Baseline failed' }
& $python -m training.windows eval02 "after-$trial" --candidate $runId
if ($LASTEXITCODE) { throw 'Candidate failed' }
$env:PYTHONPATH = $null
```

So sánh precision, recall, mAP50, mAP50–95, p50/p95, FPS, RSS, kích thước, tracking, sự kiện, POS và evidence trong hai tệp `windows.json`. Chạy [regression Windows](../reports/test-results.md) trên thư mục trống mới. Đối chiếu riêng GPU trong `metrics.json`. ONNX 384×640 chỉ phù hợp thử nghiệm khung hình ngang 16∶9. Phải đánh giá tại cửa hàng khi có nguồn hợp lệ và được phép.

Ứng dụng hỗ trợ chọn tệp cho một lần chạy bằng `run-video --model` hoặc `UltralyticsYoloDetector(model_path=...)`. Thử nghiệm qua `training.windows` tự tạo SQLite và vùng checkout mô phỏng riêng. Không thay trọng số trong `models/yolov8n.pt`. Bỏ tùy chọn model để trở về baseline. Giữ nguyên ByteTrack, cấu hình mặc định và luật nghiệp vụ.
