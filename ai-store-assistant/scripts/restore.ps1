# Restore the SQLite database from a validated backup. Stop the server first.
# Usage: .\scripts\restore.ps1 -Input D:\CF\ai-store-assistant\data\backups\file.db [-Yes]
param(
    [Parameter(Mandatory = $true)][string]$Input,
    [switch]$Yes
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
. "D:\CF\tools\env.ps1"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
Set-Location -LiteralPath $ProjectRoot
if (-not $Yes) {
    $answer = Read-Host "Restore will overwrite the live database. Type YES to continue"
    if ($answer -ne "YES") { Write-Host "Aborted."; exit 1 }
}
& $Python -m store_assistant restore --input $Input
exit $LASTEXITCODE
