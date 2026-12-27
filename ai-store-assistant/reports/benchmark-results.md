# Benchmark results (2026-12-27)

## CP09 · Windows validation on NVIDIA simulated scenes

This baseline section covers the original YOLOv8n weights and their exports. The [CP09-G pipeline check](cp09/windows-pipeline-g.json) also ran the same ONNX graph in a dedicated CPU session and a dedicated DirectML session through ByteTrack, simulated POS auditing and evidence storage. See the [CP09 report](cp09/README.md) for accuracy, confusion counts, model sizes and hashes. Across [previous runs](cp09/windows-repeat.json) combined with the original [square](cp09/windows-baseline.json) and [wide](cp09/windows-wide.json) reports, verified median p50/p95/FPS values were 34.333/44.259/28.560 for auto-padded PyTorch, 50.913/60.807/19.478 for square ONNX and 30.527/38.574/32.276 for wide ONNX.

The new [square](cp09/win-f9a1-square/windows.json) and [wide](cp09/win-f9a1-wide/windows.json) runs used Ultralytics 8.4.262 and ONNX Runtime CPU 1.32.0. Each process measured 144 validation images after five warmups, batch one, FP32, person class, confidence 0.35 and NMS IoU 0.45. Single-run numbers exclude image reads, tracking and evidence. Each backend also passed a separate 12-frame integration check on camera 0364. The retail test set was excluded.

| CPU inference | p50 ms | p95 ms | FPS | RSS MiB | TP / FP / FN at IoU 0.50 |
|---|---:|---:|---:|---:|---:|
| PyTorch 640×640 | 42.766 | 57.300 | 22.567 | 300.50 | 534 / 11 / 210 |
| ONNX 640×640 | 53.014 | 63.057 | 18.721 | 326.75 | 534 / 11 / 210 |
| PyTorch auto-padding | 33.530 | 43.681 | 28.870 | 293.77 | 529 / 10 / 215 |
| ONNX 384×640 | 29.843 | 35.957 | 33.624 | 306.66 | 529 / 10 / 215 |

### Controlled CPU and Intel UHD comparison

[Nine runs](cp09/windows-providers.json) used the same wide ONNX file and ORT 1.24.4 with a shared preprocessing and NMS implementation. Reported figures are medians of three passes. The graph ran on a single provider per process, verified by warmup traces. Timers cover letterboxing through returned boxes. Accuracy evaluation, image reads and profiling are outside the timers. The CPU validation values reproduced Ultralytics `val` for this export.

| Execution provider | p50 ms | p95 ms | FPS | RSS MiB | mAP50–95 |
|---|---:|---:|---:|---:|---:|
| CPU 8 threads | 31.283 | 39.053 | 31.305 | 376.23 | 0.654016 |
| CPU 4 threads | 32.907 | 37.148 | 30.403 | 374.84 | 0.654016 |
| DirectML / Intel UHD | 29.059 | 35.467 | 33.752 | 474.64 | 0.654083 |

DirectML reduced median p95 by 9.18% relative to the eight-thread control in this series. The ranges overlap. All nine runs produced 529 true positives, 10 false positives and 215 misses on 744 labeled people. A separate Windows per-process GPU memory pass sampled 80.76 MiB shared and 0 MiB dedicated four times. No CUDA, end-to-end GPU deployment or model quality improvement is claimed.

[Queue and evidence](cp09/windows-io.json) were separate simulations. A queue with capacity 8, producer interval 2 ms and consumer delay 3 ms consumed 219/300 frames and dropped 81. Queue p95 was 19.780 ms. The reader shut down with zero pending frames. For 30 synthetic 640×360 snapshots, JPEG plus SQLite write p50/p95 was 152.462/286.997 ms. Read p95 was 3.352 ms. This stress test does not predict camera drop rates.

## CP08-E Windows verification

Two new full runs used the benchmark in `004cfb2b679eea6832519d2141f0c3e71760a2ae`. The [three JSON reports](cp08-benchmark-20261227.json) are in time order, including the original CP08 run. All three used Python 3.11.9, 16 logical CPUs, torch 2.16.0+cpu, 640×360 input and no CUDA. The tables farther down describe the earlier runs.

| Metric | Original 09:45 UTC | 13:23 UTC | 13:26 UTC |
|---|---:|---:|---:|
| Scripted p50 / p95 (ms), 60 frames | 0.955 / 1.165 | 0.939 / 1.227 | 0.911 / 1.121 |
| Scripted wall FPS | 29.31 | **12.49** | 40.22 |
| YOLOv8n CPU p50 / p95 (ms), 60 frames after warmup | 51.622 / **61.328** | 30.333 / 36.848 | 25.998 / 33.584 |
| YOLO wall FPS | 16.33 | 25.45 | 28.77 |
| YOLO process CPU / final RSS (MiB) | 747.2% / 305.04 | 723.9% / 323.93 | 700.6% / 323.76 |
| Queue consumed / dropped, 300 produced | 221 / 79 | 222 / 78 | 223 / 77 |
| Queue p95 (ms) | 19.667 | 19.810 | 20.035 |
| 30 snapshots, write + DB / read p95 (ms) | 534.103 / 2.956 | 485.808 / 19.859 | 491.999 / 33.634 |
| Stability over 600 frames (FPS) | 126.29 | 122.56 | 114.55 |
| RSS / Python growth after warmup (MiB) | 0.00 / +0.022 | +0.03 / +0.021 | +0.01 / +0.021 |

**Performance verdict.** The scripted p95 passed the 50 ms target on all three runs. The original YOLO CPU result exceeded 50 ms. Both new measurements fell below it. All YOLO runs used a real model with synthetic frames and zero people detected. This workload cannot establish a sustained latency bound for a store. Process CPU is expressed relative to one core. The 13:23 scripted run missed 15 wall FPS and had a maximum frame time of 612.423 ms. The per-frame timer stops after analytics, while wall time includes evidence writes and SQLite work.

All five local sections completed without reported errors in both new runs. In all three runs the queue peaked at 8/8, drained and shut down cleanly. The stability check passed with 12 samples at 50-frame intervals and two evidence images per run. RSS growth stayed below 25 MiB and traced growth below 8 MiB. A 600-frame run gives limited evidence about longer operation. RTSP remains `NOT_VERIFIABLE`.

### Reproduce the verification

Run from `D:\CF\ai-store-assistant` using a fresh output folder for each pass.

```powershell
. D:\CF\tools\env.ps1
$run = Join-Path $PWD ('.cache\cp08-' + [guid]::NewGuid().ToString('N'))
$env:STORE_ASSISTANT_DATA_DIR = Join-Path $run 'data'
$env:STORE_ASSISTANT_LOG_DIR = Join-Path $run 'logs'
$env:STORE_ASSISTANT_CONFIG_DIR = Join-Path $run 'config'
$env:STORE_ASSISTANT_YOLO_DEVICE = 'cpu'
.\.venv\Scripts\python.exe -m store_assistant benchmark --suite full --frames 60 --queue-frames 300 --evidence-snapshots 30 --stability-frames 600 --output (Join-Path $run 'full.json')
```

| Local source under `.cache` | SHA-256 of the original bytes |
|---|---|
| `benchmarks/cp08-full.json` | `342a6e2473d5daa64fbfcf1b202d59d7c2f2553c2423281caa64f5fa0f445a1a` |
| `cp08-20261227-2021/cp08-full.json` | `f95bbd0209b75326b0f100a03bae9e88f78ec449ceac0e7a5bf00e2146e174df` |
| `cp08-20261227-2021/cp08-repeat.json` | `0af79fc22fed4da2d900230e01a3f44e8f1aa4017ef646af426cdb255a9a37a1` |

## Historical CP06 measurements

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

---

# CP08 original run (2026-12-27, 09:45 UTC)

The following command is the historical invocation. Use the new folder procedure above for any rerun to preserve the original JSON.

Command (Windows-native, all temp data under `data/benchmarks/bench_*` on `D:` and removed after run):

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m store_assistant.benchmarks.benchmark --suite full `
  --frames 60 --queue-frames 300 --evidence-snapshots 30 --stability-frames 600 `
  --output D:\CF\ai-store-assistant\.cache\benchmarks\cp08-full.json
```

Environment: Windows 10.0.26100, Python 3.11.9, 16 logical CPUs, `torch 2.16.0+cpu`, **`torch.cuda.is_available() = False`** (CUDA not available; no CUDA claim), `psutil` resources, `opencv-python 5.1.0`. Raw JSON is kept in ignored cache `ai-store-assistant\.cache\benchmarks\cp08-full.json`.

## 4. Synthetic shared pipeline (60 frames, 640×360, scripted detector) — **SIMULATION**

| Metric | Value |
|---|---|
| Wall time / throughput | ~29.3 FPS (`frames_per_second = 29.31`) |
| Per-frame p50 / p95 / max | 0.955 ms / 1.165 ms / 2.682 ms |
| Detection / tracking / analytics totals | 0.286 ms / 6.282 ms / 0.921 ms (scripted demo detector) |
| RSS after run | 249.0 MB |
| Process CPU time during run | 3.8% of one core-equivalent (single-process CPU time ÷ wall) |
| 50 ms p95 target | PASS for synthetic pipeline only |

This is **synthetic** throughput (scripted detector + synthetic frames); it says nothing about real YOLO inference latency.

## 5. YOLOv8n CPU inference (60 frames, 640×360 synthetic frames, warm model, CPU) — **REAL INFERENCE, CPU**

| Metric | Value |
|---|---|
| Device | `cpu` (`torch 2.16.0+cpu`, CUDA false) |
| Wall throughput | 16.33 FPS |
| Per-frame p50 / p95 / avg / max | 51.6 ms / **61.3 ms** / 52.5 ms / 80.1 ms |
| Detection total | 3072.3 ms (60 frames, ~51.2 ms/frame) |
| Detections / tracks | 0 / 0 (frames contain a synthetic drawn box, not a real person — accuracy is not measured here; real-image verification is in `tests/test_integration.py::test_real_yolo_pipeline_on_sample_video`) |
| RSS after run | 305.0 MB |
| Process CPU utilization | 747% (PyTorch multi-threaded CPU; CPU time can exceed wall time) |
| 50 ms p95 target | **NOT MET on CPU** for this 640×360 workload (p95 ≈ 61.3 ms) |

The 50 ms p95 target is **only** demonstrated for the synthetic pipeline. Real YOLOv8n CPU inference on this host measures ~51.6 ms p50 / ~61.3 ms p95 (around 16 FPS) at 640×360; it is not claimed to meet 50 ms. CUDA is not claimed because `torch.cuda.is_available()` is false.

## 6. Bounded frame queue (300 frames, 500 FPS paced producer, 3 ms consumer delay, queue size 8) — **SIMULATION**

| Metric | Value |
|---|---|
| Frames produced / consumed / dropped (drop-oldest) | 300 / 221 / 79 |
| Max queue depth / queue maxsize | 8 / 8 (bounded) |
| Queue latency p50 / p95 | 18.0 ms / 19.7 ms |
| Consumer loop p95 | 3.69 ms |
| Wall / throughput | 0.750 s / ~295 FPS consumed |
| RSS delta | 0.0 MB |
| Clean shutdown | true (reader thread stopped, queue drained) |
| CPU utilization | 41.7% |

Dropped frames are expected with drop-oldest when the consumer (3 ms delay) is slower than the paced producer; memory stays bounded by `queue_size`.

## 7. Evidence export (30 snapshots, 640×360 JPEG + SHA-256 + SQLite metadata) — **SIMULATION**

| Metric | Value |
|---|---|
| Snapshot write+DB p50 / p95 | 153.1 ms / 534.1 ms (large variance from D: storage/OS write latency) |
| Read (DB + JPEG file) p50 / p95 | 2.63 ms / 2.96 ms |
| Bytes per snapshot (avg) / total | 12.5 KB / 373.8 KB |
| RSS after | 305.1 MB |

## 8. Long-running stability & memory growth (600 frames, 640×360, scripted detector) — **SIMULATION**

| Metric | Value |
|---|---|
| Frames processed / status | 600 / completed |
| Throughput | 126.3 FPS |
| Per-frame p50 / p95 | 1.50 ms / 1.75 ms |
| RSS growth after warmup | 0.0 MB |
| Python traced growth after warmup | +0.022 MB (tracemalloc cap; peak 1.367 MB) |
| Evidence stored / evidence dir / DB size | 2 files / 5.1 KB / 176 KB |
| Memory growth check | OK (thresholds: RSS +25 MB, traced +8 MB) |
| Samples collected | 12 (every 50 frames) |

The stability run uses bounded evidence (per-track cap), bounded events (finalize at end), bounded queue, and no per-frame accumulation except timing samples; observed Python traced growth is ~0.02 MB over 600 frames.

## 9. RTSP ingestion — **NOT_VERIFIABLE**

No real RTSP URL/permitted endpoint exists in this environment, and the project rules forbid connecting to a camera without explicit permission. Actual RTSP ingestion performance, reconnect timing against a real network interruption and real-network FPS therefore remain **NOT_VERIFIABLE** on this host. Camera lifecycle (timeouts, reconnect/backoff, decode failures, lost-source error, bounded queue, clean shutdown) is covered by mocked-capture tests in `tests/test_cp08_camera.py`.

## 10. CP08 conclusions

- Synthetic pipeline p95 ≈ 1.2 ms and real YOLOv8n CPU p95 ≈ 61.3 ms are **separate** results; only synthetic is below the 50 ms target.
- Bounded queue caps memory/depth (max depth 8, RSS delta 0.0 MB) with drop-oldest and records p50/p95 latency.
- Long stability run shows flat RSS and ~0.02 MB traced growth; evidence count stays bounded (2).
- CUDA is not available (`torch 2.16.0+cpu`), so no GPU claim is made.
- Real RTSP performance is unmeasured (`NOT_VERIFIABLE`) without an authorised endpoint.
