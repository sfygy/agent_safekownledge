#Requires -Version 5.1
$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "import_kingbase.ps1") -Database "lng_kb_eval"
exit $LASTEXITCODE
