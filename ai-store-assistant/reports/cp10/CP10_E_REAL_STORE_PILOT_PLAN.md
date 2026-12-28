# CP10-E · Real-Store Pilot Preparation Plan

Date: 2026-12-28 (UTC) · Status: **PLAN ONLY — NOT AUTHORIZED / NOT STARTED**. No real store was contacted, no customer footage or POS data was collected, and no credentials were used.

> **Threshold notice.** Every numeric target in §6 is a **PROPOSED** value for owner approval, derived from documented product requirements/benchmarks/config defaults. None is approved or measured on real store data. The owner must approve or revise thresholds before pilot data is evaluated. Pilot GO (if later granted) is not production approval; the candidate model remains `CANDIDATE_NOT_APPROVED`.

## 1. Pilot scope and duration (proposed)

| Item | Proposed definition |
|---|---|
| Objective | Validate Customer Analytics and POS Audit in a controlled real store under human supervision; measure accuracy, latency, stability, privacy/operational controls |
| Scope | 1 store; up to 2 cameras (1 entrance/threshold, 1 checkout/queue area); 1 POS source (signed webhook preferred, CSV fallback); dashboard local-only |
| Out of scope | Facial recognition/biometrics, audio, employee monitoring beyond agreed checkout audit, multi-store rollout, cross-camera identity, automatic enforcement/accusation, production model replacement, candidate model deployment without separate written decision |
| Model | Production baseline `models\yolov8n.pt` (SHA-256 `f59b3d83…`). Candidate `cp09-5e059256317d` remains `NOT_APPROVED` and must not be used unless a separate explicit decision authorizes candidate-only pilot use after CP10-B gates |
| Duration | **Proposed:** 10 operating days (~2 calendar weeks) after a 1-day staging/verification visit: Days 1–3 shadow mode (no alerts, human review only); Days 4–8 supervised operation; Days 9–10 evaluation + owner review |
| Data mode | Start with `STORE_ASSISTANT_ENV=development` on loopback; move to production mode only after `validate-config` passes with API key, weights, POS secret, privacy sign-off |
| Change control | Freeze code/model/zone/POS mapping versions at staging; record commit SHA, model SHA-256, config snapshot hash; any change restarts a short re-verification window |
| Exit | Final pilot report with per-metric results vs owner-approved thresholds, incident log, review completion, recommendation; data retained/deleted per §4 |

### Entry prerequisites (all required before any store connection)

1. Written owner/store authorization naming cameras, POS access, host access, data use, duration, responsible persons.
2. Legal/license decision from CP10-B (`LEGAL_REVIEW_REQUIRED` cleared or accepted risk documented in writing by owner/counsel): Ultralytics AGPL-3.0 / Enterprise, FFmpeg/OpenCV notices, dataset attribution for training/evaluation artifacts, project code license.
3. Privacy review completed (§4): signage/notice texts, retention, access list, employee consultation if applicable, store policy alignment.
4. Deployment hardening (CP10-C) verified on the pilot host: `install.ps1`, `harden-permissions.ps1`, `verify-deployment.ps1` PASS; `.env` secrets restricted; disk guard; backup/restore/rollback rehearsed; firewall/TLS decision if non-loopback.
5. Real-device verification (CP10-D items currently `NOT_VERIFIABLE`): successful explicit `camera-check --probe --allow-live` on each authorized camera; signed test POS event accepted and reconciled; human-review workflow tested.
6. Pilot thresholds and annotation protocol (§5–§6) approved in writing by owner; pilot host clock synced (NTP) and timezone validated.
7. Operator training: no accusation policy, review labels, incident reporting, data handling.

## 2. Camera configuration, placement, zones and POS mapping

### 2.1 Required camera configuration

- Authorized store-owned RTSP/RTSPS or HTTP stream; read-only credentials stored only in `.env`/restricted DB; never embedded in URL path/logs; audio disabled; no PTZ motion during pilot.
- **Proposed minimum:** 1920×1080 or higher, 15 fps fixed (matches 15 FPS product target; lower than 25 fps reduces CPU load), H.264/H.265, CBR ≤ 4 Mbps per camera, I-frame interval ≤ 2 s, wired Ethernet/PoE, stable IR/exposure; `OPENCV_FFMPEG_CAPTURE_OPTIONS=rtsp_transport;tcp` if UDP packet loss observed.
- Camera/NVR clock synced via NTP to the pilot host; record timezone (`Asia/Ho_Chi_Minh` default or site timezone); verify in probe/live check.
- Network reachable only from pilot host on store LAN; no internet exposure. Verify with explicit probe before processing.
- Confirm stream continuity: no watermark/overlay blocking people, no privacy masks over counting line/checkout zone.

### 2.2 Camera placement requirements

- **Entrance/threshold camera:** overhead or 30–60° downward view covering the full entrance threshold; people clearly separate when crossing; avoid direct bright doorway backlight and tall displays blocking view; ensure the counting line spans the walkway and is not crossed twice by normal movement.
- **Checkout/queue camera:** overhead (≈ ceiling mount) covering checkout counter, queue lanes and POS operator area; full head-to-toe boxes visible when practical; avoid occlusion by shelves/columns; no view into private areas (fitting rooms, toilets, staff break areas); no capturing screen/PIN pad/ID documents where avoidable; mask non-pilot areas in camera or zone config.
- Record mount height/angle/sketch and field-of-view in staging checklist; changes require re-staging.
- **Proposed:** lighting recorded for day/night and peak/off-peak; no camera changes during evaluation window.

### 2.3 Zone and line configuration

- Use dashboard zone editor or API; store polygons normalized to frame coordinates; record zone IDs/version/hash in config snapshot.
- Define: (a) entrance counting line/zone (IN/OUT direction) across threshold; (b) checkout zone polygon around counter/queue; (c) optional queue area polygon if queue occupancy proxy used; (d) exclusion zones for mirrors/screens/posters/reflective surfaces where possible.
- Validate zones on recorded authorized test clip: draw overlay, confirm crossings/entries at boundary; document edge cases (double-back, group entry, stroller, door occlusion).
- **Implementation note:** current MVP analytics emits visit/zone-enter/zone-exit/dwell/occupancy events; it does not implement a dedicated IN/OUT line-crossing or queue-specific analytics. IN/OUT metrics may be computed from an entrance-zone definition only if the owner accepts zone-entry/exit semantics; queue count/wait-time require a product feature or offline computation from annotated clips (§6 flags gap).
- Line/zone configuration frozen before Day 1; any change invalidates comparison for affected periods and must be logged.

### 2.4 POS event mapping

- Preferred: POS/vendor sends signed webhook `POST /webhooks/pos` over HTTPS/VPN with `X-POS-Signature` and optional `Idempotency-Key`; fallback: scheduled authorized CSV export via `import-pos` (document encoding/delimiter/header mapping).
- Field mapping (owner-approved table):
  - `transaction_id` ← store receipt/order ID (unique, stable, `[A-Za-z0-9._:-]`, ≤128 chars);
  - `timestamp` ← transaction close time with explicit timezone offset (ISO-8601; normalize to UTC; naive rejected/warned);
  - `total`, `subtotal`, `discount`, `tax` ← numeric VND (finite; no strings/booleans);
  - `status` ← mapped to completed/void/refunded (unknown status normalized/rejected per parser; document mapping);
  - `items[]` ← SKU/name/quantity/unit_price/line_total (bounded);
  - `payment_method`, `cashier`, `register`, `currency` optional/confirm privacy minimization (cashier ID pseudonymized if required).
- Clock sync: POS clock vs host ≤ 5 min (config tolerance 300 s; correlation window ±120 s default). Document POS clock source and NTP status; log future/skew warnings.
- Delivery: use idempotency key per batch; retry on 5xx/503 using bounded backoff; duplicates safe via content hash.
- Verification before go-live: test transaction in staging, verify DB row, UTC timestamp, finding rules, reconciliation (`VERIFIABLE`), audit trail, and re-audit after late event.
- Do not treat POS field as proof of misconduct; findings remain observational and require human review; unmatched/no-data cases must remain `NOT_VERIFIABLE`.

## 3. Hardware, network, disk and retention

### 3.1 Hardware requirements (proposed; confirm by benchmark on pilot host)

- Windows 11 x64 store-owned PC; **proposed minimum** 4 physical cores / 8 GB RAM / 100 GB SSD free, wired Ethernet, UPS recommended; 8 cores / 16 GB RAM recommended for 2 cameras with CPU inference; optional DirectML/CUDA GPU only if validated (GPU inference is not production-default; CPU-only venv).
- Expected load from repo benchmark (`reports/benchmark-results.md`): YOLOv8n CPU ~51–70 ms/frame p50 at 640×360 (~16–19 FPS) on the dev host; ONNX wide 384×640 ~30–36 ms p95 (~33 FPS); process RSS ~300–330 MiB; these are simulation/CPU references, not store guarantees. Run `benchmark --suite full` on the pilot host during staging and record results.
- Dedicated local Windows account for the service; no personal use of the pilot host; BitLocker/EFS disk encryption enabled if available.

### 3.2 Network requirements

- Isolated store VLAN/LAN segment; host static IP or DHCP reservation; camera/POS endpoints reachable only from host IP; no inbound internet exposure of dashboard/API (default loopback `127.0.0.1`).
- NTP source reachable from host/cameras/POS; DNS/HTTPS for outbound alert webhooks only if approved (HMAC-signed; HTTPS in production).
- If remote dashboard access is required, use VPN/reverse proxy with TLS and API key; never bind `0.0.0.0` without `start.ps1 -AllowNetworkExposure`, API key, firewall rule and TLS review (CP10-C).
- Bandwidth budget: 2 cameras × 4 Mbps = ~8 Mbps sustained on wired LAN; no cloud video upload.
- Firewall: allow only required outbound/site-internal camera/POS flows; document Windows Firewall rules and verify with `verify-deployment.ps1`.

### 3.3 Disk capacity, retention and growth (proposed)

- App does not record full video; it stores SQLite DB, JSON evidence snapshots (JPEG), logs, and backups. Evidence JPEG averages ~12.5 KB at 640×360 in benchmark (larger at 1080p); per-track evidence cap default 4 (`evidence_max_per_track`), retention default 30 days (`STORE_ASSISTANT_EVIDENCE_RETENTION_DAYS`).
- **Proposed retention:** evidence snapshots/events 30 days; logs size-based rotation (5 MiB × backups) plus archive/delete >30 days if required; SQLite backups daily for pilot duration, retain last 7; POS webhook receipts 30 days (config default); annotated evaluation clips retained only for pilot review, then deleted/archived per owner decision.
- **Proposed sizing:** minimum 100 GB free SSD; monitor daily growth; alert threshold via CP10-C disk guard (free < 512 MiB or < 5%) plus operator daily check; if growth exceeds 2× the day-1 projection, pause and investigate. Do not rely on deleting evidence before review.
- Record baseline DB/evidence/log sizes at staging and daily; verify backup restore once during staging and once mid-pilot.

## 4. Data access, privacy, deletion, human review, incident response, rollback

### 4.1 Data access permissions

- Least privilege: store owner authorizes named operator(s); Windows user account per person; `data`/`evidence`/`logs`/`models`/`.env` ACL restricted via `harden-permissions.ps1` (current shared dev workspace fails this until hardened on host).
- API key required in production; rotate on operator change; dashboard loopback-only by default; no sharing of DB/backups/evidence via chat/email/USB without owner/legal approval.
- Access register: who accessed/exported data, purpose, timestamp; review at end of pilot.
- No real customer identities/biometrics; tracks pseudonymous; do not cross-reference POS names/cashier unless approved & minimized. No publication of footage/evidence.

### 4.2 Privacy notices and applicable legal review

- Legal review required for store jurisdiction (privacy/PII/employee notice/labor rules, CCTV signage, retention limits, data subject rights). This plan does not provide legal advice or assert compliance.
- Signage at entrance and checkout visible before capture: purpose (footfall/queue/checkout audit for store operations), data types (video analytics derived events + limited snapshots, POS transaction fields), retention, contact, no facial recognition/biometrics, no audio; employee notice as legally required.
- Minimization: avoid views into private areas; mask where feasible; no audio; disable cloud uploads; restrict POS fields.
- Owner sign-off document includes scope, notices, retention, access list, deletion method, incident contacts.

### 4.3 Data deletion and retention process

- During pilot: use configured retention; review evidence cleanup via CLI/API `cleanup-evidence --retention-days N` weekly (or owner-approved schedule); old POS receipts pruned automatically; backups rotated.
- At pilot end: export only de-identified aggregate report; delete raw evidence, annotated clips, DB rows for real data, logs, backups per owner-approved date; retain hashes/manifest for audit if required; record deletion certificate (items, sizes, timestamps, operator). Secure-delete/disk sanitize at host retirement; never delete evidence under open incident/review.
- Subject/access requests handled via owner/legal contact.
- **Proposed maximum retention:** 30 days after pilot end for raw evidence/clips unless owner approves extension in writing; aggregate reports retained.

### 4.4 Human review procedure

1. Every finding starts `pending_review`; no automatic action based on a finding.
2. Reviewer (store manager/designated lead) inspects finding metadata, verifiability status and linked evidence; checks POS receipt/export; records neutral note.
3. Set status via API `POST /api/findings/{id}/review`: `reviewed` (verified observation), `dismissed` (not actionable/false positive), `escalated` (needs manager/owner review), or leave `pending_review`. Never use labels implying theft/fraud.
4. `NOT_VERIFIABLE` findings stay annotated and cannot be escalated as transaction discrepancy; review note must state limitation.
5. **Proposed SLA:** 100% of findings reviewed or dismissed/escalated within 24 hours during supervised phase; daily log review; false findings analyzed and fixed (zone/config/POS mapping) only via change control.
6. Weekly owner report: counts by rule/severity/verifiability/review status, false-alert analysis, evidence hash checks, incidents.

### 4.5 Incident response

- **Camera outage/auth failure:** sanitized error in logs/readiness; bounded reconnect; no fabricated events; if >5 min outage log incident, continue/restart after network fix; verify no gap-induced false findings (re-audit affected runs).
- **POS failure/late/duplicate data:** stop acceptance of alerts for affected scope; re-import/re-deliver; re-audit after late arrival; keep `NOT_VERIFIABLE` until data present.
- **False/misleading finding:** reviewer dismisses with note; notify owner; fix config; preserve evidence for analysis; no blame.
- **Data/privacy incident** (unauthorized access/export, lost laptop/backup, credential leak): contain (stop service, isolate host, revoke API keys/POS secret, rotate credentials), preserve logs, notify owner/legal per policy, document; do not publish footage.
- **Disk low/crash:** disk guard readiness ERROR; stop pipeline, free approved space, restore backup if needed, verify DB integrity (`verify-deployment.ps1`).
- **Model/software regression:** stop pilot, roll back per §4.6, record artifacts and commit SHA.
- Contact list and escalation tree approved before Day 1; incident log template maintained.

### 4.6 Rollback procedure

- **Model:** never replace `models\yolov8n.pt`; rollback script verifies baseline SHA-256 `f59b3d83…` and refuses mismatch; candidate weights are explicit-only.
- **Software/data config:** freeze known-good git commit + config/zone version; to roll back: `scripts\stop.ps1`; `scripts\rollback.ps1 -BackupPath <validated daily backup> -Yes`; verify deployment; restart with default loopback config; notify owner. Rehearse in staging and record duration.
- **Zones/POS mapping:** restore approved snapshot from config; re-run verification clip and test POS event before resuming.
- **Stop-pilot triggers:** any privacy incident, license/legal stop notice, repeated misclassification (`NOT_VERIFIABLE` treated as verified), critical data corruption, sustained threshold failure approved as blocking by owner, or operator safety concern.

## 5. Pilot data collection and annotation protocol (authorized data only)

1. **Authorization:** only after entry prerequisites and written owner approval; record consent/authorization reference.
2. **Collection:** use store NVR/authorized export for short windows (no app full-video recording); minimum proposed 4 hours per camera across 2 peak + 2 off-peak windows plus all checkout/POS events in those windows; capture POS export for same windows; store under `D:\CF\ai-store-assistant\.cache\cp10\pilot\<store>\<date>\` (ignored by Git, ACL restricted) or owner-designated restricted folder on `D:\CF`. No cloud upload. Record SHA-256 of every clip/export, capture time, camera ID, host clock/NTP status.
3. **Minimization:** no audio, no faces close-up publication; blur/mask screens/IDs; pseudonymous track IDs; cashier names minimized/mapped to codes.
4. **Annotation schema (CSV/JSON, offline):**
   - per frame/sample: `clip_id, frame_ts, camera_id, person_uid, bbox_xyxy, confidence/occluded, crowd_count, zone_id, queue_member(bool), line_crossing(IN/OUT/NONE)`;
   - per track/visit: `person_uid, enter_ts, exit_ts, zones, dwell_ms, queue_enter_ts, queue_exit_ts, notes`;
   - per checkout/POS pair: `visit_uid, transaction_id, match(bool), verifiability(VERIFIABLE/NOT_VERIFIABLE), reason, reviewer_note`.
5. **Annotation workflow:** trained annotator labels clips; 10% stratified sample double-labeled by second annotator; disagreements adjudicated; record agreement and label version/hash. Use frame times aligned to stream timestamps/NTP; annotate IN/OUT at exact crossing frame; define queue membership by head-of-queue/counter/queue lane per owner-confirmed definition (needed for queue metrics).
6. **Evaluation join:** export app events/tracks/findings/POS rows for same windows (local CLI/SQLite read-only copies under restricted folder); match predicted events to ground truth with documented rule: same person within proposed ±3 s (or ±3 frames) for line crossing/zone entry; transaction match within correlation window; calculate §6 metrics per camera/window; store results and script versions with report.
7. **Retention:** delete clips/annotations/POS exports at pilot end per §4.3; keep only aggregate results and hashes unless owner approves otherwise.
8. **No mixing:** synthetic/demo data are excluded from pilot metrics; any simulation-only result is labeled separately.

## 6. Acceptance criteria (PROPOSED — owner approval required; none approved/measured)

All formulas are evaluated on authorized annotated pilot windows; `pred` = app output, `GT` = human-annotated ground truth. Thresholds below are draft proposals derived from documented product needs, benchmarks, and config defaults — not fixed requirements.

### 6.1 Customer Analytics

| Metric | Definition / formula | Proposed threshold | Derivation / current capability |
|---|---|---|---|
| IN counting precision | TP IN crossings / (TP+FP) IN events matched to GT within ±3 s | **≥ 0.95** | Footfall/conversion analytics require reliable entries; false entries distort traffic counts. Current MVP has zone enter/exit events, not a dedicated line-crossing counter; define entrance-zone IN as proxy or add line feature. |
| IN counting recall | TP IN / (TP+FN) GT IN | **≥ 0.95** | Missing entries undercount conversion; needs high recall in single-entrance view. Same capability note. |
| OUT counting precision | Same for OUT direction | **≥ 0.95** | Occupancy = IN−OUT; false OUT corrupts occupancy. |
| OUT counting recall | Same for OUT | **≥ 0.95** | Same. |
| Double-counting rate | `abs(pred_IN − GT_IN) / max(GT_IN, 1)` per window; also duplicate/extra track IDs per GT trajectory | **≤ 2%** (and 0 duplicate IN per GT person) | Product requires stable visit counts; double counting inflates visitors/conversion. Tracking continuity + zone logic determine this. |
| Queue count accuracy | MAE of predicted queue-member count vs GT at sampled timestamps (every 10 s) | **≤ 1.0 person** (MAE), **≤ 2** p95 abs error | Queue length is a product requirement; **current MVP lacks queue-specific analytics** (zone occupancy/dwell only). Must implement queue definition before metric is collectible; otherwise mark NOT_IMPLEMENTED in report. |
| Queue wait-time error | MAE between predicted queue membership duration/exit-to-checkout and GT wait time | **≤ 30 s** MAE, **≤ 60 s** p90 | Queue wait is a product requirement; **not implemented** in MVP (no queue state/matching); requires feature + queue definition. |
| Dwell-time error | Per track-zone: MAE and p90 of `abs(pred_dwell_ms − GT_dwell_ms)` (seconds) | **≤ 5 s MAE, ≤ 15 s p90** | Zone dwell is implemented; tolerates frame/annotation alignment. Derived from 15 fps frame granularity + ±3 s matching tolerance; verify on real clips. |
| Tracking continuity | Fraction of GT person trajectories matched to a single predicted track ID for ≥90% of their frames; ID switches per GT track | **≥ 0.90** continuous; **≤ 0.10** switches/track | Broken tracks produce duplicate visits/events; aligns with conversion accuracy need. ByteTrack exists; real-scene evaluation pending. |
| Performance under occlusion and crowding | Precision/recall and continuity on labeled subsets: crowd ≥ 5 persons in frame or ≥ 30% box occlusion | **≥ 0.85 recall / ≥ 0.90 precision** on subsets; gap vs unoccluded ≤ 0.10 | Store peak periods involve crowding; product must not silently degrade. Dataset labels required; current MVP has no crowd/occlusion ground-truth labels (only metadata check). |

### 6.2 POS Audit

| Metric | Definition / formula | Proposed threshold | Derivation / current capability |
|---|---|---|---|
| Event matching precision | Human-verified correct visit↔transaction matches / all predicted matches (`TP/(TP+FP)`) | **≥ 0.95** | False discrepancy findings harm staff trust; precision prioritized. Correlation implemented with ±120 s window; evaluate on labeled checkout/POS windows. |
| Event matching recall | Verified matches / all true matchable pairs (`TP/(TP+FN)`) | **≥ 0.90** | Missing matches leave checkouts unmatched and create false `checkout_without_transaction` findings; balanced with precision via human review. |
| Duplicate transaction rate | Duplicated stored transactions or double-counted deliveries / total delivered transactions | **0** stored duplicates (hard gate); **≤ 0.5%** duplicate deliveries handled as no-op | DB unique key + content-hash upsert already prevent storage duplicates; measure real POS retry/delivery duplicates. |
| False-alert rate | Findings reviewed as not actionable (`dismissed` due to false/misconfigured logic) / total reviewed findings; also false findings per 100 checkout visits | **≤ 2%** of reviewed findings; **≤ 1 per 100** checkout visits | False alerts erode trust and waste review time; human review required before any action. Related to matching precision + zone/POS mapping. |
| NOT_VERIFIABLE handling | Unverifiable scopes/findings correctly labeled with reasons; mislabeled VERIFIABLE count | **0 mislabeled cases (hard gate)**; **100%** annotated with reasons when POS/zone/track/event missing | Product constraint: unverifiable cases must remain `NOT_VERIFIABLE`; verified by tests and pilot audit spot-check. |
| Evidence integrity | Evidence files with SHA-256 matching DB record / checked files; traversal or corruption failures | **100% match**; **0** corruption/traversal errors | Existing SHA-256 evidence manager; verify sampled evidence + full manifest hash check at pilot end. |
| Human-review completion | Findings with terminal review status (`reviewed`/`dismissed`/`escalated`) / all findings, within 24 h | **≥ 95% within 24 h**; **0** unreviewed at pilot end except documented backlog | Review workflow implemented in CP10-D (`finding_reviews` audit trail); SLA ensures findings not ignored. |

### 6.3 System

| Metric | Definition | Proposed threshold | Derivation / current capability |
|---|---|---|---|
| End-to-end latency | Capture timestamp → detection/tracking/analytics event persisted (and evidence written when applicable) per frame, p50/p95 | **p95 ≤ 2 s** per frame (1 stream); evidence-write p95 ≤ 1 s | Near-real-time queue/checkout analytics need timely events; allows CPU inference + SQLite/JPEG variance observed in benchmark (evidence p95 up to ~0.53 s). Measure on target host. |
| Sustained FPS | Processed frames / wall seconds over ≥30 min continuous run per camera, p50 frame processing ms | **≥ 15 FPS per stream** and **p95 frame processing ≤ 50 ms** (at configured 15 fps) | Existing repo target: synthetic >15 FPS and 50 ms p95 target (`reports/benchmark-results.md`); YOLOv8n CPU wide ONNX ~33 FPS on dev host; validate on target hardware/resolution; if lower, reduce fps/camera count by owner decision. |
| CPU / RAM usage | Host CPU average and process peak RSS during 30-min run and 24-h soak | **Host CPU ≤ 75% average**; **process RSS ≤ 4 GB**; no swap thrash/OOM | Need headroom for OS/antivirus and 2 cameras; benchmark RSS ~300–330 MiB (CPU inference); thresholds preliminary pending host benchmark. |
| GPU / RAM usage (where applicable) | If DirectML/CUDA enabled: GPU memory peak and host RAM | **GPU memory ≤ 80%** of available; report measured; **no GPU claim** if CPU-only | GPU inference not production-default; bench tooling exists (DirectML trace ~80 MiB shared, 0 dedicated on Intel UHD); measure only if configured. |
| Disk growth | Daily growth of DB + evidence + logs; free-space guard status | **≤ 1 GB/day per camera** (or ≤ 2× day-1 measured projection); free space always above CP10-C guard (512 MiB / 5%) | Evidence JPEG ~12.5 KB × capped snapshots/track + SQLite/log rotation; 30-day retention; verify actual growth first 48 h. |
| Recovery after camera/network interruption | Unplug/block stream ≥60 s, restore: time to resume processing, crash/data-loss check | **Resume within 60 s of link restore**; no crash; no fabricated events; interrupted run documented | Existing reconnect/backoff tests mock this; real RTSP recovery currently `NOT_VERIFIABLE`; measure at staging and mid-pilot. |
| Runtime stability | Continuous operation during pilot days, restarts/unhandled exceptions, RSS growth | **0 unhandled crashes** during operating hours; **RSS growth ≤ 25 MiB/24 h** (and traced ≤ 8 MiB in benchmark harness) | Existing CP08 stability check thresholds (RSS +25 MiB, traced +8 MiB); extend to real 24-h soak. |

## 7. Pilot execution phases (proposed schedule)

- **Day 0 staging (store closed / minimal traffic):** install/verify harden; probe cameras; configure zones/POS mapping; run live test; capture authorized test clip; benchmark host; rehearse backup/rollback; sign-off checklist.
- **Days 1–3 shadow:** process live streams with alerts disabled (`dispatch_alerts` off); human reviews findings; collect annotated windows; fix only config issues via change control; no consequential actions.
- **Days 4–8 supervised:** continue daily review SLA; enable approved alert channel only if privacy/legal/owner approved; monitor system metrics daily; incident log.
- **Days 9–10 evaluation:** complete annotation, compute §6 metrics, hash/evidence audit, review completion audit, backup/restore check, owner decision meeting; delete data per retention if no extension.
- **Go/no-go gates:** staging prerequisites complete; shadow phase zero critical incidents and `NOT_VERIFIABLE` gate PASS; supervised metrics meet owner-approved thresholds or owner documents exceptions; privacy/legal sign-off; no production model change.

## 8. Not authorized / not done in CP10-E

- No store contacted, no real camera/POS connected, no customer data collected or annotated, no thresholds approved.
- No production model replacement; candidate remains `CANDIDATE_NOT_APPROVED`.
- Pilot execution requires explicit owner authorization and valid access per §1.
