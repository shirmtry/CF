# Health + readiness check for AI Store Assistant.
# Usage: .\scripts\healthcheck.ps1 [-BindHost 127.0.0.1] [-Port 8000] [-RequireReadiness]
# The API key is read from STORE_ASSISTANT_API_KEY (never printed).
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000,
    [string]$ApiKey = $env:STORE_ASSISTANT_API_KEY,
    [switch]$RequireReadiness
)

$ErrorActionPreference = "Stop"
$base = "http://$BindHost`:$Port"
try {
    $health = Invoke-RestMethod -Method Get -Uri "$base/health" -TimeoutSec 5
} catch {
    Write-Host "UNHEALTHY: cannot reach $base/health ($($_.Exception.Message))" -ForegroundColor Red
    exit 1
}
$health | ConvertTo-Json -Depth 6
if ($health.status -ne "ok") {
    Write-Host "UNHEALTHY: status=$($health.status)" -ForegroundColor Red
    exit 1
}

if ($RequireReadiness) {
    $headers = @{}
    if ($ApiKey) { $headers["X-API-Key"] = $ApiKey }
    try {
        $readiness = Invoke-RestMethod -Method Get -Uri "$base/api/readiness" -Headers $headers -TimeoutSec 10
    } catch {
        Write-Host "READINESS FAILED: $($_.Exception.Message)" -ForegroundColor Red
        exit 2
    }
    Write-Host ("Readiness: valid=" + $readiness.valid + " mode=" + $readiness.mode + " env=" + $readiness.environment)
    $readiness.statuses.PSObject.Properties | ForEach-Object { Write-Host ("  {0,-18} {1}" -f $_.Name, $_.Value) }
    if (-not $readiness.valid) {
        Write-Host "Configuration is NOT valid for this environment." -ForegroundColor Red
        exit 2
    }
}
Write-Host "OK"
exit 0
