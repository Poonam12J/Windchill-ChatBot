# DXR Apps Container Registry Guide

A comprehensive guide for containerizing applications and publishing them to JFrog Artifactory under the `dxr-apps` namespace.

## Table of Contents

- [Overview](#overview)
- [Registry Information](#registry-information)
- [Prerequisites](#prerequisites)
- [Project Setup](#project-setup)
- [Dockerfile Templates](#dockerfile-templates)
- [Build Scripts](#build-scripts)
- [Docker Compose Templates](#docker-compose-templates)
- [Versioning Strategy](#versioning-strategy)
- [Building and Pushing Images](#building-and-pushing-images)
- [Pulling and Running Images](#pulling-and-running-images)
- [CI/CD Integration](#cicd-integration)
- [Troubleshooting](#troubleshooting)

---

## Overview

All DXR applications are published to JFrog Artifactory under a common namespace structure:

```
dl-innersource-docker-local.artifactory-ehv.ta.philips.com/dxr-apps/{app-name}/{container-name}:{version}
```

### Naming Convention

| Component | Description | Example |
|-----------|-------------|---------|
| Registry | JFrog Artifactory Docker registry | `dl-innersource-docker-local.artifactory-ehv.ta.philips.com` |
| Namespace | Organization/team namespace | `dxr-apps` |
| App Name | Your application's name (lowercase, hyphenated) | `my-awesome-app` |
| Container Name | Specific container within the app | `backend`, `frontend`, `db-init` |
| Version | Semantic version or tag | `1.0.0`, `latest` |

### Example Image Names

```
dl-innersource-docker-local.artifactory-ehv.ta.philips.com/dxr-apps/my-awesome-app/backend:1.0.0
dl-innersource-docker-local.artifactory-ehv.ta.philips.com/dxr-apps/my-awesome-app/frontend:1.0.0
dl-innersource-docker-local.artifactory-ehv.ta.philips.com/dxr-apps/my-awesome-app/db-init:latest
```

---

## Registry Information

| Setting | Value |
|---------|-------|
| Registry Host | `dl-innersource-docker-local.artifactory-ehv.ta.philips.com` |
| Namespace | `dxr-apps` |
| Protocol | HTTPS (TLS required) |
| Authentication | Artifactory credentials or API key |

---

## Prerequisites

### Required Tools

Install one of the following container runtimes:

- **Podman** (recommended): [Installation Guide](https://podman.io/getting-started/installation)
- **Docker**: [Installation Guide](https://docs.docker.com/get-docker/)

### Authentication Setup

```bash
# Login to Artifactory (works with both podman and docker)
podman login dl-innersource-docker-local.artifactory-ehv.ta.philips.com
# OR
docker login dl-innersource-docker-local.artifactory-ehv.ta.philips.com

# You will be prompted for:
# - Username: Your Artifactory username (usually your code1 ID)
# - Password: Your Artifactory API key or password
```

To generate an API key:
1. Log into Artifactory web UI
2. Click your username → Edit Profile
3. Generate or copy your API Key

---

## Project Setup

### Recommended Directory Structure

```
your-app/
├── package.json              # Contains version for Node.js apps
├── docker/
│   ├── .env                  # Local environment (git-ignored)
│   ├── .env.example          # Example environment file
│   ├── build-push.ps1        # PowerShell build script
│   ├── build-push.sh         # Bash build script
│   ├── docker-compose.yml    # Main compose file
│   ├── Dockerfile.backend    # Backend container
│   ├── Dockerfile.frontend   # Frontend container
│   └── Dockerfile.db-init    # Database init container
├── src/
└── ...
```

### Environment File Template

Create `docker/.env.example`:

```bash
# =============================================================
# Docker Environment Configuration
# Copy to .env and configure: cp .env.example .env
# =============================================================

# ----------------------------------------------------------
# Application Settings
# ----------------------------------------------------------
NODE_ENV=production
PORT=3000

# ----------------------------------------------------------
# Database (if applicable)
# ----------------------------------------------------------
DATABASE_URL=file:/app/data/app.db
DB_DATA_PATH=../data

# ----------------------------------------------------------
# Artifactory / Container Registry
# ----------------------------------------------------------
# Set to pull pre-built images instead of building locally.
# Leave empty/commented to build from Dockerfiles.
# IMAGE_REGISTRY=dl-innersource-docker-local.artifactory-ehv.ta.philips.com/dxr-apps/YOUR-APP-NAME

# Image tag to pull (default: latest)
IMAGE_TAG=latest

# ----------------------------------------------------------
# Corporate CA Certificate (Optional)
# ----------------------------------------------------------
# If behind a corporate proxy with TLS interception, place your
# CA certificate in the DB_DATA_PATH folder:
#   {DB_DATA_PATH}/corporate-ca.crt
```

---

## Dockerfile Templates

### OCI Labels (Required for All Dockerfiles)

Add these labels after the `FROM` instruction in every Dockerfile:

```dockerfile
# OCI Image Labels
LABEL org.opencontainers.image.title="Your App Title" \
      org.opencontainers.image.description="Brief description of the container" \
      org.opencontainers.image.vendor="Philips" \
      org.opencontainers.image.source="https://github.com/philips-internal/your-repo"
```

### Node.js Backend

```dockerfile
# =============================================================
# Node.js Backend Container
# =============================================================
FROM node:22-alpine

# OCI Image Labels
LABEL org.opencontainers.image.title="My App Backend" \
      org.opencontainers.image.description="Node.js backend server" \
      org.opencontainers.image.vendor="Philips" \
      org.opencontainers.image.source="https://github.com/philips-internal/my-app"

# Install OS dependencies
RUN apk add --no-cache libc6-compat

WORKDIR /app

# Copy package files and install dependencies
COPY package*.json ./
RUN npm ci --only=production

# Copy application code
COPY dist/ ./dist/
COPY public/ ./public/

ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    PORT=3000

EXPOSE ${PORT}

CMD ["node", "dist/server.js"]
```

### Next.js Standalone

```dockerfile
# =============================================================
# Next.js Standalone Container
# Requires: yarn build && copy standalone output to dist/standalone/
# =============================================================
FROM node:22-alpine

# OCI Image Labels
LABEL org.opencontainers.image.title="My App Standalone" \
      org.opencontainers.image.description="Next.js standalone server" \
      org.opencontainers.image.vendor="Philips" \
      org.opencontainers.image.source="https://github.com/philips-internal/my-app"

RUN apk add --no-cache libc6-compat

WORKDIR /app

# Copy the pre-built standalone bundle
COPY dist/standalone/ .

ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    PORT=3000

EXPOSE ${PORT}

CMD ["node", "server.js"]
```

### Nginx Static Server

```dockerfile
# =============================================================
# Nginx Static Server
# Serves static files and reverse-proxies to backend
# =============================================================
FROM nginx:alpine

# OCI Image Labels
LABEL org.opencontainers.image.title="My App Static" \
      org.opencontainers.image.description="Nginx static server" \
      org.opencontainers.image.vendor="Philips" \
      org.opencontainers.image.source="https://github.com/philips-internal/my-app"

# Remove default nginx config
RUN rm /etc/nginx/conf.d/default.conf

# Copy static files
COPY dist/static/ /usr/share/nginx/html/

# Copy nginx config template
COPY docker/nginx.conf.template /etc/nginx/templates/default.conf.template

ENV NGINX_PORT=8080 \
    BACKEND_HOST=backend \
    BACKEND_PORT=3000 \
    dollar='$'

EXPOSE ${NGINX_PORT}
```

### Python Application

```dockerfile
# =============================================================
# Python Application Container
# =============================================================
FROM python:3.12-slim

# OCI Image Labels
LABEL org.opencontainers.image.title="My Python App" \
      org.opencontainers.image.description="Python application server" \
      org.opencontainers.image.vendor="Philips" \
      org.opencontainers.image.source="https://github.com/philips-internal/my-app"

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY src/ ./src/

ENV PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

### Java/Spring Boot Application

```dockerfile
# =============================================================
# Java Spring Boot Application
# =============================================================
FROM eclipse-temurin:21-jre-alpine

# OCI Image Labels
LABEL org.opencontainers.image.title="My Java App" \
      org.opencontainers.image.description="Spring Boot application" \
      org.opencontainers.image.vendor="Philips" \
      org.opencontainers.image.source="https://github.com/philips-internal/my-app"

WORKDIR /app

# Copy the JAR file
COPY target/*.jar app.jar

ENV JAVA_OPTS=""

EXPOSE 8080

ENTRYPOINT ["sh", "-c", "java $JAVA_OPTS -jar app.jar"]
```

### Database Init Container (Prisma)

```dockerfile
# =============================================================
# Database Migration Init Container
# Runs migrations once and exits
# =============================================================
FROM node:22-alpine

# OCI Image Labels
LABEL org.opencontainers.image.title="My App DB Init" \
      org.opencontainers.image.description="Database migration container" \
      org.opencontainers.image.vendor="Philips" \
      org.opencontainers.image.source="https://github.com/philips-internal/my-app"

RUN apk add --no-cache libc6-compat ca-certificates

# CA certificate mounted at runtime via volume if needed
ENV NODE_EXTRA_CA_CERTS=/usr/local/share/ca-certificates/corporate-ca.crt

WORKDIR /app

# Copy only migration files
COPY prisma/ ./prisma/

# Install prisma CLI
RUN npm install --save-dev prisma@6

CMD ["node_modules/.bin/prisma", "migrate", "deploy"]
```

---

## Build Scripts

### PowerShell Script (Windows)

Save as `docker/build-push.ps1`:

```powershell
# =============================================================
# Build and Push Docker Images to JFrog Artifactory
# Supports both Podman and Docker
# =============================================================
#
# Usage:
#   .\docker\build-push.ps1 [-Version <version>] [-Push] [-Latest] [-All] [-DryRun] [-Runtime <podman|docker>]
#
# Examples:
#   .\docker\build-push.ps1 -Version "1.0.0" -Push -Latest
#   .\docker\build-push.ps1 -All -Push -Runtime docker
# =============================================================

param(
    [string]$Version = "",
    [switch]$Push,
    [switch]$Latest,
    [switch]$All,
    [switch]$DryRun,
    [ValidateSet("podman", "docker", "auto")]
    [string]$Runtime = "auto"
)

# =====================================================================
# CONFIGURATION - MODIFY THESE FOR YOUR PROJECT
# =====================================================================
$REGISTRY = "dl-innersource-docker-local.artifactory-ehv.ta.philips.com"
$REPO_PATH = "dxr-apps/YOUR-APP-NAME"    # <-- CHANGE THIS
$IMAGE_PREFIX = "$REGISTRY/$REPO_PATH"

# Define your images here: @{name = "container-name"; dockerfile = "path/to/Dockerfile"}
$IMAGES = @(
    @{name = "backend"; dockerfile = "docker/Dockerfile.backend"},
    @{name = "frontend"; dockerfile = "docker/Dockerfile.frontend"},
    @{name = "db-init"; dockerfile = "docker/Dockerfile.db-init"}
)
# =====================================================================

# Detect container runtime
function Get-ContainerRuntime {
    if ($Runtime -ne "auto") {
        $cmd = Get-Command $Runtime -ErrorAction SilentlyContinue
        if (-not $cmd) { throw "$Runtime is not installed or not in PATH" }
        return $Runtime
    }
    
    $podman = Get-Command "podman" -ErrorAction SilentlyContinue
    if ($podman) { return "podman" }
    
    $docker = Get-Command "docker" -ErrorAction SilentlyContinue
    if ($docker) { return "docker" }
    
    throw "Neither podman nor docker found in PATH."
}

$ContainerRuntime = Get-ContainerRuntime

# Navigate to project root
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
Set-Location $ProjectRoot

# Get version from package.json if not provided
if ([string]::IsNullOrEmpty($Version)) {
    if (Test-Path "package.json") {
        $packageJson = Get-Content "package.json" | ConvertFrom-Json
        $Version = $packageJson.version
    } elseif (Test-Path "pom.xml") {
        # Maven project
        [xml]$pom = Get-Content "pom.xml"
        $Version = $pom.project.version
    } else {
        $Version = "0.1.0"
    }
    Write-Host "Using version: $Version"
}

# Build metadata
$BuildDate = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
try { $GitSha = git rev-parse --short HEAD 2>$null } catch { $GitSha = "unknown" }
if (-not $GitSha) { $GitSha = "unknown" }

# Function to run commands
function Invoke-BuildCommand {
    param([string]$Command, [string[]]$Arguments)
    
    $fullCmd = "$Command $($Arguments -join ' ')"
    if ($DryRun) {
        Write-Host "[DRY-RUN] $fullCmd" -ForegroundColor Yellow
        return
    }
    
    Write-Host ">>> $fullCmd" -ForegroundColor Cyan
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed with exit code $LASTEXITCODE" }
}

# Function to build an image
function Build-Image {
    param([string]$ImageName, [string]$Dockerfile)
    
    $fullTag = "$IMAGE_PREFIX/${ImageName}:$Version"
    
    Write-Host "`n==========================================" -ForegroundColor Green
    Write-Host "Building: $fullTag" -ForegroundColor Green
    Write-Host "==========================================`n" -ForegroundColor Green
    
    $buildArgs = @(
        "build",
        "--file", $Dockerfile,
        "--tag", $fullTag,
        "--label", "org.opencontainers.image.version=$Version",
        "--label", "org.opencontainers.image.created=$BuildDate",
        "--label", "org.opencontainers.image.revision=$GitSha",
        "."
    )
    $null = Invoke-BuildCommand -Command $ContainerRuntime -Arguments $buildArgs
    
    if ($Latest) {
        $latestTag = "$IMAGE_PREFIX/${ImageName}:latest"
        $null = Invoke-BuildCommand -Command $ContainerRuntime -Arguments @("tag", $fullTag, $latestTag)
    }
    
    return $ImageName
}

# Function to push an image
function Push-Image {
    param([string]$ImageName)
    
    $fullTag = "$IMAGE_PREFIX/${ImageName}:$Version"
    
    Write-Host "`nPushing: $fullTag" -ForegroundColor Magenta
    $null = Invoke-BuildCommand -Command $ContainerRuntime -Arguments @("push", $fullTag)
    
    if ($Latest) {
        $latestTag = "$IMAGE_PREFIX/${ImageName}:latest"
        Write-Host "Pushing: $latestTag" -ForegroundColor Magenta
        $null = Invoke-BuildCommand -Command $ContainerRuntime -Arguments @("push", $latestTag)
    }
}

# Print configuration
Write-Host "============================================" -ForegroundColor Blue
Write-Host "DXR Apps - Image Builder" -ForegroundColor Blue
Write-Host "============================================" -ForegroundColor Blue
Write-Host "Runtime:     $ContainerRuntime"
Write-Host "Registry:    $REGISTRY"
Write-Host "Repository:  $REPO_PATH"
Write-Host "Version:     $Version"
Write-Host "Git SHA:     $GitSha"
Write-Host "Push:        $Push"
Write-Host "Tag Latest:  $Latest"
Write-Host "============================================"

# Build images
$ImagesBuilt = @()

foreach ($img in $IMAGES) {
    if (Test-Path $img.dockerfile) {
        $ImagesBuilt += Build-Image -ImageName $img.name -Dockerfile $img.dockerfile
    } else {
        Write-Host "Skipping $($img.name): $($img.dockerfile) not found" -ForegroundColor Yellow
    }
}

# Push images if requested
if ($Push -and $ImagesBuilt.Count -gt 0) {
    Write-Host "`n============================================" -ForegroundColor Blue
    Write-Host "Pushing images to Artifactory..." -ForegroundColor Blue
    Write-Host "============================================" -ForegroundColor Blue
    
    foreach ($img in $ImagesBuilt) {
        Push-Image -ImageName $img
    }
}

# Summary
Write-Host "`n============================================" -ForegroundColor Green
Write-Host "Done!" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Write-Host "`nImages built:"
foreach ($img in $ImagesBuilt) {
    Write-Host "  - $IMAGE_PREFIX/${img}:$Version"
    if ($Latest) { Write-Host "  - $IMAGE_PREFIX/${img}:latest" }
}
```

### Bash Script (Linux/Mac)

Save as `docker/build-push.sh`:

```bash
#!/bin/bash
# =============================================================
# Build and Push Docker Images to JFrog Artifactory
# Supports both Podman and Docker
# =============================================================
#
# Usage:
#   ./docker/build-push.sh [options]
#
# Options:
#   --version VERSION    Set version tag (default: reads from package.json)
#   --push               Push images to Artifactory after building
#   --latest             Also tag as :latest when pushing
#   --runtime RUNTIME    Container runtime: podman, docker, or auto (default: auto)
#   --dry-run            Show commands without executing
#   -h, --help           Show this help message
#
# Examples:
#   ./docker/build-push.sh --version 1.0.0 --push --latest
#   ./docker/build-push.sh --push --runtime docker
# =============================================================

set -euo pipefail

# =====================================================================
# CONFIGURATION - MODIFY THESE FOR YOUR PROJECT
# =====================================================================
REGISTRY="dl-innersource-docker-local.artifactory-ehv.ta.philips.com"
REPO_PATH="dxr-apps/YOUR-APP-NAME"    # <-- CHANGE THIS
IMAGE_PREFIX="${REGISTRY}/${REPO_PATH}"

# Define your images here: "container-name:path/to/Dockerfile"
IMAGES=(
    "backend:docker/Dockerfile.backend"
    "frontend:docker/Dockerfile.frontend"
    "db-init:docker/Dockerfile.db-init"
)
# =====================================================================

# Defaults
VERSION=""
PUSH=false
TAG_LATEST=false
DRY_RUN=false
RUNTIME="auto"

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        --version) VERSION="$2"; shift 2 ;;
        --push) PUSH=true; shift ;;
        --latest) TAG_LATEST=true; shift ;;
        --runtime) RUNTIME="$2"; shift 2 ;;
        --dry-run) DRY_RUN=true; shift ;;
        -h|--help) head -n 20 "$0" | tail -n +2 | sed 's/^# //' | sed 's/^#//'; exit 0 ;;
        *) echo "Unknown option: $1"; exit 1 ;;
    esac
done

# Detect container runtime
detect_runtime() {
    if [[ "$RUNTIME" != "auto" ]]; then
        if ! command -v "$RUNTIME" &> /dev/null; then
            echo "Error: $RUNTIME is not installed or not in PATH" >&2
            exit 1
        fi
        echo "$RUNTIME"
        return
    fi
    
    if command -v podman &> /dev/null; then
        echo "podman"
    elif command -v docker &> /dev/null; then
        echo "docker"
    else
        echo "Error: Neither podman nor docker found in PATH" >&2
        exit 1
    fi
}

CONTAINER_RUNTIME=$(detect_runtime)

# Navigate to project root
cd "$(dirname "$0")/.."

# Get version if not provided
if [[ -z "$VERSION" ]]; then
    if [[ -f "package.json" ]]; then
        VERSION=$(grep '"version"' package.json | head -1 | sed 's/.*: *"\([^"]*\)".*/\1/')
    elif [[ -f "pom.xml" ]]; then
        VERSION=$(grep -m1 '<version>' pom.xml | sed 's/.*<version>\(.*\)<\/version>.*/\1/')
    else
        VERSION="0.1.0"
    fi
    echo "Using version: $VERSION"
fi

# Build metadata
BUILD_DATE=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
GIT_SHA=$(git rev-parse --short HEAD 2>/dev/null || echo "unknown")

# Function to run commands
run_cmd() {
    if [[ "$DRY_RUN" == true ]]; then
        echo "[DRY-RUN] $*"
    else
        echo ">>> $*"
        "$@"
    fi
}

# Function to build an image
build_image() {
    local image_name="$1"
    local dockerfile="$2"
    local full_tag="${IMAGE_PREFIX}/${image_name}:${VERSION}"
    
    if [[ ! -f "$dockerfile" ]]; then
        echo "Skipping $image_name: $dockerfile not found"
        return 1
    fi
    
    echo ""
    echo "=========================================="
    echo "Building: ${full_tag}"
    echo "=========================================="
    
    run_cmd $CONTAINER_RUNTIME build \
        --file "$dockerfile" \
        --tag "$full_tag" \
        --label "org.opencontainers.image.version=${VERSION}" \
        --label "org.opencontainers.image.created=${BUILD_DATE}" \
        --label "org.opencontainers.image.revision=${GIT_SHA}" \
        .
    
    if [[ "$TAG_LATEST" == true ]]; then
        run_cmd $CONTAINER_RUNTIME tag "$full_tag" "${IMAGE_PREFIX}/${image_name}:latest"
    fi
}

# Function to push an image
push_image() {
    local image_name="$1"
    local full_tag="${IMAGE_PREFIX}/${image_name}:${VERSION}"
    
    echo ""
    echo "Pushing: ${full_tag}"
    run_cmd $CONTAINER_RUNTIME push "$full_tag"
    
    if [[ "$TAG_LATEST" == true ]]; then
        echo "Pushing: ${IMAGE_PREFIX}/${image_name}:latest"
        run_cmd $CONTAINER_RUNTIME push "${IMAGE_PREFIX}/${image_name}:latest"
    fi
}

# Print configuration
echo "============================================"
echo "DXR Apps - Image Builder"
echo "============================================"
echo "Runtime:     $CONTAINER_RUNTIME"
echo "Registry:    $REGISTRY"
echo "Repository:  $REPO_PATH"
echo "Version:     $VERSION"
echo "Git SHA:     $GIT_SHA"
echo "Push:        $PUSH"
echo "Tag Latest:  $TAG_LATEST"
echo "============================================"

# Build images
IMAGES_BUILT=()

for entry in "${IMAGES[@]}"; do
    IFS=':' read -r name dockerfile <<< "$entry"
    if build_image "$name" "$dockerfile"; then
        IMAGES_BUILT+=("$name")
    fi
done

# Push images if requested
if [[ "$PUSH" == true && ${#IMAGES_BUILT[@]} -gt 0 ]]; then
    echo ""
    echo "============================================"
    echo "Pushing images to Artifactory..."
    echo "============================================"
    
    for img in "${IMAGES_BUILT[@]}"; do
        push_image "$img"
    done
fi

# Summary
echo ""
echo "============================================"
echo "Done!"
echo "============================================"
echo ""
echo "Images built:"
for img in "${IMAGES_BUILT[@]}"; do
    echo "  - ${IMAGE_PREFIX}/${img}:${VERSION}"
    if [[ "$TAG_LATEST" == true ]]; then
        echo "  - ${IMAGE_PREFIX}/${img}:latest"
    fi
done
```

Make the script executable:
```bash
chmod +x docker/build-push.sh
```

---

## Docker Compose Templates

### Basic Single Container

```yaml
name: your-app-name

services:
  app:
    container_name: your-app-name
    image: ${IMAGE_REGISTRY:-}${IMAGE_REGISTRY:+/}app:${IMAGE_TAG:-latest}
    build:
      context: ..
      dockerfile: docker/Dockerfile.backend
    env_file:
      - .env
    environment:
      NODE_ENV: production
      PORT: "${PORT:-3000}"
    volumes:
      - "${DATA_PATH:-../data}:/app/data"
    ports:
      - "${PORT:-3000}:${PORT:-3000}"
    restart: unless-stopped
```

### Multi-Container with DB Init

```yaml
name: your-app-name

# =====================================================================
# Image Configuration:
# Set IMAGE_REGISTRY in .env to pull from Artifactory instead of building
# Example: IMAGE_REGISTRY=dl-innersource-docker-local.artifactory-ehv.ta.philips.com/dxr-apps/your-app
# Leave empty to build locally.
# =====================================================================

services:
  # Database migration init container
  db-init:
    container_name: your-app-db-init
    image: ${IMAGE_REGISTRY:-}${IMAGE_REGISTRY:+/}db-init:${IMAGE_TAG:-latest}
    build:
      context: ..
      dockerfile: docker/Dockerfile.db-init
    env_file:
      - .env
    environment:
      DATABASE_URL: "file:/app/data/app.db"
    volumes:
      - "${DB_DATA_PATH:-../data}:/app/data"
      # Optional: mount corporate CA certificate if present
      - "${DB_DATA_PATH:-../data}/corporate-ca.crt:/usr/local/share/ca-certificates/corporate-ca.crt:ro"
    networks:
      - app-net
    restart: on-failure

  # Backend API server
  backend:
    container_name: your-app-backend
    image: ${IMAGE_REGISTRY:-}${IMAGE_REGISTRY:+/}backend:${IMAGE_TAG:-latest}
    build:
      context: ..
      dockerfile: docker/Dockerfile.backend
    env_file:
      - .env
    environment:
      NODE_ENV: production
      PORT: "${BACKEND_PORT:-3001}"
      DATABASE_URL: "file:/app/data/app.db"
    volumes:
      - "${DB_DATA_PATH:-../data}:/app/data"
    ports:
      - "${BACKEND_PORT:-3001}:${BACKEND_PORT:-3001}"
    networks:
      - app-net
    depends_on:
      db-init:
        condition: service_completed_successfully
    restart: unless-stopped

  # Nginx static server / reverse proxy
  frontend:
    container_name: your-app-frontend
    image: ${IMAGE_REGISTRY:-}${IMAGE_REGISTRY:+/}frontend:${IMAGE_TAG:-latest}
    build:
      context: ..
      dockerfile: docker/Dockerfile.frontend
    environment:
      NGINX_PORT: "${NGINX_PORT:-8080}"
      BACKEND_HOST: "backend"
      BACKEND_PORT: "${BACKEND_PORT:-3001}"
    ports:
      - "${NGINX_PORT:-8080}:${NGINX_PORT:-8080}"
    networks:
      - app-net
    depends_on:
      - backend
    restart: unless-stopped

networks:
  app-net:
    driver: bridge
```

---

## Versioning Strategy

### Semantic Versioning

Use [SemVer](https://semver.org/) for all releases:

- **MAJOR.MINOR.PATCH** (e.g., `1.2.3`)
- **MAJOR**: Breaking changes
- **MINOR**: New features (backward compatible)
- **PATCH**: Bug fixes (backward compatible)

### Version Source

The build scripts automatically read versions from:

| Project Type | Version Source |
|--------------|----------------|
| Node.js | `package.json` → `version` field |
| Maven/Java | `pom.xml` → `<version>` element |
| Python | `setup.py` or `pyproject.toml` |
| Other | Pass `--version` flag explicitly |

### Tag Conventions

| Tag | Purpose | Example |
|-----|---------|---------|
| `X.Y.Z` | Specific release | `1.2.3` |
| `latest` | Most recent stable | Auto-tagged with `--latest` |
| `X.Y.Z-rc.N` | Release candidate | `1.2.0-rc.1` |
| `X.Y.Z-beta` | Beta release | `1.2.0-beta` |
| `main-XXXXXXX` | CI builds (git SHA) | `main-abc1234` |

### Bumping Versions

**Node.js:**
```bash
yarn version --patch   # 1.2.3 → 1.2.4
yarn version --minor   # 1.2.3 → 1.3.0
yarn version --major   # 1.2.3 → 2.0.0
```

**Maven:**
```bash
mvn versions:set -DnewVersion=1.2.4
```

---

## Building and Pushing Images

### Quick Start

1. **Configure the build script** - Edit `REPO_PATH` and `IMAGES` array in the script
2. **Build images:**
   ```bash
   # PowerShell
   .\docker\build-push.ps1

   # Bash
   ./docker/build-push.sh
   ```

3. **Build and push:**
   ```bash
   # PowerShell
   .\docker\build-push.ps1 -Push -Latest

   # Bash
   ./docker/build-push.sh --push --latest
   ```

### Command Reference

| PowerShell | Bash | Description |
|------------|------|-------------|
| `-Version "1.0.0"` | `--version 1.0.0` | Set specific version |
| `-Push` | `--push` | Push to Artifactory |
| `-Latest` | `--latest` | Also tag as `:latest` |
| `-DryRun` | `--dry-run` | Show commands only |
| `-Runtime docker` | `--runtime docker` | Use specific runtime |

### Manual Commands

If you prefer not to use the scripts:

```bash
# Set variables
REGISTRY="dl-innersource-docker-local.artifactory-ehv.ta.philips.com"
APP="dxr-apps/your-app-name"
VERSION="1.0.0"

# Build
podman build -f docker/Dockerfile.backend -t ${REGISTRY}/${APP}/backend:${VERSION} .

# Tag as latest
podman tag ${REGISTRY}/${APP}/backend:${VERSION} ${REGISTRY}/${APP}/backend:latest

# Push
podman push ${REGISTRY}/${APP}/backend:${VERSION}
podman push ${REGISTRY}/${APP}/backend:latest
```

---

## Pulling and Running Images

### From Artifactory

Set in `docker/.env`:
```bash
IMAGE_REGISTRY=dl-innersource-docker-local.artifactory-ehv.ta.philips.com/dxr-apps/your-app-name
IMAGE_TAG=1.0.0
```

Then run without `--build`:
```bash
# Using podman-compose
podman-compose -f docker/docker-compose.yml up

# Using docker compose
docker compose -f docker/docker-compose.yml up
```

### Direct Pull

```bash
podman pull dl-innersource-docker-local.artifactory-ehv.ta.philips.com/dxr-apps/your-app/backend:1.0.0

podman run -d \
  -p 3000:3000 \
  -v ./data:/app/data \
  dl-innersource-docker-local.artifactory-ehv.ta.philips.com/dxr-apps/your-app/backend:1.0.0
```

---

## CI/CD Integration

### GitHub Actions

```yaml
name: Build and Push

on:
  push:
    tags:
      - 'v*'

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      
      - name: Login to Artifactory
        run: |
          echo "${{ secrets.ARTIFACTORY_TOKEN }}" | \
          podman login -u ${{ secrets.ARTIFACTORY_USER }} --password-stdin \
          dl-innersource-docker-local.artifactory-ehv.ta.philips.com
      
      - name: Build and Push
        run: |
          VERSION=${GITHUB_REF#refs/tags/v}
          ./docker/build-push.sh --version $VERSION --push --latest
```

### GitLab CI

```yaml
build-and-push:
  stage: build
  image: quay.io/podman/stable
  script:
    - podman login -u $ARTIFACTORY_USER -p $ARTIFACTORY_TOKEN dl-innersource-docker-local.artifactory-ehv.ta.philips.com
    - ./docker/build-push.sh --version $CI_COMMIT_TAG --push --latest
  only:
    - tags
```

### Azure DevOps

```yaml
trigger:
  tags:
    include:
      - v*

pool:
  vmImage: 'ubuntu-latest'

steps:
  - task: Docker@2
    inputs:
      containerRegistry: 'artifactory-connection'
      command: 'login'
  
  - script: |
      VERSION=$(echo $BUILD_SOURCEBRANCH | sed 's/refs\/tags\/v//')
      ./docker/build-push.sh --version $VERSION --push --latest
    displayName: 'Build and Push'
```

---

## Troubleshooting

### Authentication Issues

```bash
# Verify login
podman login dl-innersource-docker-local.artifactory-ehv.ta.philips.com

# Check stored credentials
cat ~/.config/containers/auth.json   # podman
cat ~/.docker/config.json            # docker

# Re-authenticate
podman logout dl-innersource-docker-local.artifactory-ehv.ta.philips.com
podman login dl-innersource-docker-local.artifactory-ehv.ta.philips.com
```

### Push Permission Denied (403)

- Verify you have write access to the repository
- Check if the repository path is correct
- Contact Artifactory admin for permissions

### Image Not Found on Pull

```bash
# List available tags
curl -u USER:TOKEN \
  "https://artifactory-ehv.ta.philips.com/artifactory/api/docker/dl-innersource-docker-local/v2/dxr-apps/your-app/backend/tags/list"
```

### Build Fails - File Not Found

- Ensure the build context (`.`) is the project root
- Verify all `COPY` paths are relative to the build context
- Check that required files exist before building

### Inspecting Image Labels

```bash
podman inspect --format '{{json .Config.Labels}}' IMAGE_NAME | jq .
```

---

## Checklist for New Projects

- [ ] Create `docker/` directory
- [ ] Copy and configure `.env.example`
- [ ] Create Dockerfiles with OCI labels
- [ ] Copy and configure `build-push.ps1` / `build-push.sh`
- [ ] Update `REPO_PATH` in build scripts
- [ ] Update `IMAGES` array in build scripts
- [ ] Create `docker-compose.yml`
- [ ] Test local build: `./docker/build-push.sh --dry-run`
- [ ] Login to Artifactory
- [ ] Push images: `./docker/build-push.sh --push --latest`
- [ ] Verify images in Artifactory UI
- [ ] Test pulling and running from Artifactory
