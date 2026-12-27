# Validate configuration / readiness for the current environment.
# Usage: .\scripts\validate-config.ps1 [-BindHost 127.0.0.1] [-Port 8000] [-Strict]
param(
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$Strict
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
. "D:\CF\tools\env.ps1"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
Set-Location -LiteralPath $ProjectRoot
$args = @("-m", "store_assistant", "validate-config", "--host", $BindHost, "--port", $Port)
if ($Strict) { $args += "--strict" }
& $Python @args
exit $LASTEXITCODE
