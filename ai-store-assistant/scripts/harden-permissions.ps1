# Restrict Windows ACLs on sensitive project data (evidence, DB, logs, .env, models).
# Uses SIDs so it works on localized Windows. Run only for the pilot host owner.
# Usage: .\scripts\harden-permissions.ps1 [-DataDir ...] [-LogDir ...] [-ModelsDir ...] [-WhatIfOnly]
param(
    [string]$DataDir = "",
    [string]$LogDir = "",
    [string]$ModelsDir = "",
    [string]$ConfigDir = "",
    [switch]$WhatIfOnly
)

$ErrorActionPreference = "Stop"
$WorkspaceRoot = "D:\CF"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PreData = $env:STORE_ASSISTANT_DATA_DIR
$PreLog = $env:STORE_ASSISTANT_LOG_DIR
$PreConfig = $env:STORE_ASSISTANT_CONFIG_DIR
. "D:\CF\tools\env.ps1"

function Assert-InsideWorkspace([string]$PathValue, [string]$Label) {
    $full = [System.IO.Path]::GetFullPath($PathValue)
    if (-not ($full -eq $WorkspaceRoot -or $full.StartsWith($WorkspaceRoot + "\", [System.StringComparison]::OrdinalIgnoreCase))) {
        Write-Error "${Label} must stay inside ${WorkspaceRoot}: $full"
        exit 1
    }
    return $full
}

if (-not $DataDir) { $DataDir = if ($PreData) { $PreData } else { $env:STORE_ASSISTANT_DATA_DIR } }
if (-not $LogDir) { $LogDir = if ($PreLog) { $PreLog } else { $env:STORE_ASSISTANT_LOG_DIR } }
if (-not $ModelsDir) { $ModelsDir = Join-Path $ProjectRoot "models" }
if (-not $ConfigDir) { $ConfigDir = if ($PreConfig) { $PreConfig } else { $env:STORE_ASSISTANT_CONFIG_DIR } }
$icaclsExe = Join-Path $env:SystemRoot "System32\icacls.exe"
if (-not (Test-Path -LiteralPath $icaclsExe)) { $icaclsExe = "icacls.exe" }

$currentSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$adminSid = "S-1-5-32-544"
$systemSid = "S-1-5-18"
$targets = @(
    @{ Path = $DataDir; Kind = "directory"; Label = "data" },
    @{ Path = (Join-Path $DataDir "evidence"); Kind = "directory"; Label = "evidence" },
    @{ Path = $LogDir; Kind = "directory"; Label = "logs" },
    @{ Path = $ModelsDir; Kind = "directory"; Label = "models" },
    @{ Path = (Join-Path $ProjectRoot ".env"); Kind = "file"; Label = ".env" }
)
if ($ConfigDir) { $targets += @{ Path = $ConfigDir; Kind = "directory"; Label = "config" } }

foreach ($target in $targets) {
    $full = Assert-InsideWorkspace $target.Path $target.Label
    if (-not (Test-Path -LiteralPath $full)) {
        if ($target.Kind -eq "file") { Write-Host "[SKIP] $($target.Label) not present: $full"; continue }
        New-Item -ItemType Directory -Force -Path $full | Out-Null
    }
    $suffix = if ($target.Kind -eq "directory") { "(OI)(CI)F" } else { "F" }
    if ($WhatIfOnly) {
        Write-Host "[WHATIF] icacls $full /inheritance:r /grant:r `"*${currentSid}:$suffix`" `"*${systemSid}:$suffix`" `"*${adminSid}:$suffix`""
        continue
    }
    & $icaclsExe $full /inheritance:r /grant:r "*${currentSid}:$suffix" "*${systemSid}:$suffix" "*${adminSid}:$suffix" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Error "icacls failed for $full"
        exit 1
    }
    Write-Host "[PASS] restricted ACL applied: $($target.Label) -> $full"
}
exit 0
