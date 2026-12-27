# Stop the AI Store Assistant server started by start.ps1 / serve.
# Reads logs\server.pid, terminates the process and removes the stale PID file.
param(
    [int]$TimeoutSeconds = 10
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $ProjectRoot "logs\server.pid"
if (-not (Test-Path -LiteralPath $PidFile)) {
    Write-Host "No server.pid found; server is not running (or was started without the PID file)."
    exit 0
}
$raw = (Get-Content -LiteralPath $PidFile -Raw).Trim()
$serverPid = 0
if (-not [int]::TryParse($raw, [ref]$serverPid) -or $serverPid -le 0) {
    Write-Host "Invalid server.pid content; removing stale file." -ForegroundColor Yellow
    Remove-Item -LiteralPath $PidFile -Force
    exit 0
}
$proc = Get-Process -Id $serverPid -ErrorAction SilentlyContinue
if ($null -eq $proc) {
    Write-Host "Server process $serverPid is not running; removing stale PID file."
    Remove-Item -LiteralPath $PidFile -Force
    exit 0
}
Write-Host "Stopping AI Store Assistant (pid $serverPid)..."
Stop-Process -Id $serverPid -ErrorAction SilentlyContinue
$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 300
    if ($null -eq (Get-Process -Id $serverPid -ErrorAction SilentlyContinue)) { break }
}
if ($null -ne (Get-Process -Id $serverPid -ErrorAction SilentlyContinue)) {
    Write-Host "Process still alive; forcing termination." -ForegroundColor Yellow
    & taskkill /PID $serverPid /T /F | Out-Null
}
Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
Write-Host "Server stopped."
exit 0
