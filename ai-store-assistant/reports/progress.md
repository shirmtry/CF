# Progress — AI Store Assistant

## CP00 — Recovery & Git — COMPLETED ✅

- Mission: Khôi phục trạng thái phiên, kết nối remote public hiện có, push checkpoint đầu tiên.
- Branch: `main`
- Remote: `https://github.com/shirmtry/CF.git`
- Commit: `121b9c154af33e263d2b1423fdb432879e527dfd`
- Push status: PUSHED
- Remote verification: VERIFIED qua GitHub API (`repos/shirmtry/CF/commits/main` trả đúng SHA)
- Files changed: `README.md`, `ai-store-assistant/.gitattributes`, `.gitignore`, `reports/{RESUME_STATE,blockers,environment-report,progress,resume-recovery-report,test-results}.md`
- Tests passed: kiểm tra Git/remote/khôi phục (không có test ứng dụng).
- Tests failed: none.
- Known issues: chưa có môi trường Python/FFmpeg (đã xử lý ở CP01).
- Next task: CP01 — môi trường Python 3.11 + FFmpeg + YOLO backend trên D:.

## CP01 — Environment on D: — COMPLETED ✅ (commit pending)

- Mission: Cài Python 3.11 Windows-native, `.venv`, `pip.ini`, cache trên D:; cài FFmpeg portable; xác minh YOLO CPU.
- Branch: `main`
- Remote: `https://github.com/shirmtry/CF.git`
- Commit: (cập nhật sau commit CP01)
- Push status: pending
- Remote verification: pending
- Files changed: `.gitignore` (root), `ai-store-assistant/requirements.txt`, `requirements-dev.txt`, `requirements.lock.txt`, `reports/environment-report.md`, `reports/test-results.md`, `reports/progress.md`, `reports/blockers.md`, `reports/RESUME_STATE.md`, `tools/env.ps1`, `tools/pip.ini` (tools binaries/cache ignored).
- Environment verified:
  - Python 3.11.9 tại `D:\CF\tools\python311\tools\python.exe`; venv tại `D:\CF\ai-store-assistant\.venv`.
  - pip 26.3.1, `PIP_CONFIG_FILE=D:\CF\tools\pip.ini`, cache `D:\CF\cache\pip`.
  - FFmpeg 9.1 essentials tại `D:\CF\tools\ffmpeg\bin\ffmpeg.exe`, SHA-256 khớp.
  - ultralytics 8.4.262 + torch 2.16.0+cpu; YOLOv8n detect 4 person trên ảnh mẫu.
- Tests passed: xem `test-results.md` CP01.
- Tests failed: none.
- Known issues: CUDA không khả dụng (CPU inference); chưa có dữ liệu camera/POS/Telegram thật.
- Next task: CP02 — domain models, SQLite, camera/video ingestion, YOLO detector, ByteTrack, shared pipeline.

## Lịch sử checkpoint

| Checkpoint | Nội dung | Commit | Push |
|---|---|---|---|
| CP00 | Recovery, nối remote `shirmtry/CF`, báo cáo ban đầu | `121b9c1` | PUSHED + VERIFIED |
| CP01 | Python 3.11 + venv + pip.ini + cache + FFmpeg + YOLO CPU | pending | pending |
