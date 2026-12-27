# Create a consistent SQLite backup under D:\CF.
# Usage: .\scripts\backup.ps1 [-Output D:\CF\ai-store-assistant\data\backups\manual.db] [-Force]
param(
    [string]$Output = "",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
. "D:\CF\tools\env.ps1"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
Set-Location -LiteralPath $ProjectRoot
$args = @("-m", "store_assistant", "backup")
if ($Output) { $args += @("--output", $Output) }
if ($Force) { $args += "--force" }
& $Python @args
exit $LASTEXITCODE
