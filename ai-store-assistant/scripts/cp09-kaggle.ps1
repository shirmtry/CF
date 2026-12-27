# Run in a separate PowerShell process. Never forward CLI stdout/stderr directly.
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
    & $python -m training.account
    if ($LASTEXITCODE) { throw 'BLOCKED - Kaggle preflight failed' }
} finally {
    $auth = $null
    $env:KAGGLE_USERNAME = $null
    $env:KAGGLE_KEY = $null
    $env:PYTHONPATH = $null
}
