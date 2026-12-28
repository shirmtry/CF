# CP10-B · Model, Dataset and License Audit

Date: 2026-12-28 (UTC) · Scope: model provenance, dataset terms, third-party licenses, approval matrix. No training, no new export, no production model change. This is a technical/compliance audit, **not legal advice**; all legal conclusions require qualified counsel.

## 1. Verified provenance facts

| Item | Value | Verification |
|---|---|---|
| Production baseline weights | `models/yolov8n.pt` · 6,549,796 bytes · SHA-256 `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36` | Re-hashed locally; matches CP08/CP09 records |
| Baseline origin | `https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt` (COCO-pretrained, 80 classes) | Pinned in `training/sources.py:14-15`; re-download verified identical hash in CP09-F |
| Candidate weights | `models/cp09/cp09-5e059256317d/best.pt` · 6,478,826 bytes · SHA-256 `e084631d06ee62e85ad9daa481d921342fe68fd8422a07b1afc06a08664b56b6` | Re-hashed locally; matches `reports/cp09/cp09-5e059256317d.json` and `manifest.json` |
| Candidate run | Kaggle private job `cp09-5e059256317d` v1, Tesla T4, parent = baseline `yolov8n.pt` | `reports/cp09/cp09-5e059256317d.json`, `models/cp09/cp09-5e059256317d/manifest.json` |
| Candidate ONNX square 640×640 | 12,746,248 bytes · SHA-256 `ff09f06576c1213bf2d0f421657907b483b0a8348621bc65ee9c849486f13f29` | Re-hashed locally |
| Candidate ONNX wide 384×640 | 12,679,048 bytes · SHA-256 `e8a4455d66ab2e3bfd322514be8e9ad6139a6f05a695b001dbcdbb421b8ff7c9` | Re-hashed locally |
| ONNX export settings | opset 17, FP32, static batch 1, NMS outside model, exported on Windows CPU from verified PT | `training/windows.py:93-121`; `reports/cp09/README.md` |
| Dataset | NVIDIA PhysicalAI-SmartSpaces `MTMC_Tracking_2024`, revision `d38193be60906679124732a4be9a6516821e2bed` | `configs/cp09-sources.json`, `training/audit.py`, `reports/cp09/dataset-audit.json` |
| Dataset files | 16 files (9 MP4, 7 ground-truth), 2,554,929,848 bytes, SHA-256/size locked | `configs/cp09-sources.json`; verified in CP09 |
| Dataset splits used | train 384 images/3,304 boxes; val 144/744; held-out retail test 48/262; single class `person` | `reports/cp09/dataset-audit.json` |
| Training isolation | Private job; only train/val sent/downloaded; retail test excluded from job and model selection | `training/job.py:104-106`, `training/submission.py:24`, `training/prepare.py:144`, `reports/cp09/README.md` |

Model production configuration still points to `models/yolov8n.pt` (`Settings.yolo_model_path`); candidate is only reachable via explicit `--model`/`model_path` overrides. Both weight sets are outside Git (`.gitignore` excludes `/models/*`, `*.pt`, `*.onnx`).

## 2. License inventory (from installed metadata and locked sources)

| Component | Version | Declared license (verified) | Notes |
|---|---|---|---|
| Ultralytics (`ultralytics`) | 8.4.262 | **AGPL-3.0** (package metadata; classifier AGPLv3+) | Imported at runtime by `store_assistant/detection/yolo.py:95-101`; also used for training/eval/export tooling |
| `ultralytics-thop` | 2.2.7 | AGPL-3.0 (installed transitive) | Pulled by Ultralytics dependency resolution |
| `ultralytics-platform` | 0.2.24 | AGPL-3.0-only (installed transitive) | Pulled by Ultralytics dependency resolution |
| Pretrained `yolov8n.pt` & fine-tuned `best.pt` | v8.3.0 / CP09 run | Recorded as **AGPL-3.0** per Ultralytics model terms (`manifest.json` `model_license`) | Ultralytics documents AGPL-3.0 default plus an Enterprise licensing option; status of weights and network-service use needs counsel |
| PyTorch / torchvision | 2.16.0+cpu / 0.29.2 | Torch: `Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib`; torchvision BSD | Permissive; third-party notices in package |
| ONNX | 1.24.0 (`D:\CF\cache\cp09\onnx`, outside venv) | Apache-2.0 (metadata; LICENSE/NOTICE present) | Export/validation tooling only, not imported by app runtime |
| ONNX Runtime CPU | 1.32.0 (`D:\CF\cache\cp09\onnx`) | MIT | Benchmark/provider tooling, not in app runtime |
| ONNX Runtime DirectML | 1.24.4 (`D:\CF\cache\cp09\directml-1.24.4`) | MIT (wheel metadata; `onnxruntime/LICENSE` present) | DirectML is a Microsoft Windows component; redistribution/use terms of the DirectML component should be confirmed by counsel |
| NumPy | 2.4.6 | BSD-3-Clause + bundled 0BSD/MIT/Zlib/CC0 | Permissive |
| OpenCV (`opencv-python`) | 5.1.0.95 | Apache-2.0 (package; `LICENSE-3RD-PARTY.txt` included) | Wheel bundles FFmpeg/third-party codecs; third-party notices shipped in wheel |
| SciPy | 1.17.1 | BSD-3-Clause | Permissive |
| FastAPI / Pydantic / Uvicorn / Httpx / psutil / python-multipart | locked versions | MIT / MIT / BSD-3-Clause / BSD-3-Clause / BSD-3-Clause / Apache-2.0 | Permissive |
| pytest (dev) | 9.2.0 | MIT | Test-only |
| FFmpeg portable binary (`D:\CF\tools\ffmpeg\bin\ffmpeg.exe`) | 9.1 essentials (gyan.dev) | **GPLv3 build**: `--enable-gpl --enable-version3` plus bundled codecs (x264/x265/etc.) | External tooling only; app code uses OpenCV `CAP_FFMPEG` (`ingestion/frame_source.py:169`), not this binary directly. If distributed with the product, GPL obligations apply |
| NVIDIA dataset `MTMC_Tracking_2024` | revision `d38193be…` | **CC BY 4.0** | Attribution required when sharing data/adaptations; converted dataset kept outside Git in `.cache/cp09/` |
| Project source code | repository | **No project LICENSE file found** | Ownership/license terms for the repository itself are undeclared; review before distribution |

No license files exist at the repository root or project tree (searched `LICENSE*`, `NOTICE*`, `COPYING*` excluding `.venv`, `.cache`, `data`, `logs`). Third-party licenses are present inside installed packages.

## 3. Dimension 1 — Technical model quality

Evidence from CP09 (reports and locally verified hashes; not re-trained/re-evaluated in CP10-B):

- **Baseline `yolov8n.pt`** on NVIDIA simulated data: val P/R/mAP50/mAP50-95 = 0.9015/0.8078/0.8754/**0.6538**; retail test = 0.9150/0.8168/0.8926/**0.6698**. Windows ONNX wide: val mAP50-95 0.6540.
- **Candidate `best.pt`**: val = 0.9608/0.8696/0.9256/**0.7459**; retail test = 0.9487/0.8473/0.9202/**0.7155**. Windows ONNX wide: val mAP50-95 0.7462.
- Candidate beats baseline by +0.0921 mAP50-95 (val) and +0.0457 (retail), with +0.0305 recall on retail; at operating confidence 0.35 on val it increases false positives (33 vs 11) and reduces FN (84 vs 210).
- **Caveats**: validation→retail mAP50-95 drop of −0.0304; `possible_overfit=true` (epoch 14 best, final epoch 19 metrics/losses trigger rule); training stopped early at 19/20; small dataset (384 train images) and single class; PT/ONNX parity verified (max abs diff ≈ 0.001); ONNX/DirectML provider traces verified for 12 interleaved runs on Intel UHD + CPU, with large run-to-run variance and no store-hardware SLA.
- **Unverified**: real store accuracy, GPU utilization of Kaggle job, sustained FPS/multi-camera throughput, performance on target pilot hardware.

Technical quality is **promising on simulated data**, not sufficient to approve production replacement. Candidate remains `NOT_APPROVED`.

## 4. Dimension 2 — Data representativeness

- Dataset is **synthetic simulation** (`synthetic: true`; NVIDIA PhysicalAI-SmartSpaces 2024), not real store footage. Scenes are warehouse/retail-like simulation with 3D human figures.
- Only annotation is a `person` bounding box. There are **no labels for cashier vs customer, queue/line state, POS transactions, dwell roles, occlusion/crowding ground truth, or store layout**.
- Split composition: train 4 cameras/scenes, val 3 cameras/scenes, retail test 1 scene with 2 cameras (48 images, 262 persons); distribution shift between splits; small boxes are ~46% of val vs ~20% train; clipped boxes, background frames, some near-duplicates within splits. One retail view has column occlusion.
- Conversion: uniform temporal sampling, 1920×1080 → 960×540 JPEG q95, MOT → YOLO normalized boxes; IDs/world coordinates not learned.
- **Conclusion**: dataset supports person-detector debugging and relative model comparison; it does **not** establish store-level Customer Analytics or POS Audit accuracy, and is not representative for pilot acceptance thresholds (to be defined in CP10-E with authorized store data).

## 5. Dimension 3 — Legal permission

Status: **`LEGAL_REVIEW_REQUIRED`** for pilot/commercial deployment. Issues for counsel:

1. **Ultralytics AGPL-3.0**: `ultralytics` (8.4.262), `ultralytics-thop`, `ultralytics-platform` are AGPL-3.0/AGPL-3.0-only; baseline and candidate weights are recorded as AGPL-3.0 per Ultralytics terms. AGPL §13 covers network interaction with modified versions; distribution/offer of the application with AGPL components has source-availability implications. Ultralytics offers a commercial Enterprise license — whether an Enterprise license is required for a closed-source/internal store deployment, or whether AGPL compliance is acceptable, is a legal decision outside this audit. No conclusion is asserted here.
2. **CC BY 4.0 dataset**: permits commercial use and adaptations with attribution; requires credit to NVIDIA/PhysicalAI-SmartSpaces, link to license, indication of changes, retention of notices, no endorsement implication, no additional restrictions. Whether weights fine-tuned on the dataset are "adaptations" subject to CC BY attribution is a legal question; we do not assert an answer. Converted dataset is not in Git; if redistributed, include attribution and change description.
3. **FFmpeg / OpenCV**: external FFmpeg 9.1 binary is a GPLv3 build (`--enable-gpl --enable-version3`); the app uses OpenCV's bundled FFmpeg via `CAP_FFMPEG`. Distribution of GPL/LGPL components may impose obligations; whether the binary is shipped with the pilot system must be decided and reviewed. Do not redistribute external FFmpeg without compliance review.
4. **ONNX Runtime / DirectML**: wheel metadata MIT; DirectML is a Microsoft Windows component whose terms should be confirmed for redistribution. Not redistributed by this repo.
5. **Project code license**: repository has no LICENSE file; ownership and distribution terms are undefined — review before handing code/weights to a store or third party.
6. **Privacy law**: real customer/staff footage and POS data trigger consent/notice/retention obligations (store-specific; CP10-E).

No legal permission is established for commercial deployment. Pilot use of the **production baseline** may proceed only under owner authorization and privacy review; candidate requires the same plus model-specific approval.

## 6. Dimension 4 — Commercial deployment readiness

**NOT READY.** Blocking factors: unresolved AGPL-3.0/FFmpeg/project-license questions; no real-store validation of accuracy, performance, or reliability; candidate not approved; privacy/retention consent not established for a site; deployment hardening and integration readiness controls still being completed (CP10-C/D/E). Technical metrics on simulated data do not justify commercial deployment.

## 7. Model approval matrix

Legend:
- `PRODUCTION_BASELINE` — unchanged default production model; may remain as current baseline only.
- `CANDIDATE_NOT_APPROVED` — candidate evidence exists but gates are unmet; no production replacement authorized.
- `PILOT_ELIGIBLE` — gate for controlled pilot use (not granted by this report; separate owner decision required).
- `NOT_VERIFIABLE` — evidence insufficient to decide (for example no real-store data or no legal determination).

| Model / decision | Approval status | Technical quality | Data representativeness | Legal permission | Commercial deployment readiness |
|---|---|---|---|---|---|
| `models/yolov8n.pt` (production baseline) | **`PRODUCTION_BASELINE`** (unchanged) | Verified on simulated val/retail (mAP50-95 0.6538/0.6698); local real-image inference works | Partial: COCO real images, generic; not store-validated | `LEGAL_REVIEW_REQUIRED` (AGPL-3.0 weights + Ultralytics dependency; repo license absent) | NOT READY pending legal review + store validation; stays default |
| Candidate `cp09-5e059256317d` PT/ONNX | **`CANDIDATE_NOT_APPROVED`** | Better on simulated data (0.7459/0.7155); `possible_overfit=true`; ONNX parity; DirectML/CPU measured | **Insufficient**: synthetic, single class, no real store scenes/labels | `LEGAL_REVIEW_REQUIRED` (derivative of AGPL-3.0 weights; CC BY 4.0 data) | NOT READY; no production replacement |
| Candidate pilot eligibility (`PILOT_ELIGIBLE` gate) | **`CANDIDATE_NOT_APPROVED`** — not `PILOT_ELIGIBLE` | Simulated improvement is necessary but not sufficient | No authorized real-store evaluation; no queue/POS labels | No license decision yet | Not eligible until gates below pass and owner explicitly approves pilot use |
| Real-store accuracy / representativeness of either model | **`NOT_VERIFIABLE`** | — | No real store data | — | Cannot validate acceptance criteria |
| Legal permission for AGPL/FFmpeg/dataset use | **`NOT_VERIFIABLE`** (`LEGAL_REVIEW_REQUIRED`) | — | — | Counsel decision required | Blocks commercial deployment and candidate pilot without clearance |
| Production replacement of baseline by candidate | **`CANDIDATE_NOT_APPROVED`** | — | — | — | Not authorized in CP10 |

### Gates required before candidate can be labeled `PILOT_ELIGIBLE` (none met yet)

1. Authorized real-store camera/POS data collected under the CP10-E protocol and evaluated against owner-approved thresholds (CP10-E/F).
2. Written license determination covering Ultralytics AGPL-3.0 vs Enterprise, weights, FFmpeg/OpenCV, DirectML, and dataset attribution (legal counsel) — or a compliant licensing plan.
3. Deployment hardening controls PASS (CP10-C) and integration readiness PASS where testable, with real-device items clearly tracked as verified or `NOT_VERIFIABLE` (CP10-D).
4. Privacy/legal review completed with notices, retention, access controls, and human-review workflow approved for the pilot site (CP10-E).
5. Explicit owner decision authorizing controlled pilot use of the candidate only; production replacement remains separately prohibited until a future approval.

## 8. Checkpoint B result

- Audit complete: provenance hashes verified; licenses inventoried from installed metadata/source; dataset terms and training/export provenance documented.
- Candidate classification: `CANDIDATE_NOT_APPROVED`; pilot eligibility not granted; legal status `LEGAL_REVIEW_REQUIRED` / `NOT_VERIFIABLE` until counsel decides.
- Production model unchanged; no training, no new export, no Kaggle access.
