# Roll back to the known-good production baseline:
#   1) stop the server, 2) verify models\yolov8n.pt SHA-256, 3) optionally restore a
#   validated SQLite backup, 4) re-verify deployment, 5) optionally start again.
# Candidate weights are never selected implicitly; omitting --model uses baseline.
# Usage:
#   .\scripts\rollback.ps1
#   .\scripts\rollback.ps1 -BackupPath D:\CF\ai-store-assistant\data\backups\good.db -Yes -Start
param(
    [string]$BackupPath = "",
    [switch]$Yes,
    [switch]$Start,
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$WorkspaceRoot = "D:\CF"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
. "D:\CF\tools\env.ps1"
$python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$baselineSha = "f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36"

$pidFile = Join-Path $ProjectRoot "logs\server.pid"
if (Test-Path -LiteralPath $pidFile) {
    Write-Host "Stopping the server before rollback ..."
    & (Join-Path $PSScriptRoot "stop.ps1")
    if ($LASTEXITCODE -ne 0) { Write-Error "Failed to stop the server"; exit 1 }
}

$weights = Join-Path $ProjectRoot "models\yolov8n.pt"
if (-not (Test-Path -LiteralPath $weights)) {
    Write-Error "Production baseline weights missing: $weights"
    exit 1
}
$actual = (Get-FileHash -LiteralPath $weights -Algorithm SHA256).Hash.ToLower()
if ($actual -ne $baselineSha) {
    Write-Error "Production baseline weights SHA-256 mismatch. Expected $baselineSha, got $actual. Restore the verified yolov8n.pt before continuing."
    exit 1
}
Write-Host "[PASS] production baseline weights verified: $actual"

if ($BackupPath) {
    if (-not $Yes) {
        Write-Error "Restoring a backup overwrites the live database; re-run with -Yes."
        exit 1
    }
    $fullBackup = [System.IO.Path]::GetFullPath($BackupPath)
    if (-not $fullBackup.StartsWith($WorkspaceRoot + "\", [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Error "BackupPath must stay inside $WorkspaceRoot"
        exit 1
    }
    & $python -m store_assistant restore --input $fullBackup
    if ($LASTEXITCODE -ne 0) { Write-Error "Database restore failed"; exit 1 }
    Write-Host "[PASS] database restored from $fullBackup"
}

$verify = Join-Path $PSScriptRoot "verify-deployment.ps1"
& $verify -BindHost $BindHost -Port $Port
if ($LASTEXITCODE -ne 0) {
    Write-Host "[WARN] deployment verification reported issues; review before starting."
}

if ($Start) {
    & (Join-Path $PSScriptRoot "start.ps1") -BindHost $BindHost -Port $Port
    exit $LASTEXITCODE
}
Write-Host "Rollback complete: production baseline active on next start (candidate overrides removed)."
exit 0
