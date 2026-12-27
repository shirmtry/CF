# Test Results

## CP01 — Environment verification

| Kiểm tra | Lệnh / cách kiểm tra | Kết quả |
|---|---|---|
| Python base | `D:\CF\tools\python311\tools\python.exe -c "import sys; ..."` | PASS — 3.11.9, executable/prefix nằm trong `D:\CF\tools\python311` |
| venv | `.venv\Scripts\python.exe -c "import sys; ..."` | PASS — executable `D:\CF\ai-store-assistant\.venv\Scripts\python.exe`, prefix `.venv`, base prefix `D:\CF\tools\python311\tools` |
| pip config | `pip config list` | PASS — config file `D:\CF\tools\pip.ini`, cache-dir `D:\CF\cache\pip` |
| pip cache | `pip cache dir` | PASS — `D:\CF\cache\pip` |
| FFmpeg checksum | `Get-FileHash -Algorithm SHA256` so với checksum gyan.dev | PASS — khớp `b9bbbb3a...d658fd` |
| FFmpeg run | `D:\CF\tools\ffmpeg\bin\ffmpeg.exe -version` | PASS — `ffmpeg version 9.1-essentials_build-www.gyan.dev` |
| YOLO inference | `YOLO(models/yolov8n.pt).predict(bus.jpg)` | PASS — 6 detections, 4 person, classes `[0, 5, 11]` |
| Dependencies import | `import ultralytics, torch, cv2, numpy, scipy, fastapi` | PASS |

## CP00 — Recovery

- `git status --short --branch` trước khôi phục tại project: `fatal: not a git repository`.
- Liệt kê file: chỉ có `.gitattributes`, `.gitignore`, `reports/blockers.md`, `reports/environment-report.md`.
- `git init -b main`, `git remote add`, `git fetch`, `git checkout -b main --track origin/main`: thành công, không xung đột.
- `gh auth status`: đăng nhập `shirmtry`, token hợp lệ cho thao tác repo.
- Remote `shirmtry/CF`: public, `main`, commit `b484dcc`.
- CP00 commit `121b9c1` đã push và xác minh trên GitHub API.
