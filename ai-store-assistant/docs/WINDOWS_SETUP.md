# Windows-native setup on D: (no C: project data, no Linux/WSL/Docker)

This project was recovered and completed using only PowerShell, Git for Windows, GitHub CLI and a Windows-native Python installed inside `D:\CF`. No Linux, WSL, Docker, Linux containers or C:-drive Python/FFmpeg installations are used. All writable project paths, caches, temp files and tools live on `D:`.

## 1. Workspace and Git

```powershell
cd D:\CF
git init -b main
git remote add origin https://github.com/shirmtry/CF.git
git fetch origin
git checkout -b main --track origin/main
```

- Remote: `https://github.com/shirmtry/CF.git` (public, branch `main`; existing repository reused, no second repo created).
- Project root inside the repo: `D:\CF\ai-store-assistant`.
- Never run `git reset --hard`, `git clean`, force push, or overwrite uncommitted work. Every checkpoint: `IMPLEMENT → TEST → COMMIT → PUSH → VERIFY REMOTE`.

## 2. Shell environment

`D:\CF\tools\env.ps1` sets all writable/cache locations to `D:`:

```powershell
. D:\CF\tools\env.ps1
```

It configures:

| Variable | Value |
|---|---|
| `PIP_CONFIG_FILE` | `D:\CF\tools\pip.ini` |
| `PIP_CACHE_DIR` | `D:\CF\cache\pip` |
| `HF_HOME` | `D:\CF\cache\huggingface` |
| `TORCH_HOME` | `D:\CF\cache\torch` |
| `YOLO_CONFIG_DIR` | `D:\CF\cache\ultralytics` |
| `MPLCONFIGDIR` | `D:\CF\cache\matplotlib` |
| `XDG_CACHE_HOME` | `D:\CF\cache` |
| `PYTHONPYCACHEPREFIX` | `D:\CF\cache\pycache` |
| `TEMP` / `TMP` | `D:\CF\ai-store-assistant\.cache\tmp` |
| `STORE_ASSISTANT_DATA_DIR` | `D:\CF\ai-store-assistant\data` |
| `STORE_ASSISTANT_CONFIG_DIR` | `D:\CF\ai-store-assistant\config` |
| `STORE_ASSISTANT_LOG_DIR` | `D:\CF\ai-store-assistant\logs` |

`D:\CF\tools\pip.ini`:

```ini
[global]
cache-dir = D:/CF/cache/pip
disable-pip-version-check = true
no-input = true
timeout = 60
retries = 2
```

PowerShell itself starts with default `TEMP` on `C:`; every command in this project sources `env.ps1` first so child processes and Python/pip use `D:`. Tool-internal logs outside the project directory are outside project control; no project data is stored on `C:`.

## 3. Python 3.11.9 (official Python Software Foundation NuGet package)

```powershell
curl.exe -L --fail --silent --show-error -o D:\CF\tools\python311.zip `
  https://www.nuget.org/api/v2/package/python/3.11.9
# SHA-256: 9283876D58C017E0E846F95B490DA3BCA0FC0A6EE1134B2870677CFB7EEC3C67
Expand-Archive -LiteralPath D:\CF\tools\python311.zip -DestinationPath D:\CF\tools\python311
```

Verified interpreter: `D:\CF\tools\python311\tools\python.exe` (3.11.9, 64-bit, includes `venv`, `ensurepip`, `pip`).

Create the project virtualenv:

```powershell
. D:\CF\tools\env.ps1
& D:\CF\tools\python311\tools\python.exe -m venv D:\CF\ai-store-assistant\.venv
```

Verified values:

- `sys.executable` = `D:\CF\ai-store-assistant\.venv\Scripts\python.exe`
- `sys.prefix` = `D:\CF\ai-store-assistant\.venv`
- `sys.base_prefix` = `D:\CF\tools\python311\tools`
- `pip cache dir` = `D:\CF\cache\pip`
- `pip config list` shows `global.config-file='D:\CF\tools\pip.ini'`

Install dependencies:

```powershell
cd D:\CF\ai-store-assistant
.\.venv\Scripts\python.exe -m pip install --upgrade pip setuptools wheel
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`requirements.lock.txt` pins the exact verified versions. For an automated reproducible install (creates/reuses `.venv`, installs the lock file, verifies `models\yolov8n.pt` SHA-256, initializes SQLite and runs deployment checks) use:

```powershell
.\scripts\install.ps1
```

`.\scripts\verify-deployment.ps1` runs the same checks later; `.\scripts\harden-permissions.ps1` restricts ACLs on `data`, `evidence`, `logs`, `models` and `.env`. See `docs/OPERATIONS.md` section 9.

## 4. FFmpeg 9.1 portable (gyan.dev)

```powershell
curl.exe -L --fail -o D:\CF\tools\ffmpeg-release-essentials.zip `
  https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip
curl.exe -L --fail -o D:\CF\tools\ffmpeg-release-essentials.zip.sha256 `
  https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip.sha256
(Get-FileHash D:\CF\tools\ffmpeg-release-essentials.zip -Algorithm SHA256).Hash
# Expected (from gyan.dev checksum file):
# b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd
```

Extract so the binary is `D:\CF\tools\ffmpeg\bin\ffmpeg.exe`, then verify:

```powershell
& D:\CF\tools\ffmpeg\bin\ffmpeg.exe -version
# ffmpeg version 9.1-essentials_build-www.gyan.dev
```

The downloaded archives were removed after verification; the extracted tools remain under `D:\CF\tools` (ignored by Git).

## 5. YOLOv8n weights and Ultralytics settings

```powershell
cd D:\CF\ai-store-assistant
curl.exe -L --fail -o models\yolov8n.pt `
  https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt
```

- `ultralytics 8.4.262`, `torch 2.16.0+cpu`, `torchvision 0.29.2`, `opencv-python 5.1.0.95`, `numpy 2.4.6`, `scipy 1.17.1`.
- Settings file: `D:\CF\cache\ultralytics\Ultralytics\settings.json`; `runs_dir`, `weights_dir` (`D:\CF\ai-store-assistant\models`) and `datasets_dir` are on `D:`.
- Verified inference: `models\yolov8n.pt` on the Ultralytics sample image returned 6 detections, 4 `person` (class 0), classes `[0, 5, 11]`.
- `torch.cuda.is_available()` is `False` in this CPU build; inference runs on CPU.

## 6. Verification commands

```powershell
. D:\CF\tools\env.ps1
cd D:\CF\ai-store-assistant

.\.venv\Scripts\python.exe -c "import sys, cv2, numpy, scipy, fastapi, ultralytics, torch; print(sys.version); print(sys.executable); print(sys.prefix); print(torch.__version__, torch.cuda.is_available()); print(ultralytics.__version__, cv2.__version__)"
.\.venv\Scripts\python.exe -m pip cache dir
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m store_assistant demo
.\.venv\Scripts\python.exe -m store_assistant serve --host 127.0.0.1 --port 8000
```

Live server check performed:

- `GET /health` → `status=ok version=0.1.0 db=True yolo=8.4.262 weights=True`
- `GET /` → 200 with dashboard + zone editor canvas
- `POST /api/demo/run` (40 frames, 10 fps, with POS) → completed, 1 visitor, 1 finding, 1 alert
- `GET /api/summary` → 1 visitor, 2 zones, 2 POS transactions, 1 finding, 1 open alert

## 7. Configuration and secrets

- For a new setup, populate a private `.env` from `.env.example`. Preserve any existing file. Configure the API key, Telegram token/chat/secret, outbound webhook URL/signing secret and inbound POS secret as needed. Production requires an API key of at least 16 characters. Each inbound webhook stays disabled until its own secret is configured.
- `Settings.from_env()` loads the project `.env` once without overriding existing environment variables.
- Never commit real tokens or keys; `.env*` is ignored except `.env.example`.

## 8. Rules for interrupted sessions

1. Read `reports/RESUME_STATE.md`, `reports/progress.md`, `reports/blockers.md` and `reports/test-results.md`.
2. Check `git status`, `git log`, `git remote -v`; never reset/clean/force push.
3. Source `D:\CF\tools\env.ps1` in every shell before Python/pip/tests.
4. If the AI provider returns 429/503: respect `Retry-After`, use bounded jittered backoff, do not fan out parallel agents to evade limits, save checkpoints, continue local tasks. Never fake recovery.
5. Keep working only inside `D:\CF`; never use C: Python/FFmpeg or Linux/WSL/Docker.
