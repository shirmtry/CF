# Source from the existing Windows project. No persistent changes to user settings.
$ErrorActionPreference = 'Stop'
$project = 'D:\CF\ai-store-assistant'
if ($PSScriptRoot -ne "$project\scripts") { throw 'Expected existing D:\CF project' }
Set-Location -LiteralPath $project
. D:\CF\tools\env.ps1
$cp09 = 'D:\CF\cache\cp09'
$python = "$project\.venv\Scripts\python.exe"
$env:USERPROFILE = $cp09
$env:HOME = $cp09
$env:HOMEDRIVE = 'D:'
$env:HOMEPATH = '\CF\cache\cp09'
$env:APPDATA = "$cp09\app"
$env:LOCALAPPDATA = "$cp09\app-local"
$env:PROGRAMDATA = "$cp09\common"
$env:XDG_CONFIG_HOME = "$cp09\config"
$env:TMPDIR = $env:TEMP
$env:KAGGLE_CONFIG_DIR = "$cp09\kaggle"
$env:KAGGLEHUB_CACHE = "$cp09\kagglehub"
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = $null
$env:PATH = "$project\.venv\Scripts;D:\CF\tools\python311\tools;D:\CF\tools\ffmpeg\bin"
$env:YOLO_OFFLINE = 'true'
$env:YOLO_CONFIG_DIR = "$cp09\ultralytics"
$env:YOLO_VERBOSE = 'false'
$env:YOLO_AUTOINSTALL = 'false'
$env:WANDB_DISABLED = 'true'
$env:TORCHINDUCTOR_CACHE_DIR = "$cp09\torchinductor"
$env:PYTHON_KEYRING_BACKEND = 'keyring.backends.null.Keyring'
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
foreach ($folder in @($cp09, $env:APPDATA, $env:LOCALAPPDATA, $env:PROGRAMDATA,
                       $env:XDG_CONFIG_HOME, $env:KAGGLE_CONFIG_DIR)) {
    if (!(Test-Path -LiteralPath $folder)) { New-Item -ItemType Directory -Path $folder | Out-Null }
}
# Keep the training process and other tools free from inherited Kaggle credentials.
foreach ($item in @(Get-ChildItem Env: | Where-Object Name -Like 'KAGGLE_*')) {
    if ($item.Name -ne 'KAGGLE_CONFIG_DIR') {
        [Environment]::SetEnvironmentVariable($item.Name, $null, 'Process')
    }
}
