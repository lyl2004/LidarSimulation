[CmdletBinding()]
param(
    [string]$Tag = "lidarsimulation:1.0",
    [string]$OutputTar = "lidarsimulation-1.0.tar",
    [switch]$NoSave
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    docker build -f docker/Dockerfile.all-in-one -t $Tag .
    if ($LASTEXITCODE -ne 0) { throw "Docker build failed: $Tag" }
    if (-not $NoSave) {
        docker save -o $OutputTar $Tag
        if ($LASTEXITCODE -ne 0) { throw "Docker export failed: $OutputTar" }
        Write-Host "导出完成: $OutputTar"
    }
}
finally {
    Pop-Location
}
