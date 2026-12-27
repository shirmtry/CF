# Run in a separate PowerShell process. Never forward CLI stdout/stderr directly.
param(
    [ValidateSet('check', 'submit', 'collect')][string]$Action = 'check',
    [ValidatePattern('^cp09-[a-f0-9]{12}$')][string]$RunId,
    [ValidateRange(1, 1000000)][int]$Version = 1
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\cp09-env.ps1"
$authFile = 'C:\kaggle\kaggle.json'
if (![IO.File]::Exists($authFile)) { throw 'BLOCKED - Kaggle JSON missing' }
try {
    try { $auth = [IO.File]::ReadAllText($authFile) | ConvertFrom-Json -ErrorAction Stop }
    catch { throw 'BLOCKED - unreadable or invalid Kaggle JSON' }
    if ($auth.username -isnot [string] -or $auth.key -isnot [string] -or
        !$auth.username.Trim() -or !$auth.key.Trim()) { throw 'BLOCKED - missing Kaggle fields' }
    $env:PYTHONPATH = "$cp09\cli"
    $env:KAGGLE_USERNAME = $auth.username.Trim()
    $env:KAGGLE_KEY = $auth.key.Trim()
    if ($Action -eq 'collect') {
        if (!$RunId) { throw 'Collection requires a run ID' }
        & $python -m training.account collect $RunId $Version
    } else {
        & $python -m training.account $Action
    }
    if ($LASTEXITCODE) { throw 'BLOCKED - Kaggle preflight failed' }
} finally {
    $auth = $null
    $env:KAGGLE_USERNAME = $null
    $env:KAGGLE_KEY = $null
    $env:PYTHONPATH = $null
}
