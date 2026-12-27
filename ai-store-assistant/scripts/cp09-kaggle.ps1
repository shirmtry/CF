# Run in a separate PowerShell process. Never forward CLI stdout/stderr directly.
param(
    [ValidateSet('check', 'status', 'submit', 'collect')][string]$Action = 'check',
    [ValidatePattern('^cp09-[a-f0-9]{12}$')][string]$RunId,
    [ValidateRange(1, 1000000)][int]$Version = 1
)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\cp09-env.ps1"
$credentialPath = 'C:\Users\dinht\.kaggle\kaggle.json'
try {
    if (!(Test-Path -LiteralPath $credentialPath -PathType Leaf)) { throw 'Missing' }
    $item = Get-Item -LiteralPath $credentialPath -Force
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or !$item.Length) { throw 'Invalid' }
} catch {
    throw 'BLOCKED - Kaggle credential file missing, inaccessible or invalid. API not contacted.'
}
# Keep the SDK's automatic token and profile lookups in a new, empty D: directory.
$profileDir = Join-Path $cp09 ('kaggle\session-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $profileDir | Out-Null
$env:USERPROFILE = $profileDir
$env:HOME = $profileDir
$env:HOMEPATH = $profileDir.Substring(2)
$env:KAGGLE_CONFIG_DIR = $profileDir
try {
    # Only the short-lived Python process reads the file and sets authentication variables.
    $env:PYTHONPATH = "$cp09\cli"
    if ($Action -in @('status', 'collect')) {
        if (!$RunId) { throw 'Specify a run ID' }
        & $python -m training.account $Action $RunId $Version
    } else {
        & $python -m training.account $Action
    }
    if ($LASTEXITCODE) { throw 'BLOCKED - Kaggle action failed' }
} finally {
    $env:KAGGLE_USERNAME = $null
    $env:KAGGLE_KEY = $null
    $env:KAGGLE_API_TOKEN = $null
    $env:PYTHONPATH = $null
    $env:HOME = $cp09
    $env:USERPROFILE = $cp09
    $env:HOMEPATH = $cp09.Substring(2)
    $env:KAGGLE_CONFIG_DIR = "$cp09\kaggle"
}
