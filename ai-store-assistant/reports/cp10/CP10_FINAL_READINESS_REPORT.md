# CP10 · Final Real-Store Readiness Report

Date: 2026-12-28 (UTC) · Branch: `cp10/real-store-readiness` (not merged to `main`) · Base `main`/`origin/main` = `3a6a3aa3b6dddbac8d963b86ab1557f7a4627f28` · Checkpoints A–E committed/pushed (`c7475bb`, `82b48e0`, `a138834`, `bdc5707`, `726bfc4`).

## 1. Explicit GO/NO-GO recommendation

# **`NOT_READY`** (NO-GO for real-store pilot go-live today)

Engineering work for CP10 is complete and the local Windows regression is fully green, but the pilot entry gates remain open:

- **Legal/license**: `LEGAL_REVIEW_REQUIRED` (Ultralytics/YOLOv8 AGPL-3.0, FFmpeg GPLv3 build, CC BY 4.0 dataset attribution, missing project LICENSE, DirectML terms).
- **Real-world validation**: real RTSP camera, real POS feed, and store-level accuracy/performance are all `NOT_VERIFIABLE` (no authorized hardware/data).
- **Privacy**: site privacy notice/legal review and owner written authorization are not complete.
- **Deployment host controls**: current shared workspace ACLs are FAIL (`Authenticated Users: Modify`); host disk encryption is `NOT_VERIFIABLE`; automatic backup scheduling and crash auto-restart are not configured.
- **Pilot scope gap**: queue count / queue wait-time acceptance metrics have no corresponding MVP queue analytics implementation.
- **Candidate model**: `CANDIDATE_NOT_APPROVED`; production baseline unchanged.

**Path to controlled pilot:** close the prerequisites in §7 on the pilot host; then re-run `scripts\verify-deployment.ps1`, `scripts\install.ps1` clean validation and the real-device probe/test sequence. With those gates closed in writing, the release can be re-labeled `READY_FOR_CONTROLLED_PILOT` without architectural rework. A pilot GO — when granted — does **not** approve the candidate model for production and does **not** authorize production model replacement.

## 2. Completed capabilities (verified)

| Area | Evidence |
|---|---|
| Repository inventory & gap analysis | `reports/cp10/CP10_A_SYSTEM_INVENTORY.md`; baseline 188/188 PASS before changes |
| Model/dataset/license audit & approval matrix | `reports/cp10/CP10_B_MODEL_DATA_LICENSE_AUDIT.md`; provenance hashes re-verified |
| Windows deployment hardening | `reports/cp10/CP10_C_WINDOWS_DEPLOYMENT_HARDENING.md`; `scripts/install.ps1`, `verify-deployment.ps1`, `harden-permissions.ps1`, `rollback.ps1`; clean isolated install + hardened ACL PASS; idempotent re-install PASS; demo 20 frames PASS |
| Application hardening | Env finite/bounds validation, disk capacity guard, model SHA-256 readiness check, POS receipt retention pruning, additive DB migrations (v2→v4 tested, project DB migrated v3→v4), schema-version guard |
| Log safety | Sanitized rotating handler shared by app + uvicorn loggers (`log_config=None`); token/password redaction verified across rotated files; stdout/stderr rotation in `start.ps1` |
| Network exposure | Default loopback; non-loopback refused without `-AllowNetworkExposure` + API key; listener/ACL/firewall checks in `verify-deployment.ps1` |
| Camera integration readiness | Timestamp monotonic clamp + regression counter; duplicate-frame observability; nested `source_stats`; one decode/one inference tests; concurrent multi-stream isolation test; FD/thread cleanup tests; mock E2E PASS; real camera `NOT_VERIFIABLE` |
| POS integration readiness | Signature/auth, idempotency, duplicate/upsert, out-of-order arrival, timezone/schema/limits, retry `503`/`Retry-After`, invalid payload handling verified; neutral human-review states (`pending_review`/`reviewed`/`dismissed`/`escalated`) + immutable `finding_reviews` audit trail + API endpoints; real POS `NOT_VERIFIABLE` |
| Pilot preparation | `reports/cp10/CP10_E_REAL_STORE_PILOT_PLAN.md`: scope, camera/placement/zones/POS mapping, hardware/network/disk/retention, privacy/access/deletion, human review, incident response, rollback, PROPOSED owner-approval thresholds, authorized-data annotation protocol |
| Real-device claims | Explicitly separated: mock/local E2E PASS vs real camera/POS/Telegram `NOT_VERIFIABLE`; no fabricated connectivity |

## 3. Test results (Windows-native, final state)

Command: `. .\scripts\cp09-env.ps1; .\.venv\Scripts\python.exe -m pytest -o addopts= -q --junitxml=...\regression.xml` from `D:\CF\ai-store-assistant`.

| Metric | Result |
|---|---|
| Total collected/passed | **204 passed, 0 failed, 0 errors, 0 skipped** |
| Duration | 285.49 s (JUnit 284.880 s) |
| Test files | 26 |
| Previous baseline | 188 passed (CP08/CP09) — preserved |
| New CP10 tests | +8 `test_cp10_hardening.py` (deployment/security/migration/log/hash/POS retention) and +8 `test_cp10_integration.py` (camera timestamps/duplicates/decode/inference/isolation/FD + POS review/ordering) |
| JUnit artifact | `.cache\cp10\final-1f3ec94fd3f5\regression.xml` SHA-256 `faa13c1d90c69019cd26ebda3789d4860b656c605dba8e81beb8c853f8577084` (outside Git) |
| Log artifact | `.cache\cp10\final-1f3ec94fd3f5\regression.txt` SHA-256 `8b02be28ebd912ec49cc4bab773e1243b04ee49c4791de20168733c7c5498710` |
| Affected suites along the way | 62 passed (CP09/readiness), 40 passed (E2E/privacy/readiness/ops/API/CLI/hardening), 65 passed (camera/POS/pipeline/DB/API/CP10), 16 passed (docs checks) |
| PowerShell syntax | All `scripts\*.ps1` parse OK |
| Clean isolated install | `install.ps1 -HardenPermissions` in `.cache\cp10\fresh-72c9a4ac81`: exit 0, 47 pinned packages, weights hash PASS, DB PASS, ACL PASS (data/evidence/db/logs), verification PASSED; re-run idempotent PASS; fresh venv smoke PASS (Python 3.11.9, torch 2.16.0+cpu, ultralytics 8.4.262, FastAPI 0.168.5, OpenCV 5.1.0; demo 20 frames completed simulation) |
| Main workspace verification | `verify-deployment.ps1` → Python checks PASS; ACL checks **FAIL** on data/evidence/db/logs (inherited `NT AUTHORITY\Authenticated Users: Modify`); `.env` absent NOT_VERIFIABLE; firewall profiles enabled PASS; exit 1 (expected, documented) |

## 4. Integrity and security checks

| Check | Result |
|---|---|
| Production weights SHA-256 | **PASS** — `models/yolov8n.pt` 6,549,796 bytes, SHA-256 `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36` (unchanged) |
| Default model path | **PASS** — `Settings().yolo_model_path` = `D:\CF\ai-store-assistant\models\yolov8n.pt`; no candidate/g1 paths referenced in `.env.example`, `configs\*.json`, source, or scripts |
| Candidate separation | **PASS** — candidate `best.pt` 6,478,826 bytes SHA-256 `e084631d06ee62e85ad9daa481d921342fe68fd8422a07b1afc06a08664b56b6`; ONNX square `ff09f06576c1213bf2d0f421657907b483b0a8348621bc65ee9c849486f13f29`; ONNX wide `e8a4455d66ab2e3bfd322514be8e9ad6139a6f05a695b001dbcdbb421b8ff7c9`; all under ignored `models/cp09/`, status `CANDIDATE_NOT_APPROVED` |
| Model files in Git | **PASS** — `git ls-files` has no `*.pt`, `*.onnx`, video, `.env`, or `kaggle.json`; only `.env.example` tracked; `.env`, `*.pt`, `/models/*` confirmed ignored |
| Database integrity | **PASS** — `PRAGMA integrity_check` true; required tables present; project DB migrated to schema version 4 with new review columns; data preserved |
| Evidence SHA-256 | **PASS** — project DB evidence records 2/2 files present and SHA-256 matched; full test suite covers evidence encode/hash/traversal/cleanup and CP10 integration verifies snapshots |
| Security / privacy tests | **PASS** — API key gating, security headers, request limits, secret redaction, Telegram chat auth, production demo block, log rotation/sanitization, model hash/disk/config guards all in 204 green suite |
| Script/no-C: policy | **PASS** — all new scripts under `scripts/` are Windows-native PowerShell, no `C:\` literals, paths guarded inside `D:\CF` |
| Shared workspace ACL | **FAIL** — inherited broad write from `D:\CF` (remediation: `scripts\harden-permissions.ps1`; verified PASS in isolated hardened deployment) |
| `.env` present/secrets | `.env` absent; no secrets in Git working tree; `.env.example` placeholders only |
| Approval matrix | Production baseline remains `PRODUCTION_BASELINE`; candidate `CANDIDATE_NOT_APPROVED`; pilot eligibility not granted; real-store/legal items `NOT_VERIFIABLE` |

## 5. Failed / blocked / not-verifiable controls

| Control | Status | Impact / remediation |
|---|---|---|
| Current workspace data/evidence/DB/logs ACL | **FAIL** | Run `harden-permissions.ps1` on pilot host before real data and confirm `verify-deployment.ps1` PASS |
| Automatic backup scheduling | **FAIL** | No Task Scheduler job created; operator must schedule `backup.ps1` + retention and verify restore |
| Automatic OS process restart after crash | **BLOCKED** | Requires Windows service/Task Scheduler decision; data/job recovery behavior exists, auto-restart not implemented |
| Secret encryption at rest | **NOT_VERIFIABLE** | Depends on host BitLocker/EFS/ACL policy; verify on pilot host |
| Site firewall rules / TLS for non-loopback | **NOT_VERIFIABLE** | Loopback default PASS; external access requires site firewall/TLS and `-AllowNetworkExposure`; verify on host |
| Real RTSP/NVR camera integration | **NOT_VERIFIABLE** | No authorized camera/credentials; mock/local PASS only |
| Real POS export/webhook integration | **NOT_VERIFIABLE** | No real POS access; synthetic signed payloads/CSV only |
| Store-level accuracy & performance | **NOT_VERIFIABLE** | No authorized store footage/labels; only simulated single-class dataset |
| Queue count accuracy / queue wait-time error | **NOT IMPLEMENTED** | MVP has zone/visit/dwell/occupancy but no queue-specific analytics; CP10-E defines proposed metrics for future/scope decision |
| Legal/license permission | **LEGAL_REVIEW_REQUIRED** (`NOT_VERIFIABLE`) | AGPL-3.0/FFmpeg/CC BY/project license review by counsel |
| Privacy/legal pilot review & owner authorization | **FAIL/NOT_DONE** | Not yet obtained; required before any store connection/data |
| Human review on pilot data | **NOT_VERIFIABLE** | Workflow implemented/tested locally; actual reviewer completion only measurable in pilot |
| Candidate model production approval | **CANDIDATE_NOT_APPROVED** | Not requested; CP10 does not approve replacement |

## 6. License / model / real-device status summary

- **License status:** `LEGAL_REVIEW_REQUIRED` — no legal conclusion given; Ultralytics 8.4.262 and weights AGPL-3.0 (Enterprise option available, counsel decides), FFmpeg 9.1 essentials GPLv3 build (tooling; OpenCV uses bundled backend), NVIDIA dataset CC BY 4.0 attribution/change notice, project has no LICENSE file, ONNX Runtime MIT (DirectML component terms to confirm). See CP10-B.
- **Production model hash:** `f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36` — unchanged, default config.
- **Candidate model hashes:** PT `e084631d06ee62e85ad9daa481d921342fe68fd8422a07b1afc06a08664b56b6`; ONNX square `ff09f06576c1213bf2d0f421657907b483b0a8348621bc65ee9c849486f13f29`; ONNX wide `e8a4455d66ab2e3bfd322514be8e9ad6139a6f05a695b001dbcdbb421b8ff7c9` — separate, `CANDIDATE_NOT_APPROVED`, `possible_overfit=true`, simulated-data evidence only.
- **Real-device integration status:** camera `NOT_VERIFIABLE`, POS `NOT_VERIFIABLE`, Telegram/webhooks `NOT_VERIFIABLE`; local/mock E2E PASS. No real-device success is claimed.

## 7. Remaining pilot prerequisites (close before any GO)

1. **Owner authorization**: written scope, cameras, POS access, host, duration, responsible persons, data use; explicit decision on candidate model remains separate and is not granted here.
2. **Legal/license decision**: counsel sign-off or documented owner risk acceptance covering AGPL-3.0 Ultralytics/weights, FFmpeg/OpenCV notices, dataset CC BY 4.0 attribution, DirectML, project code license.
3. **Privacy review**: signage/notices, employee consultation as required, retention/deletion schedule, access register, minimization; documented approval.
4. **Host deployment hardening on pilot host**: run `install.ps1`/`harden-permissions.ps1`, confirm `verify-deployment.ps1` PASS (ACL, pins, model hash, DB, disk, loopback default); decide BitLocker/EFS; configure Windows Firewall/TLS only if external access needed.
5. **Backups & recovery**: schedule daily `backup.ps1`, define retention/off-host copy if required, rehearse restore + `rollback.ps1` once in staging.
6. **Process supervision decision**: approve manual restart or configure Task Scheduler/service; document risk.
7. **Real-device verification**: authorized `camera-check --probe --allow-live` success per camera; POS signed test event + reconciliation; NTP/timezone checks; record results (previously `NOT_VERIFIABLE`).
8. **Pilot plan approval**: approve or revise every PROPOSED threshold in CP10-E §6; approve annotation protocol and sampling; decide queue analytics scope (implement or exclude queue metrics from pilot acceptance).
9. **Operator readiness**: review workflow training (neutral labels, no accusations, `NOT_VERIFIABLE` preserved), incident contacts, stop-pilot triggers, deletion procedure.
10. **Re-run final verification**: full regression + `verify-deployment.ps1` on pilot host; then issue a new explicit GO decision (does not approve candidate for production).

## 8. Conclusion

CP10 delivered verified engineering readiness for a controlled pilot: deployment hardening and rollback scripts, clean isolated install validation, safer logging/migrations/config/disk/model-hash controls, camera/POS integration verification with neutral human-review audit trail, pilot plan with proposed thresholds and authorized-data protocol, and a fully green 204-test Windows regression. Residual legal, privacy, real-device, host-ACL/supervision, and pilot-approval gates are unresolved, so the explicit recommendation is **`NOT_READY`** for pilot go-live until §7 is closed. Production model remains unchanged; candidate remains `CANDIDATE_NOT_APPROVED`.
