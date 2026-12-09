#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("lng_kb", "lng_kb_eval")]
    [string]$Database,
    [string]$Password = ""
)

$ErrorActionPreference = "Stop"

function Fail([string]$Message) {
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

function Read-DotEnvValue([string]$Key) {
    $envPath = Join-Path $Root ".env"
    if (-not (Test-Path $envPath)) {
        return $null
    }
    foreach ($line in Get-Content -LiteralPath $envPath -Encoding UTF8) {
        $text = $line.Trim()
        if (-not $text -or $text.StartsWith("#") -or -not $text.Contains("=")) {
            continue
        }
        $parts = $text -split "=", 2
        if ($parts[0].Trim() -eq $Key) {
            return $parts[1].Trim().Trim('"').Trim("'")
        }
    }
    return $null
}

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Fail "Missing .venv\Scripts\python.exe. Run this script from the project checkout with its virtual environment."
}

if (-not $Password) {
    $Password = $env:KINGBASE_PASSWORD
}
if (-not $Password) {
    $Password = Read-DotEnvValue "KINGBASE_PASSWORD"
}
if (-not $Password) {
    $secure = Read-Host "Enter the KingbaseES system password" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $Password = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}
if (-not $Password) {
    Fail "Password must not be empty."
}

if (-not $env:KINGBASE_HOST) { $env:KINGBASE_HOST = Read-DotEnvValue "KINGBASE_HOST" }
if (-not $env:KINGBASE_HOST) { $env:KINGBASE_HOST = "127.0.0.1" }
if (-not $env:KINGBASE_PORT) { $env:KINGBASE_PORT = Read-DotEnvValue "KINGBASE_PORT" }
if (-not $env:KINGBASE_PORT) { $env:KINGBASE_PORT = "54321" }
if (-not $env:KINGBASE_USER) { $env:KINGBASE_USER = Read-DotEnvValue "KINGBASE_USER" }
if (-not $env:KINGBASE_USER) { $env:KINGBASE_USER = "system" }

$env:KINGBASE_DB = $Database
$env:KINGBASE_PASSWORD = $Password
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

$pythonArgs = @("scripts\\load_kb_leaves.py")
if ($Database -eq "lng_kb") {
    $pythonArgs += "--allow-baseline"
}

Write-Host "Importing baseline leaves into $Database ..."
Write-Host "  $python $($pythonArgs -join ' ')"
& $python @pythonArgs
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "Import finished: $Database"
