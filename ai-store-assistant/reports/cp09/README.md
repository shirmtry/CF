# CP09 · Huấn luyện Kaggle và đánh giá YOLO trên Windows

Ngày 27/12/2026 · **CP09-G.1 hoàn tất: job T4 `COMPLETE`, artifacts xác minh, candidate vượt baseline trên validation/retail nhưng `NOT_APPROVED`; regression 188/188 PASS** · Giữ nguyên YOLOv8n production.

Tiếp tục từ `67a417c7f34b77661a430926943149e3b0c25dd2`. PowerShell xác nhận đúng tệp `C:\Users\dinht\.kaggle\kaggle.json` bằng `Test-Path` và `Get-Item`. Hai trường JSON hợp lệ. CLI 2.2.6 và kagglesdk 0.1.40 sử dụng biến môi trường của tiến trình, không tạo cache đăng nhập. [Cách chạy](../../training/README.md) · [Cấu hình](../../configs/cp09.json) · [Nguồn và SHA-256](../../configs/cp09-sources.json).

## CP09-G.1 · Khôi phục job, GPU, training và đánh giá

Ngày 27/12/2026 (UTC) · Job riêng tư `cp09-5e059256317d` phiên bản 1 của CP09-G đã chạy xong trên Tesla T4. Model production giữ nguyên.

### Giai đoạn A · Recovery và xác minh job — PASS

Trước khi sửa: `git status --porcelain` sạch; `HEAD`, `origin/main` và `git ls-remote origin refs/heads/main` cùng `e61907074c30d2015c917a1528968456ea0a9d38`. Đã đọc `RESUME_STATE.md`, `reports/cp09/README.md` và các báo cáo CP09-G. Chỉ truy vấn đúng Run ID/Version, không submit hay hủy job.

| Nội dung | Kết quả |
|---|---|
| Tồn tại | `cp09-5e059256317d` phiên bản 1 đọc được qua API theo đúng ref; là job CP09-G duy nhất |
| Runtime | `COMPLETE`, `failure_message` trống. Không `ERROR`, không `CANCEL_*`, không hết hạn |
| Metadata | `is_private=true`, `enable_gpu=true`, `machine_shape=NvidiaTeslaT4`. Source trên Kaggle khớp `kernel_source()` ở HEAD, SHA-256 `82651b2d80cd74b8a130e07fdbcd3d97afb5cebe412f5bbf5b56d22f4f26d577` |
| Quota | Tổng 108.000 s; đã dùng 601 s; đặt trước 0 s; còn 107.399 s |
| Thời gian tạo | Intent ghi `2026-12-27T15:53:44Z`, accepted ghi `2026-12-27T15:53:46Z` tại biên nhận `.cache/cp09/submissions/cp09-5e059256317d/` |
| Thời gian chờ | Chính xác `NOT_VERIFIABLE`: API không trả mốc `QUEUED→RUNNING` và không có tiến trình poll trong lúc chạy. Danh sách tệp output của Kaggle ghi `18:22 UTC` ngày 27/12; trừ 601 s phiên GPU suy ra máy bắt đầu khoảng `18:12 UTC`, tức chờ khoảng 2 giờ 18 phút (trần 2 giờ 28 phút từ accepted đến mốc tạo output). Không dùng `metadata.lastRunTime` vì trả `2026-12-24` không khớp biên nhận |
| Thu thập | `collect` tải đủ output và xác minh `best.pt` SHA-256 `e084631d06ee62e85ad9daa481d921342fe68fd8422a07b1afc06a08664b56b6`; bản xác minh ở `models/cp09/cp09-5e059256317d/` (ngoài Git) |
| Giới hạn | `status` trước khi thu thập in `GPU availability NOT_VERIFIABLE until CUDA evidence is collected`. Bằng chứng GPU chỉ được tính sau khi `collect` kiểm tra `gpu-smoke.json` và `metrics.json` |

### Giai đoạn B · GPU runtime và smoke test — PASS

Bằng chứng từ `models/cp09/cp09-5e059256317d/gpu-smoke.json` (SHA-256 `b133957239cc9bb917da6f6b3248bece2c4088bed3ab48a398cb25126fab4194`) và log thô của Kaggle; `collect` chỉ chấp nhận khi `verify_smoke()` khớp `metrics.json` và cấu hình.

| Kiểm tra | Kết quả |
|---|---|
| Thiết bị | `cuda:0`; `Tesla T4`; accelerator yêu cầu `NvidiaTeslaT4` khớp metadata |
| VRAM | Tổng 14.912 MiB; trống 14.807 MiB lúc smoke; ngưỡng tối thiểu 6.144 MiB trong `configs/cp09.json` |
| CUDA / PyTorch | CUDA 13.0; `torch 2.11.0+cu130`; Python 3.13.16; Ultralytics 8.4.262; log worker xác nhận `CUDA:0 (Tesla T4, 14912MiB)` |
| Smoke test | Ma trận `[[1,2],[3,4]] @ [[1,2],[3,4]]` trên `cuda:0` trả đúng `[[7,10],[15,22]]`; `torch.cuda.synchronize(0)` sau phép nhân; kết quả hữu hạn, không NaN/Inf |
| Không CPU fallback | `gpu_info()` dừng nếu CUDA không khả dụng hoặc VRAM trống dưới ngưỡng; `verify_smoke()` buộc `device=cuda:0`; `run_job()` kiểm tra `trainer.device.type == 'cuda'` |
| Đồng bộ trước/sau benchmark | Sau training có `torch.cuda.synchronize()`. Trong `measure()`: đồng bộ và `reset_peak_memory_stats()` trước khi đo, đồng bộ sau mỗi lần suy luận. `verify_smoke()` khớp `hardware` và `torch` giữa baseline/candidate |
| Bộ nhớ GPU | Ghi chú của Ultralytics hiển thị `2.07G` mỗi epoch; `train_peak_torch_mib` = 1.616,02 MiB; đỉnh cấp phát khi suy luận baseline/candidate = 42,08 / 41,87 MiB |
| Thời gian | Log: `CUDA smoke test PASS` tại 11,749 s; header training 325,089 s; bắt đầu train 334,420 s; early stop 578,321 s; kết thúc 589,213 s. `elapsed_seconds` = 578,135 s; phiên GPU tính 601 s |
| GPU utilization | `NOT_VERIFIABLE`: log không chứa số đo `nvidia-smi` hay tỷ lệ sử dụng GPU. Không suy diễn |

### Giai đoạn C · Kết quả training — PASS

Job chạy đúng cấu hình đã gửi (seed 9027, YOLOv8n, 640 px, batch 8, AdamW, `lr0=0.001`, freeze 10, `close_mosaic=5`, tối đa 20 epoch, patience 5, FP32 `amp=false`, `workers=0`, `deterministic=true`). `args.yaml` trên worker khớp các giá trị này; dữ liệu chỉ gồm train/validation (384/144 ảnh), không có retail test. Không thay đổi split, seed, mã nguồn hay hyperparameter.

- Training dừng sớm bình thường tại epoch 19 vì không cải thiện trong 5 epoch liền sau epoch tốt nhất 14 (`EarlyStopping` trong log). Không bị ngắt; không cần resume.
- `training_seconds` = 255,17 s; `elapsed_seconds` = 578,135 s; phiên GPU 601 s; giới hạn 7.200 s không bị vượt.
- Epoch 1 mất 19,019 s; các epoch 2–19 mất 11,919–13,035 s (từ cột `time` của `results.csv`). Đỉnh bộ nhớ PyTorch khi train 1.616,02 MiB.
- `best.pt` là trọng số epoch 14; `last.pt` là epoch 19. Cả hai được worker xác minh là YOLO detect 1 lớp `person` trước khi lưu; `collect` xác minh lại SHA-256 và `verify_output()`.

| Artifact | Byte | SHA-256 |
|---|---:|---|
| `best.pt` | 6.478.826 | `e084631d06ee62e85ad9daa481d921342fe68fd8422a07b1afc06a08664b56b6` |
| `last.pt` | 6.478.826 | `c435d05c8ec9e1ff26210c60cf5b0489d789f1c2f7f5dd48171e8a7f2f345a96` |
| `results.csv` | 2.447 | `3aeae65d1a116bffab39d7d5036d6de55f5c746e030b9a5afa8c7b08783b9980` |
| `args.yaml` | 1.720 | `53a6f917a8461b81ffe13c6b53147ed603cac7193c164c388bb4bac013443abb` |
| `metrics.json` | 2.381 | `fe611314c951e94bcb7ca0ee0f6763ad193eebd4709a267138247bcd069eb789` |
| `audit.json` | 1.960 | `55cffdfc7a1ebd5bac7bbc280cec27f5b458ab52a824502789b18c92de756604` |
| `samples.json` | 100.563 | `86be30f375dd321cda19e88608a969c6c9ef40e65670f4994f9494f51f799d92` |
| `gpu-smoke.json` | 250 | `b133957239cc9bb917da6f6b3248bece2c4088bed3ab48a398cb25126fab4194` |
| `manifest.json` | 2.557 | `1a9cb6703c15d3b3dd537a058258c847aa41fc9c0726f996701bfff469e56892` |
| `cp09-5e059256317d.log` (thô, ngoài Git) | 220.256 | `0f3ed1cf1c7d93913f2ddde87cefb6f89bf99d7e1ff9d5738df7108b03b2e3ec` |

Provenance đầy đủ ở [JSON của run](cp09-5e059256317d.json): NVIDIA PhysicalAI-SmartSpaces revision `d38193be60906679124732a4be9a6516821e2bed`, CC BY 4.0; `samples.json` SHA-256 `86be30f3…`; pretrained `yolov8n.pt` SHA-256 `f59b3d83…`; `model_license=AGPL-3.0`; `production_approved=false`, `windows_compatibility=PENDING`. Manifest và các artifact đã xác minh nằm tại `models/cp09/cp09-5e059256317d/` (ngoài Git).

**Validation trên GPU T4 của cùng job** (144 ảnh, 744 người, `val`; baseline 80 lớp, candidate 1 lớp):

| Model | P | R | mAP50 | mAP50–95 | p50 / p95 ms | FPS | TP / FP / FN @0,35 | P / R @0,35 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline `yolov8n.pt` | 0,9015 | 0,8078 | 0,8754 | 0,6538 | 9,349 / 11,072 | 104,923 | 534 / 11 / 210 | 0,9798 / 0,7177 |
| Candidate `best.pt` | 0,9608 | 0,8696 | 0,9256 | 0,7459 | 9,118 / 9,908 | 108,936 | 660 / 33 / 84 | 0,9524 / 0,8871 |

Cải thiện trên validation GPU: P +0,0592, R +0,0618, mAP50 +0,0502, mAP50–95 +0,0921. Ở ngưỡng vận hành 0,35, candidate tăng recall và giảm FN nhưng precision thấp hơn baseline (33 FP so với 11). Đây là so sánh trong cùng điều kiện GPU; đánh giá Windows CPU và retail test nằm ở giai đoạn D. Không dùng retail test để chọn model.

**Đường cong và overfitting.** `results.csv` có 19 dòng hữu hạn, mAP50–95 tăng từ 0,65777 (epoch 1) lên đỉnh 0,74319 (epoch 14), sau đó giảm còn 0,73856 (epoch 19). Theo luật `assess()`: `best_map_epoch=14`, `final_map=0.73856 < 0.74319`, `final_train_loss=1.80911 < best_train_loss=1.99885`, `final_val_loss=2.1386 > best_val_loss=2.12979` → `possible_overfit=true`. Chênh lệch nhỏ (mAP50–95 −0,00463; val loss +0,00881) nhưng vẫn bị gắn cờ; `best.pt` lấy epoch 14. Chưa hoàn tất đánh giá retail/test.

### Giai đoạn D · Artifact integrity và đánh giá trên Windows — PASS

- Đã xác minh lại kích thước, định dạng và SHA-256 của `best.pt`, `last.pt` và toàn bộ manifest; cả hai checkpoint là zip PyTorch hợp lệ, nạp được bằng Ultralytics (`task=detect`, 1 lớp `person`). Bản sao dùng để đánh giá khớp hash: `models/cp09/g1-candidate/best.pt` = `e084631d…`, `models/cp09/g1-baseline/yolov8n.pt` = `f59b3d83…`.
- Đánh giá độc lập trên Windows CPU bằng `training.windows eval02 … --retail` trong thư mục mới, cùng protocol PT và ONNX FP32 batch 1, 640×640, `val` 144 ảnh/744 người và retail `test` 48 ảnh/262 người. Tập retail không được gửi lên Kaggle; đánh giá một lần sau khi đã chốt `best.pt` epoch 14, không dùng test để chỉnh hyperparameter. Nguồn: [baseline](g1-baseline/windows.json) · [candidate](g1-candidate/windows.json).

| Model (Windows) | Split | P | R | mAP50 | mAP50–95 |
|---|---|---:|---:|---:|---:|
| Baseline `yolov8n.pt` | Validation | 0,9015 | 0,8078 | 0,8754 | 0,6538 |
| Candidate `best.pt` | Validation | 0,9608 | 0,8696 | 0,9256 | 0,7459 |
| Baseline `yolov8n.pt` | Retail test | 0,9150 | 0,8168 | 0,8926 | 0,6698 |
| Candidate `best.pt` | Retail test | 0,9487 | 0,8473 | 0,9202 | 0,7155 |

- Chênh lệch candidate − baseline: validation +0,0592 P, +0,0618 R, +0,0502 mAP50, +0,0921 mAP50–95; retail +0,0337 P, +0,0305 R, +0,0276 mAP50, +0,0457 mAP50–95. Lợi thế giữ được trên retail test nhưng nhỏ hơn validation.
- Chênh lệch validation→retail của candidate: P −0,0120, R −0,0223, mAP50 −0,0054, mAP50–95 −0,0304 (giảm nhẹ). Baseline tăng nhẹ trên retail (+0,0135/+0,0090/+0,0172/+0,0161). Kết hợp cờ `possible_overfit=true` ở đường cong, cần thận trọng; chưa đủ bằng chứng cho triển khai thực tế.
- Ở ngưỡng vận hành 0,35 trên validation, candidate đạt TP/FP/FN 660/33/84 (P 0,9524, R 0,8871, 693 detection) so với baseline 534/11/210 (P 0,9798, R 0,7177, 545 detection). Candidate bắt nhiều người hơn nhưng tăng false positive.
- PT và ONNX cho cùng metric (sai lệch số thực không đáng kể); ONNX candidate `best.onnx` 12.746.248 byte, SHA-256 `ff09f06576c1213bf2d0f421657907b483b0a8348621bc65ee9c849486f13f29`, input 1×3×640×640, output 1×5×8400, opset 17, lỗi tuyệt đối tối đa so với PT 0,001038. ONNX baseline SHA-256 `683f2962…`, output 1×84×8400, lỗi 0,001801.

| Backend CPU (lượt đơn) | p50 / p95 ms | FPS | RSS MiB | Ghi chú |
|---|---:|---:|---:|---|
| Baseline PT | 92,754 / 111,806 | 10,605 | 263,32 | Biến động lớn giữa các lượt; không kết luận tốc độ |
| Candidate PT | 85,863 / 111,217 | 10,216 | 348,91 | |
| Baseline ONNX | 53,802 / 77,097 | 17,962 | 316,69 | |
| Candidate ONNX | 52,343 / 65,024 | 15,888 | 400,93 | p50/p95 thấp hơn nhưng FPS lượt này thấp hơn |

- Tích hợp `SharedPipeline` 12 frame validation camera 0364 (ByteTrack, POS mô phỏng, evidence): baseline PT/ONNX cho 108 detection, 9 track, 9 sự kiện mỗi loại vào/ra vùng, 9 POS mô phỏng, 18 snapshot khớp SHA-256; candidate PT/ONNX cho 139/136 detection, 10 track, 10 sự kiện mỗi loại, 10 POS mô phỏng, 20 snapshot khớp SHA-256. Cả bốn lượt đều `completed`, đủ 12 frame, `tracker=bytetrack`, không lỗi. Đây là dữ liệu mô phỏng, không phải giao dịch thật.
- Kết luận giai đoạn D: artifact PASS, đánh giá PASS ở mức bằng chứng; ứng viên vượt baseline trên cả validation và retail test nhưng **NOT_APPROVED** cho production vì dữ liệu mô phỏng một lớp, chênh lệch validation/retail và cờ overfit, chưa có dữ liệu cửa hàng thật, chưa hoàn tất tích hợp DirectML/regression (giai đoạn E) và chưa rà soát giấy phép AGPL-3.0. Model production không đổi.

### Giai đoạn E · Tích hợp Windows và quyết định — PASS, candidate `NOT_APPROVED`

- **Regression:** **188 PASS, 0 FAIL, 0 lỗi, 0 bỏ qua** trong 213,92 giây (JUnit 213,803 giây) ở 24 tệp test, gồm Windows E2E, YOLO thật, ONNX CPU, kiểm thử logic provider/DirectML, phát hiện người, ByteTrack, POS mô phỏng/audit/webhook, evidence SHA-256, Customer Analytics, API/dashboard, bảo mật/quyền riêng tư và rào chắn production-vs-demo. JUnit: `.cache/cp09/check-g1-e-c41e5a4a5704489785b2a2ca8639cc5d/regression.xml`, SHA-256 `f97e4369b6aac7708ba786bcc0b6373cf05b51fa1ed4f7ea935eb74b5009c40b`; log `regression.txt`, SHA-256 `d84cc771bc40bbfb4de987845ca2b47af4983ffbc74c3b13b5553cfc9e384146`. Không có bài nào bị bỏ qua.
- **Xuất ONNX 384×640 cho ứng viên:** `training.windows eval02 g1-cand-wide --candidate cp09-5e059256317d --wide` PASS; ONNX 12.679.048 byte, SHA-256 `e8a4455d66ab2e3bfd322514be8e9ad6139a6f05a695b001dbcdbb421b8ff7c9`, cùng 5.040 anchor lớp person, sai lệch tuyệt đối tối đa so với PT 0,001160. [windows.json](g1-cand-wide/windows.json).
- **Benchmark provider tương đương:** 12 lượt xen kẽ, 3 lượt mỗi tổ hợp baseline/candidate × CPU 8 luồng/DirectML 8 thread, cùng 144 ảnh validation, 5 warmup, ONNX Runtime 1.24.4, input 1×3×384×640, tiền xử lý + NMS trên CPU, tắt CPU fallback của graph DirectML. Mỗi lượt DirectML chỉ có node `DmlExecutionProvider` (5 node); mỗi lượt CPU chỉ có `CPUExecutionProvider` (1.505 node); trace hash lưu trong [windows-providers-g1.json](windows-providers-g1.json). GPU: Intel UHD Graphics, driver 32.0.101.7092; CPU Intel i7-11850H; DirectML wheel SHA-256 `96642a78…`.
- **Accuracy ONNX vuông/ngang trên Windows validation (144 ảnh, 744 người):** baseline P/R/mAP50/mAP50–95 = 0,9011/0,8051/0,8739/0,6540; candidate = 0,9560/0,8750/0,9259/0,7462. Ở ngưỡng 0,35: baseline TP/FP/FN 529/10/215 (P 0,9814, R 0,7110); candidate 663/30/81 (P 0,9567, R 0,8911). Mọi lượt tích hợp đều đủ 12 frame, `bytetrack`, evidence khớp SHA-256: baseline 108 detection/9 track/9 POS mô phỏng/18 snapshot; candidate 139 detection/10 track/10 POS mô phỏng/20 snapshot.

| Model | Provider | p50 / p95 trung vị, ms | FPS trung vị | RSS MiB trung vị |
|---|---|---:|---:|---:|
| Baseline ONNX 384×640 | CPU 8 luồng | 32,050 / 38,020 | 30,099 | 376,25 |
| Baseline ONNX 384×640 | Intel UHD DirectML | 28,945 / 36,104 | 32,423 | 473,57 |
| Candidate ONNX 384×640 | CPU 8 luồng | 34,157 / 41,350 | 28,919 | 370,58 |
| Candidate ONNX 384×640 | Intel UHD DirectML | 27,658 / 31,795 | 35,567 | 468,70 |

- Chênh lệch trung vị candidate − baseline: CPU p95 +8,76%, FPS −3,92%; DirectML p95 −11,93%, FPS +9,70%. So với CPU 8 luồng trong lượt này, DirectML giảm p95 trung vị 5,0% ở baseline và 23,1% ở candidate. Biến động giữa 3 lượt lớn và đây không phải SLA; không kết luận nhanh hơn cho production. RSS DirectML cao hơn CPU 97,3 MiB (baseline) và 98,1 MiB (candidate); không lấy mẫu lại bộ nhớ GPU chuyên dụng/shared trong lượt này (số mẫu trước ở [windows-providers.json](windows-providers.json)).
- **Quyết định:** ứng viên `cp09-5e059256317d` **NOT_APPROVED** cho production. Lợi ích phát hiện người được xác nhận trên validation và retail test mô phỏng, nhưng dữ liệu chỉ có một lớp người, không có cảnh/hành vi cửa hàng thật; chênh lệch validation→retail và cờ `possible_overfit=true`; chưa rà soát giấy phép AGPL-3.0; đo DirectML/CPU mới ở 144 ảnh và biến động. Đánh giá trên cửa hàng thật và tỷ lệ sử dụng GPU là `NOT_VERIFIABLE`. Giữ nguyên `models/yolov8n.pt` (SHA-256 `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36`, 6.549.796 byte); không sửa cấu hình detector mặc định, không đưa ứng viên vào production. Muốn thử nghiệm phải chọn tường minh bằng `--model`/`model_path`; rollback bằng cách bỏ tùy chọn.
- **Việc tiếp theo:** chỉ cân nhắc pilot sau khi có dữ liệu cửa hàng được phép, quyết định giấy phép và kiểm thử trên phần cứng đích; nếu cần thêm training, ghi log `nvidia-smi`/GPU utilization trong job mới và không gửi trùng job hiện tại.

## Trạng thái kiểm chứng

| Nội dung | Kết quả ngày 27/12/2026 |
|---|---|
| Khôi phục CP08 | `D:\CF`, `main` sạch, origin `shirmtry/CF`. HEAD, origin/main, GitHub API và `ls-remote` cùng trả `d45820498cb7743a846e87d4f372ef71e55aef37` trước khi sửa |
| Khôi phục CP09-D | `main`, `origin/main` và `git ls-remote` trùng `c8794b73e86b9d77522bacb04452849590dc9f1a`. Đã xác minh các tổ tiên CP08, CP09-A/B/C. Hai README CP09 chưa được Git theo dõi ở D. Cả hai tệp cấu hình đã được theo dõi |
| Xác thực Kaggle | PASS. API xác nhận token hoạt động và danh tính trùng khớp |
| Quyền tài khoản | PASS. Đọc được notebook cá nhân và tạo được một job riêng tư |
| Quota GPU | PASS trước khi gửi (108.000 giây, đã dùng 0, đặt trước 0). Sau job CP09-G.1: đã dùng 601 giây, đặt trước 0, còn 107.399 giây |
| GPU Kaggle | PASS. Worker xác nhận Tesla T4, CUDA 13.0, `torch 2.11.0+cu130`, tổng 14.912 MiB / trống 14.807 MiB, ma trận `cuda:0` đúng. GPU utilization `NOT_VERIFIABLE` |
| Runtime | `COMPLETE`, `failure_message` trống. Quota dùng 601 giây; chờ ước tính ~2 giờ 18 phút, mốc `QUEUED→RUNNING` chính xác `NOT_VERIFIABLE` |
| Training | Job `cp09-5e059256317d` phiên bản 1, giới hạn 7.200 giây: 19/20 epoch, early stop, best epoch 14, `best.pt` SHA-256 `e084631d…`; `possible_overfit=true` theo luật đường cong |
| Kaggle GPU inference | PASS trên validation T4: candidate P/R/mAP50/mAP50–95 = 0,9608/0,8696/0,9256/0,7459 so với baseline 0,9015/0,8078/0,8754/0,6538. Windows retail test: 0,9487/0,8473/0,9202/0,7155 so với 0,9150/0,8168/0,8926/0,6698 |
| Windows GPU | PASS với graph ONNX baseline và candidate 384×640 trên Intel UHD qua DirectML (trace chỉ node DML) và [pipeline thử nghiệm](windows-pipeline-g.json); xem [benchmark G.1](windows-providers-g1.json). PyTorch Windows dùng CPU |
| Windows CPU | Đã đo baseline và candidate (PT/ONNX) trên validation + retail, cùng pipeline và evidence SHA-256; ứng viên `NOT_APPROVED` cho production |
| Regression trước CP09-E | 163/163 PASS trong 208,75 giây. 136 test trước CP09, 27 test CP09. Đã đối chiếu log và JUnit `.cache/cp09/check-5f0bf7ee2e59462ab84f2d7fed0ff8e7/regression.*`. Không có lỗi hay bỏ qua |
| Regression CP09-H/I | [180/180 PASS](../test-results.md) trong 208,85 giây, 0 lỗi, 0 bỏ qua. 136 test nền và 44 test CP09. Giữ nguyên trọng số và logic ứng dụng |
| Regression CP09-G | [188/188 PASS](../test-results.md) trong 198,92 giây ở `ea964ce`. Không có lỗi hoặc bỏ qua |
| Regression CP09-G.1 | [188/188 PASS](../test-results.md) trong 213,92 giây ở `dbc947b`; 0 lỗi, 0 bỏ qua. Bộ CP09 52/52 PASS ở từng giai đoạn A–D |
| Git | Khôi phục hai README tại `0ad9a3b`, xác thực `73b7157`, audit `488df3e`, đánh giá baseline `1c0d436`, xác thực CP09-G `cdd229e`, pipeline DirectML `9a38898`, theo dõi `ea964ce`. CP09-G.1: A `df921f4`, B `b76d0b4`, C `c5905c4`, D `dbc947b`; mỗi lần push đã đối chiếu SHA trên GitHub. [Lịch sử](../progress.md) |

### CP09-G · Xác minh job và tích hợp Windows

Kaggle đã nhận job lúc 15:53 UTC. API đọc lại đúng phiên bản 1, riêng tư, GPU bật, machine shape `NvidiaTeslaT4`. Mã script trùng khớp bản sinh từ `cdd229e`, SHA-256 `82651b2d80cd74b8a130e07fdbcd3d97afb5cebe412f5bbf5b56d22f4f26d577`. Script kiểm tra VRAM trống tối thiểu 6.144 MiB, nhân ma trận trên `cuda:0` và đồng bộ thiết bị trước khi cài gói, tải nguồn train/val và huấn luyện. Tập retail không được gửi vào job. Hàng đợi không chứng minh đã có GPU.

[ONNX Runtime 1.24.4 và SharedPipeline](windows-pipeline-g.json) dùng một session cho cả 144 JPEG validation và 12 frame video camera 0364, mỗi provider trong tiến trình riêng. Trace làm nóng chỉ có node thuộc provider đã chọn. CPU và DirectML cùng đạt 529 TP, 10 FP, 215 FN trên 744 người ở confidence 0,35. Trên video, cả hai cho 108 detection, 9 track ByteTrack, 9 lượt vào/ra vùng, 9 đối soát POS mô phỏng và 18 ảnh evidence khớp SHA-256. Mỗi lượt có DB mới. Tắt CPU fallback của graph DirectML, vẫn chạy letterbox và NMS trên CPU.

| Provider baseline | p95 suy luận, ms | FPS suy luận | p95 đến hết analytics, ms | Toàn bộ 12 frame gồm ghi ảnh và POS, giây |
|---|---:|---:|---:|---:|
| CPU 8 luồng | 32,871 | 37,499 | 43,970 | 5,6235 |
| Intel UHD DirectML | 33,337 | 34,024 | 41,355 | 6,6983 |

Một lượt mỗi provider, không dùng để cam kết hiệu năng trên video cửa hàng. Lần thử ban đầu dừng khi đọc số liệu vì chưa bật `record_frame_timings`. Đã bật cờ trong bài thử và chạy lại trong thư mục mới. Bản chưa hoàn tất được giữ riêng, không đưa vào bảng.

### Lịch sử CP09-E · Trước khi có đường dẫn chính xác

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
- Tại CP09-F, chỉ có kiểm thử ngoại tuyến cho phép nhân ma trận CUDA. Nếu runtime gián đoạn, giữ các tệp tải được tách khỏi model hợp lệ. Không tự gửi lại job.

## CP09-H/I · Đối chứng Windows trước khi tiếp tục G

Khi đo baseline tại `1c0d436` chưa có ứng viên. Bảng sau dùng cùng 144 ảnh validation với 744 người, FP32, batch 1 và đầu vào 640×640. [Dữ liệu lần đo vuông](win-f9a1-square/windows.json) · [Lần đo ngang](win-f9a1-wide/windows.json) · [Benchmark so sánh provider](windows-providers.json).

| Model | P | R | mAP50 | mAP50–95 | p50 / p95 ms | FPS | RSS MiB | TP / FP / FN |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A · YOLOv8n CPU | 0,9015 | 0,8078 | 0,8754 | 0,6538 | 42,766 / 57,300 | 22,567 | 300,50 | 534 / 11 / 210 |
| B · Fine-tune | — | — | — | — | — | — | — | — |
| C · ONNX CPU | 0,9015 | 0,8078 | 0,8754 | 0,6538 | 53,014 / 63,057 | 18,721 | 326,75 | 534 / 11 / 210 |
| D · ONNX fine-tune | — | — | — | — | — | — | — | — |

Các metric chỉ cho lớp person. P/R theo đường cong F1 của `val`. Ma trận TP/FP/FN dùng confidence 0,35, IoU NMS 0,45 và ghép từng hộp ở IoU 0,50. Phát hiện vật thể không có tập hữu hạn các hộp nền để tính TN. Tại ngưỡng ứng dụng, precision/recall thực tế cho hai bản vuông là 0,9798/0,7177. Không có validation loss từ phép đánh giá suy luận này.

Trong lượt Windows riêng cho ảnh ngang, PyTorch tự đệm đạt 33,530 / 43,681 ms và 28,870 FPS. ONNX 384×640 đạt 29,843 / 35,957 ms và 33,624 FPS, mAP50–95 0,654016. Cả hai đạt 529 TP, 10 FP, 215 FN ở ngưỡng ứng dụng. PyTorch vẫn chạy `val` vuông. Không gán mAP của bản vuông cho suy luận PyTorch ngang.

**Tích hợp baseline**. Bốn lần kiểm tra PyTorch và ONNX CPU với 12 frame đầu camera validation 0364 đều cho 108 detection, 9 track ByteTrack, 9 sự kiện mỗi loại vào/ra vùng và bắt đầu/kết thúc lượt, 9 phát hiện POS mô phỏng, 18 ảnh evidence xác minh SHA-256 mỗi lần. Dữ liệu là mô phỏng với vùng thử nghiệm toàn ảnh và POS trống. Không dùng test bán lẻ trong các phép đo mới. Không đánh giá chất lượng nghiệp vụ thu ngân hay thất thoát. Production giữ nguyên model, ByteTrack và luật POS.

**Đo riêng Intel UHD**. Ba lượt mỗi cấu hình theo thứ tự xen kẽ, cùng ONNX 384×640, ONNX Runtime DirectML 1.24.4, 5 lượt làm nóng, 144 ảnh mỗi lượt. Dùng cùng mã tiền xử lý, chạy graph và NMS trên CPU sau khi nhận kết quả. Tắt fallback CPU của graph DirectML và kiểm tra trace các node lúc làm nóng. Số đo không gồm đọc JPEG, tính metric, khởi tạo session hay pipeline cửa hàng. [Chi tiết và SHA-256 của trace](windows-providers.json).

| Provider | p50 / p95 trung vị, ms | FPS trung vị | RSS MiB | P / R | mAP50 / mAP50–95 |
|---|---:|---:|---:|---:|---:|
| CPU 8 luồng | 31,283 / 39,053 | 31,305 | 376,23 | 0,901103 / 0,805108 | 0,873896 / 0,654016 |
| CPU 4 luồng | 32,907 / 37,148 | 30,403 | 374,84 | 0,901103 / 0,805108 | 0,873896 / 0,654016 |
| Intel UHD DirectML | 29,059 / 35,467 | 33,752 | 474,64 | 0,901106 / 0,805108 | 0,873882 / 0,654083 |

DirectML có p95 trung vị thấp hơn 9,18% so với CPU 8 luồng **trong phép đo provider này**, RSS cao hơn 98,41 MiB. Cả 9 lượt cùng TP/FP/FN 529/10/215, precision 0,9814 và recall 0,7110 ở ngưỡng ứng dụng. Chênh lệch AP dưới 0,0001 và khoảng thời gian đo chồng lấn. Không kết luận độ chính xác tốt hơn. Một lượt DirectML riêng lấy bộ đếm Windows theo tiến trình tại frame 8, 56, 104, 144. Cả bốn mẫu đều dùng 80,76 MiB bộ nhớ GPU dùng chung, 0 byte chuyên dụng. Đây là mẫu sử dụng, không phải dung lượng tối đa hay đỉnh tuyệt đối. `.cache/cp09/providers/*-f1/` là lần thăm dò đã cắt hộp trước khi tính mAP. Đã loại các lượt này, sửa phép ghép trên hộp chưa cắt theo Ultralytics và chạy lại toàn bộ 9 lượt. Kết quả CPU sau sửa khớp cả 4 metric của `val`.

**Quyết định**. Chưa phê duyệt ứng viên hay thay đổi cấu hình. DirectML đáng thử nghiệm thêm trên phần cứng đích. Cần đo pipeline đầy đủ và đánh giá khả năng bỏ sót người trên dữ liệu cửa hàng được phép trước khi triển khai. [Đo hàng đợi và ghi evidence](windows-io.json) dùng tải mô phỏng riêng.

## Kết quả gốc trước CP09-E · Windows CPU và ONNX Runtime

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

Cả hai bản xuất đều đến từ [YOLOv8n pretrained COCO](https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt), 80 lớp. Nguồn model dùng [điều khoản Ultralytics YOLOv8](https://docs.ultralytics.com/models/yolov8/#what-license-does-yolov8-use), mặc định AGPL-3.0, có lựa chọn Enterprise. Giấy phép CC BY 4.0 áp dụng cho tập NVIDIA. Chưa xác minh điều kiện triển khai thương mại của dự án.

| Tệp dưới `models/` | Run đánh giá | Byte | SHA-256 |
|---|---|---:|---|
| `yolov8n.pt` | CP08, dùng lại nguyên vẹn | 6549796 | `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36` |
| `cp09/cpu01/yolov8n.onnx` | cpu01 | 12824182 | `f80c475dcb40e28560ab73fe67423189c0297c3579640511d381f7ffa7be36d7` |
| `cp09/cpu-wide01/yolov8n.onnx` | cpu-wide01 | 12756982 | `941a896dc8d9d9ed95b3d2be210eadb390bdfb6f79f5383caeafccf5802e2825` |
| `cp09/baseline-01/yolov8n.onnx` | xuất thử, vuông | 12824182 | `943fd05ab1f02c69a5719615654c025ab14483ace8d2f1b92b928508621af916` |
| `cp09/win-f9a1-square/yolov8n.onnx` | đo lại, vuông | 12824182 | `74807479cf865c87d36e20e7c51f147e3812899ffe78db1e5013fc26b708472d` |
| `cp09/win-f9a1-wide/yolov8n.onnx` | đo lại, ngang | 12756982 | `a3fa24fcb66917c44b1f76f21ce5a239f1926be3ed532944792d3a4173dbd22f` |

ONNX opset 17, FP32, NMS ngoài model. Đầu vào BCHW 1×3×640×640 hoặc 1×3×384×640. Đầu ra lần lượt 1×84×8400 và 1×84×5040. ONNX checker và CPUExecutionProvider đã chạy. Sai lệch tuyệt đối lớn nhất khi đối chiếu tensor thô trên một ảnh là 0,001801 và 0,001343, trong phép thử kết hợp `rtol=1e-4`, `atol=1e-3`. Tải lại model gốc, tái xuất, chọn model riêng cho lần thử và rollback theo [hướng dẫn](../../training/README.md). Không thay đường dẫn production.
