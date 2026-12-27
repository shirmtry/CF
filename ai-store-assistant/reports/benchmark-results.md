# Benchmark results (2026-12-27)

Environment: Windows 10.0.26100, Python 3.11.9 (`D:\CF\tools\python311`), venv `D:\CF\ai-store-assistant\.venv`, CPU-only `torch 2.16.0+cpu` (`cuda=False`), `ultralytics 8.4.262`, `numpy 2.4.6`, `scipy 1.17.1`, `opencv-python 5.1.0.95`, SQLite WAL with `synchronous=NORMAL`. All temporary benchmark DB/evidence files were created under `data/benchmarks/bench_*` on `D:` and removed after each run.

Commands:

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m store_assistant.benchmarks.benchmark --frames 120 --fps 15 --detector synthetic
.\.venv\Scripts\python.exe -m store_assistant.benchmarks.benchmark --frames 10 --fps 15 --detector yolo --model models\yolov8n.pt
```

## 1. Synthetic pipeline benchmark (120 frames, 640×360, scripted detector)

| Metric | Value |
|---|---|
| Wall time (pipeline + SQLite/evidence writes) | 4.010 s (30–52 FPS across runs; storage commit latency varies on Windows) |
| Pipeline-reported FPS | 32.0–56.8 FPS |
| Per-frame processing p50 | 0.94 ms |
| Per-frame processing p95 | 1.72 ms (target ≤ 50 ms → PASS) |
| Per-frame processing max | 434.7 ms (single SQLite/OS scheduling outlier) |
| Detection total | 0.66 ms (scripted detector) |
| Tracking total (ByteTrack) | 262.8 ms |
| Analytics total | 1.75 ms |
| Tracks / events / evidence | 1 track / 6 events / 2 evidence snapshots |

Note: per-frame timing measures source read + detect + track + analytics; wall time additionally includes SQLite commits, evidence JPEG writes and run upserts. After switching SQLite to `synchronous=NORMAL`, observed wall throughput improved from ~24–30 FPS to ~30–52 FPS; storage commit latency on this `D:` drive remains the dominant source of variance.

## 2. YOLO CPU benchmark (10 frames, 640×360 synthetic blank frames, warm model)

| Metric | Value |
|---|---|
| Warmup | 1 inference outside measured run (model load + torch init ≈ 15 s once) |
| Wall time | 1.045 s (9.6 FPS) |
| Pipeline-reported FPS | 11.2 FPS |
| Per-frame p50 | 70.9 ms |
| Per-frame p95 | 88.9 ms (target ≤ 50 ms → **FAIL on CPU**) |
| Detection total | 671.3 ms for 10 frames |
| Tracking / analytics total | 0.6 ms / 0.1 ms |
| Detections / tracks | 0 (blank frames) |

The YOLO benchmark measures CPU inference on blank synthetic frames (a lower bound for scene complexity). On real video, the integration test (`tests/test_integration.py::test_real_yolo_pipeline_on_sample_video`) runs `yolov8n.pt` on a 3-frame clip built from the Ultralytics sample image and verifies detection/tracking/evidence end-to-end (4 persons detected on the still image in pre-check).

## 3. Conclusions

- Tracking/analytics/SQLite pipeline overhead is small: p95 ~1–2 ms per frame excluding inference; synthetic throughput exceeds the 15 FPS target.
- YOLOv8n on CPU is ~11 FPS warm at 640×360, below 15 FPS / 50 ms p95. For real multi-camera or 15+ FPS deployments, use CUDA-enabled torch on a GPU, a smaller/quantized model, or frame sampling (e.g. process every 2nd–3rd frame with ByteTrack prediction filling gaps).
- CUDA was unavailable in this environment; no GPU claim is made.
