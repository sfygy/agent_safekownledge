# Build the app image and write the offline handoff folder.
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

docker build -t lng-safety-kb:0.1.0 .
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$Dest = Join-Path $Root "dist\交付"
New-Item -ItemType Directory -Force -Path $Dest | Out-Null

$Tar = Join-Path $Dest "lng-safety-kb.tar"
if (Test-Path $Tar) {
    Remove-Item -Force $Tar
}
docker save -o $Tar lng-safety-kb:0.1.0
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Copy-Item -Force (Join-Path $Root "compose.yaml") (Join-Path $Dest "compose.yaml")
Copy-Item -Force (Join-Path $Root ".env.example") (Join-Path $Dest ".env.example")
Copy-Item -Force (Join-Path $Root "docs\archive\初搭建智能体\智能体交付说明.md") (Join-Path $Dest "交付说明.md")

Write-Host "交付目录: $Dest"
