<#
.SYNOPSIS
    Build (and optionally push) the Windchill chatbot Docker image.

.DESCRIPTION
    Version is read from version.txt unless -Version is given.
    Without -Push the image is only built locally — test it first:
        docker compose up -d   ->  http://localhost:5000

.EXAMPLE
    .\build-push.ps1                                   # local build only
    .\build-push.ps1 -Push -Latest -Registry artifactory-ehv.ta.philips.com/<docker-repo>
#>
param(
    [string]$Registry  = $env:DOCKER_REGISTRY,   # e.g. artifactory-ehv.ta.philips.com/<docker-repo>
    [string]$ImageName = "windchill-chatbot-app",
    [string]$Version,
    [switch]$Push,
    [switch]$Latest
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

if (-not $Version) {
    if (-not (Test-Path "version.txt")) { throw "version.txt not found in $PSScriptRoot" }
    $Version = (Get-Content "version.txt" -Raw).Trim()
}
if ($ImageName -cne $ImageName.ToLower() -or $ImageName -match "\s") {
    throw "Image name must be lowercase with no spaces: '$ImageName'"
}

$local = "${ImageName}:${Version}"
Write-Host "Building $local ..." -ForegroundColor Cyan
docker build --build-arg "APP_VERSION=$Version" -t $local .
if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
if ($Latest) { docker tag $local "${ImageName}:latest" }

if (-not $Push) {
    Write-Host "Built $local (not pushed). Test locally, then re-run with -Push." -ForegroundColor Yellow
    exit 0
}

if (-not $Registry) { throw "Set -Registry or `$env:DOCKER_REGISTRY (e.g. artifactory-ehv.ta.philips.com/<docker-repo>)" }
$Registry = $Registry.TrimEnd("/").ToLower()

$tags = @($Version)
if ($Latest) { $tags += "latest" }
foreach ($tag in $tags) {
    $remote = "$Registry/${ImageName}:$tag"
    docker tag $local $remote
    Write-Host "Pushing $remote ..." -ForegroundColor Cyan
    docker push $remote
    if ($LASTEXITCODE -ne 0) { throw "docker push failed for $remote (run 'docker login <registry-host>' first?)" }
}
Write-Host "Done. Image reference: $Registry/${ImageName}:$Version" -ForegroundColor Green
