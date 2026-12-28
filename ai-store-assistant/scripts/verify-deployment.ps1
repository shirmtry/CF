# Verify a Windows deployment: pinned dependencies, model hash, DB integrity,
# disk space, configuration, ACL exposure and server network binding.
# Usage: .\scripts\verify-deployment.ps1 [-VenvPath ...] [-DataDir ...] [-LogDir ...] [-ModelsDir ...] [-BindHost 127.0.0.1] [-Port 8000]
param(
    [string]$VenvPath = "",
    [string]$DataDir = "",
    [string]$ConfigDir = "",
    [string]$LogDir = "",
    [string]$ModelsDir = "",
    [string]$BindHost = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$AllowMissingWeights,
    [switch]$SkipAcl,
    [switch]$SkipPython
)

$ErrorActionPreference = "Stop"
$WorkspaceRoot = "D:\CF"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PreData = $env:STORE_ASSISTANT_DATA_DIR
$PreConfig = $env:STORE_ASSISTANT_CONFIG_DIR
$PreLog = $env:STORE_ASSISTANT_LOG_DIR
$PreModels = $env:STORE_ASSISTANT_MODELS_DIR
. "D:\CF\tools\env.ps1"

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
if ($DataDir) { $env:STORE_ASSISTANT_DATA_DIR = Assert-InsideWorkspace $DataDir "DataDir" } elseif ($PreData) { $env:STORE_ASSISTANT_DATA_DIR = $PreData }
if ($ConfigDir) { $env:STORE_ASSISTANT_CONFIG_DIR = Assert-InsideWorkspace $ConfigDir "ConfigDir" } elseif ($PreConfig) { $env:STORE_ASSISTANT_CONFIG_DIR = $PreConfig }
if ($LogDir) { $env:STORE_ASSISTANT_LOG_DIR = Assert-InsideWorkspace $LogDir "LogDir" } elseif ($PreLog) { $env:STORE_ASSISTANT_LOG_DIR = $PreLog }
if ($ModelsDir) { $env:STORE_ASSISTANT_MODELS_DIR = Assert-InsideWorkspace $ModelsDir "ModelsDir" } elseif ($PreModels) { $env:STORE_ASSISTANT_MODELS_DIR = $PreModels }
Set-Location -LiteralPath $ProjectRoot

$python = Join-Path $VenvPath "Scripts\python.exe"
$failures = 0

if (-not $SkipPython) {
    if (-not (Test-Path -LiteralPath $python)) {
        Write-Host "[FAIL] python: missing virtualenv interpreter $python"
        exit 1
    }
    $pyArgs = @("-m", "store_assistant", "verify-deployment")
    if ($AllowMissingWeights) { $pyArgs += "--allow-missing-weights" }
    $output = & $python @pyArgs
    $pyExit = $LASTEXITCODE
    if ($pyExit -ne 0) { $failures += 1 }
    $output | ForEach-Object { Write-Host $_ }
    if ($pyExit -eq 0) {
        Write-Host "[PASS] python-deployment-checks"
    } else {
        Write-Host "[FAIL] python-deployment-checks (exit $pyExit)"
    }
}

if (-not $SkipAcl) {
    $dataDir = $env:STORE_ASSISTANT_DATA_DIR
    $logDir = $env:STORE_ASSISTANT_LOG_DIR
    $modelsDir = $env:STORE_ASSISTANT_MODELS_DIR
    if (-not $modelsDir) { $modelsDir = Join-Path $ProjectRoot "models" }
    $aclTargets = @(
        @{ Path = $dataDir; Label = "data" },
        @{ Path = (Join-Path $dataDir "evidence"); Label = "evidence" },
        @{ Path = (Join-Path $dataDir "store_assistant.db"); Label = "database" },
        @{ Path = $logDir; Label = "logs" },
        @{ Path = (Join-Path $ProjectRoot ".env"); Label = ".env" }
    )
    foreach ($item in $aclTargets) {
        $path = $item.Path
        if (-not (Test-Path -LiteralPath $path)) {
            Write-Host "[NOT_VERIFIABLE] acl:$($item.Label) not present ($path)"
            continue
        }
        $acl = Get-Acl -LiteralPath $path
        $broad = @()
        foreach ($rule in $acl.Access) {
            if ($rule.AccessControlType -ne "Allow") { continue }
            $identity = [string]$rule.IdentityReference
            if ($identity -notmatch "(Everyone|BUILTIN\\Users|Authenticated Users)") { continue }
            $rights = [string]$rule.FileSystemRights
            if ($rights -match "(Write|Modify|FullControl|AppendData|CreateFiles|Delete)") {
                $broad += "$identity [$rights]"
            }
        }
        if ($broad.Count -gt 0) {
            $failures += 1
            Write-Host "[FAIL] acl:$($item.Label) broad write access: $($broad -join '; ')"
        } else {
            Write-Host "[PASS] acl:$($item.Label) no broad write access"
        }
    }
}

Write-Host "--- network / firewall ---"
try {
    $listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop
    if (-not $listeners) {
        Write-Host "[NOT_VERIFIABLE] server not listening on port $Port"
    } else {
        $addresses = @($listeners | Select-Object -ExpandProperty LocalAddress -Unique)
        $nonLoopback = @($addresses | Where-Object { $_ -notin @("127.0.0.1", "::1", "localhost") })
        if ($nonLoopback.Count -eq 0) {
            Write-Host "[PASS] network:bound only to loopback ($($addresses -join ', '))"
        } elseif ($env:STORE_ASSISTANT_API_KEY) {
            Write-Host "[WARN] network:bound to non-loopback ($($nonLoopback -join ', ')); API key set; ensure firewall/TLS are configured externally"
        } else {
            $failures += 1
            Write-Host "[FAIL] network:bound to non-loopback ($($nonLoopback -join ', ')) without STORE_ASSISTANT_API_KEY"
        }
    }
} catch {
    Write-Host "[NOT_VERIFIABLE] network:port $Port not listening or query unavailable"
}
try {
    $profiles = Get-NetFirewallProfile -ErrorAction Stop | Select-Object Name, Enabled
    $disabled = @($profiles | Where-Object { -not $_.Enabled })
    if ($disabled.Count -gt 0) {
        Write-Host "[WARN] firewall:disabled profiles: $((@($disabled | ForEach-Object Name)) -join ', ')"
    } else {
        Write-Host "[PASS] firewall:all Windows firewall profiles enabled"
    }
} catch {
    Write-Host "[NOT_VERIFIABLE] firewall:profile state unavailable without elevation"
}

if ($failures -gt 0) {
    Write-Host "Deployment verification FAILED ($failures failed check group(s))."
    exit 1
}
Write-Host "Deployment verification PASSED."
exit 0
