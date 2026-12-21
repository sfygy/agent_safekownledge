#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$ImageTar = "",
    [string]$Image = "kingbase_v009r001c010b0004_single_x86:v1",
    [string]$ContainerName = "kingbase",
    [int]$Port = 54321,
    [string]$VolumeName = "kingbase_data",
    [string]$Password = ""
)

$ErrorActionPreference = "Stop"

function Fail([string]$Message) {
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

function Info([string]$Message) {
    Write-Host $Message
}

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

# Docker must be running with the Linux engine.
docker version | Out-Null
if ($LASTEXITCODE -ne 0) {
    Fail "Docker is not available. Start Docker Desktop first."
}
$osType = (docker info --format '{{.OSType}}' | Out-String).Trim()
if ($osType -ne "linux") {
    Fail "Docker must use the Linux engine. Current: $osType"
}

# Load the Kingbase image when it is not present yet.
$images = docker image ls --format '{{.Repository}}:{{.Tag}}'
$imageReady = $images -contains $Image
if (-not $imageReady) {
    if (-not $ImageTar -or -not (Test-Path $ImageTar)) {
        Fail "Image $Image is missing. Obtain the KingbaseES image yourself, then tag it as $Image, or pass -Image <your-image:tag>, or pass -ImageTar <path-to-tar>."
    }
    Info "Loading image from $ImageTar ..."
    docker load -i $ImageTar
    if ($LASTEXITCODE -ne 0) {
        Fail "docker load failed."
    }
}

# Reuse an existing container, otherwise create one.
$existing = docker ps -a --filter "name=^/${ContainerName}$" --format '{{.Names}}'
if ($existing -eq $ContainerName) {
    $running = (docker inspect -f '{{.State.Running}}' $ContainerName | Out-String).Trim()
    if ($running -ne "true") {
        docker start $ContainerName | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Fail "Failed to start existing container $ContainerName."
        }
    }
    Info "Container $ContainerName already exists; reusing it."
    Info "Make sure LOCAL_DB_PASSWORD in .env matches the password used when it was created."
} else {
    if (-not $Password -and $env:LOCAL_DB_PASSWORD) {
        $Password = $env:LOCAL_DB_PASSWORD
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
    if ($Password -notmatch '^[A-Za-z0-9._-]+$') {
        Fail "Use only letters, digits, dot, underscore or hyphen in the local password."
    }

    $ports = docker ps --format '{{.Names}} {{.Ports}}'
    if ($ports -match ":$Port->") {
        Fail "Port $Port is already used by another container."
    }

    docker volume create $VolumeName | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Fail "Failed to create volume $VolumeName."
    }

    docker run -d --name $ContainerName --restart unless-stopped `
        -p "127.0.0.1:${Port}:54321" `
        -e NEED_START=yes `
        -e DB_USER=system `
        -e "DB_PASSWORD=$Password" `
        -e DB_MODE=pg `
        -e ENCODING=utf8 `
        -v "${VolumeName}:/home/kingbase/userdata" `
        $Image | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Fail "docker run failed."
    }
    Info "Container $ContainerName created on 127.0.0.1:$Port."
}

# Wait until the maintenance database accepts connections.
Info "Waiting for KingbaseES ..."
$deadline = (Get-Date).AddSeconds(90)
$ready = $false
while ((Get-Date) -lt $deadline) {
    docker exec $ContainerName bash -lc 'export PGPASSWORD="$DB_PASSWORD"; /home/kingbase/install/kingbase/bin/ksql -U "$DB_USER" -d kingbase -tA -c ''SELECT 1;''' *> $null
    if ($LASTEXITCODE -eq 0) {
        $ready = $true
        break
    }
    Start-Sleep -Seconds 2
}
if (-not $ready) {
    Fail "KingbaseES did not become ready in 90s. Check: docker logs $ContainerName"
}

Info "KingbaseES is ready at 127.0.0.1:$Port."
Info "Next:"
Info "  1. Put LOCAL_DB_PASSWORD in .env (same password)."
Info "  2. Run .\scripts\import_lng_kb.ps1"
Info "  3. Run .\scripts\import_lng_kb_eval.ps1"
