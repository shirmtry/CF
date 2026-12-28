# Reproducible Windows-native installation for AI Store Assistant (D:\CF only).
# Creates/reuses the project virtualenv, installs pinned dependencies, verifies the
# production weights SHA-256, initializes SQLite and runs deployment verification.
# Usage:
#   .\scripts\install.ps1
#   .\scripts\install.ps1 -DownloadWeights
#   .\scripts\install.ps1 -VenvPath D:\CF\ai-store-assistant\.cache\cp10\fresh\venv -DataDir ... -ConfigDir ... -LogDir ... -ModelsDir ...
param(
    [switch]$SkipPackages,
    [switch]$ForceReinstall,
    [switch]$DownloadWeights,
    [switch]$AllowMissingWeights,
    [switch]$HardenPermissions,
    [string]$VenvPath = "",
    [string]$DataDir = "",
    [string]$ConfigDir = "",
    [string]$LogDir = "",
    [string]$ModelsDir = "",
    [string]$PythonExe = "D:\CF\tools\python311\tools\python.exe"
)

$ErrorActionPreference = "Stop"
$WorkspaceRoot = "D:\CF"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
if (-not $ProjectRoot.StartsWith($WorkspaceRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
    Write-Error "Project must stay inside $WorkspaceRoot"
    exit 1
}
$EnvScript = "D:\CF\tools\env.ps1"
if (-not (Test-Path -LiteralPath $EnvScript)) {
    Write-Error "Missing environment script: $EnvScript"
    exit 1
}
. $EnvScript

function Assert-InsideWorkspace([string]$PathValue, [string]$Label) {
    $full = [System.IO.Path]::GetFullPath($PathValue)
    if (-not ($full -eq $WorkspaceRoot -or $full.StartsWith($WorkspaceRoot + "\", [System.StringComparison]::OrdinalIgnoreCase))) {
        Write-Error "${Label} must stay inside ${WorkspaceRoot}: $full"
        exit 1
    }
    return $full
}

if (-not $VenvPath) { $VenvPath = Join-Path $ProjectRoot ".venv" }
$VenvPath = Assert-InsideWorkspace $VenvPath "VenvPath"
$DataDirFinal = if ($DataDir) { Assert-InsideWorkspace $DataDir "DataDir" } else { $env:STORE_ASSISTANT_DATA_DIR }
$ConfigDirFinal = if ($ConfigDir) { Assert-InsideWorkspace $ConfigDir "ConfigDir" } else { $env:STORE_ASSISTANT_CONFIG_DIR }
$LogDirFinal = if ($LogDir) { Assert-InsideWorkspace $LogDir "LogDir" } else { $env:STORE_ASSISTANT_LOG_DIR }
$ModelsDirFinal = if ($ModelsDir) { Assert-InsideWorkspace $ModelsDir "ModelsDir" } else { $env:STORE_ASSISTANT_MODELS_DIR }
if (-not $ModelsDirFinal) { $ModelsDirFinal = Join-Path $ProjectRoot "models" }
$env:STORE_ASSISTANT_DATA_DIR = $DataDirFinal
$env:STORE_ASSISTANT_CONFIG_DIR = $ConfigDirFinal
$env:STORE_ASSISTANT_LOG_DIR = $LogDirFinal
$env:STORE_ASSISTANT_MODELS_DIR = $ModelsDirFinal

if (-not (Test-Path -LiteralPath $PythonExe)) {
    Write-Error "Missing base Python interpreter: $PythonExe"
    exit 1
}
$pyVersion = & $PythonExe -c "import sys; print('.'.join(map(str, sys.version_info[:2])))"
if ($LASTEXITCODE -ne 0 -or $pyVersion.Trim() -ne "3.11") {
    Write-Error "Python 3.11.x is required at $PythonExe (found $pyVersion)"
    exit 1
}

$venvPython = Join-Path $VenvPath "Scripts\python.exe"
if ((Test-Path -LiteralPath $VenvPath) -and -not (Test-Path -LiteralPath $venvPython)) {
    Write-Error "Existing venv path is missing Scripts\python.exe: $VenvPath"
    exit 1
}
if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host "Creating virtualenv at $VenvPath ..."
    & $PythonExe -m venv $VenvPath
    if ($LASTEXITCODE -ne 0) { Write-Error "Virtualenv creation failed"; exit 1 }
}

$lockFile = Join-Path $ProjectRoot "requirements.lock.txt"
if (-not (Test-Path -LiteralPath $lockFile)) { Write-Error "Missing lock file: $lockFile"; exit 1 }
if (-not $SkipPackages) {
    $lockHash = (Get-FileHash -LiteralPath $lockFile -Algorithm SHA256).Hash.ToLower()
    $marker = Join-Path $VenvPath ".cp10-dependencies.lock.sha256"
    $installed = (Test-Path -LiteralPath $marker) -and ((Get-Content -LiteralPath $marker -Raw).Trim() -eq $lockHash)
    if ($ForceReinstall -or -not $installed) {
        Write-Host "Installing pinned dependencies from requirements.lock.txt ..."
        & $venvPython -m pip install --disable-pip-version-check --no-input -r $lockFile
        if ($LASTEXITCODE -ne 0) { Write-Error "Pinned dependency installation failed"; exit 1 }
        Set-Content -LiteralPath $marker -Value $lockHash -NoNewline
    } else {
        Write-Host "Pinned dependencies already match requirements.lock.txt."
    }
}

$modelsTarget = $ModelsDirFinal
New-Item -ItemType Directory -Force -Path $modelsTarget | Out-Null
$modelPath = Join-Path $modelsTarget "yolov8n.pt"
$baselineSha = "f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36"
if (-not (Test-Path -LiteralPath $modelPath)) {
    if ($DownloadWeights) {
        $url = "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt"
        $tmp = "$modelPath.part"
        if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force }
        Write-Host "Downloading production weights from $url ..."
        & curl.exe -L --fail --silent --show-error -o $tmp $url
        if ($LASTEXITCODE -ne 0) {
            if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force }
            Write-Error "Weight download failed"
            exit 1
        }
        $downloaded = (Get-FileHash -LiteralPath $tmp -Algorithm SHA256).Hash.ToLower()
        if ($downloaded -ne $baselineSha) {
            Remove-Item -LiteralPath $tmp -Force
            Write-Error "Downloaded weights SHA-256 mismatch (expected $baselineSha)"
            exit 1
        }
        Move-Item -LiteralPath $tmp -Destination $modelPath
    } elseif (-not $AllowMissingWeights) {
        Write-Error "Missing $modelPath. Re-run with -DownloadWeights or copy the verified file."
        exit 1
    }
} else {
    $actual = (Get-FileHash -LiteralPath $modelPath -Algorithm SHA256).Hash.ToLower()
    if ($actual -ne $baselineSha) {
        Write-Error "Existing weights at $modelPath do not match the verified production SHA-256; refusing to continue."
        exit 1
    }
}

Write-Host "Initializing database and workspace directories ..."
& $venvPython -m store_assistant init-db | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Error "Database initialization failed"; exit 1 }

if ($HardenPermissions) {
    $hardening = Join-Path $PSScriptRoot "harden-permissions.ps1"
    & $hardening -DataDir $DataDirFinal -ConfigDir $ConfigDirFinal -LogDir $LogDirFinal -ModelsDir $modelsTarget
    if ($LASTEXITCODE -ne 0) { Write-Error "Permission hardening failed"; exit 1 }
    $env:STORE_ASSISTANT_DATA_DIR = $DataDirFinal
    $env:STORE_ASSISTANT_CONFIG_DIR = $ConfigDirFinal
    $env:STORE_ASSISTANT_LOG_DIR = $LogDirFinal
    $env:STORE_ASSISTANT_MODELS_DIR = $ModelsDirFinal
}

$verify = Join-Path $PSScriptRoot "verify-deployment.ps1"
$verifyArgs = @{
    VenvPath = $VenvPath
    DataDir = $DataDirFinal
    ConfigDir = $ConfigDirFinal
    LogDir = $LogDirFinal
    ModelsDir = $modelsTarget
}
if ($AllowMissingWeights) { $verifyArgs["AllowMissingWeights"] = $true }
& $verify @verifyArgs
if ($LASTEXITCODE -ne 0) {
    Write-Error "Deployment verification failed"
    exit 1
}
Write-Host "Installation and deployment verification complete."
exit 0
