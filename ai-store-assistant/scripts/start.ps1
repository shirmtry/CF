# Start AI Store Assistant (Windows-native, D: only).
# Usage:
#   .\scripts\start.ps1                       # foreground on 127.0.0.1:8000
#   .\scripts\start.ps1 -Port 8010
#   .\scripts\start.ps1 -Background           # detached; stop with .\scripts\stop.ps1
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$Background,
    [string]$LogLevel = "info"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$EnvScript = "D:\CF\tools\env.ps1"
if (-not (Test-Path -LiteralPath $EnvScript)) {
    Write-Error "Missing environment script: $EnvScript"
    exit 1
}
. $EnvScript
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    Write-Error "Missing virtualenv interpreter: $Python"
    exit 1
}
Set-Location -LiteralPath $ProjectRoot

# Refuse to start when configuration is invalid for this environment.
& $Python -m store_assistant validate-config --host $BindHost --port $Port | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Configuration validation failed; run .\scripts\validate-config.ps1 for details." -ForegroundColor Red
    & $Python -m store_assistant validate-config --host $BindHost --port $Port
    exit 1
}

if ($Background) {
    $logDir = Join-Path $ProjectRoot "logs"
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    $stdout = Join-Path $logDir "server.stdout.log"
    $stderr = Join-Path $logDir "server.stderr.log"
    $proc = Start-Process -FilePath $Python `
        -ArgumentList @("-m", "store_assistant", "serve", "--host", $BindHost, "--port", $Port, "--log-level", $LogLevel) `
        -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    $healthUrl = "http://$BindHost`:$Port/health"
    $ready = $false
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 500
        try {
            $resp = Invoke-RestMethod -Method Get -Uri $healthUrl -TimeoutSec 2
            if ($resp.status -eq "ok") { $ready = $true; break }
        } catch { }
    }
    if ($ready) {
        Write-Host "AI Store Assistant started in background (pid $($proc.Id))."
        Write-Host "Dashboard: http://$BindHost`:$Port/  Swagger: http://$BindHost`:$Port/docs"
        Write-Host "Logs: $logDir\store_assistant.log"
        exit 0
    }
    Write-Host "Server did not become healthy within 20s. Check $stderr and $logDir\store_assistant.log" -ForegroundColor Red
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    exit 1
}

Write-Host "Starting AI Store Assistant on http://$BindHost`:$Port (Ctrl+C to stop)..."
& $Python -m store_assistant serve --host $BindHost --port $Port --log-level $LogLevel
exit $LASTEXITCODE
