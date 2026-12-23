#!/usr/bin/env bash
# Build (and optionally push) the Windchill chatbot Docker image.
#
#   ./build-push.sh                                    # local build only
#   ./build-push.sh --push --latest --registry artifactory-ehv.ta.philips.com/<docker-repo>
#
# Version is read from version.txt unless --version is given.
set -euo pipefail
cd "$(dirname "$0")"

REGISTRY="${DOCKER_REGISTRY:-}"
IMAGE_NAME="windchill-chatbot-app"
VERSION=""
PUSH=false
LATEST=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --registry) REGISTRY="$2"; shift 2 ;;
    --image)    IMAGE_NAME="$2"; shift 2 ;;
    --version)  VERSION="$2"; shift 2 ;;
    --push)     PUSH=true; shift ;;
    --latest)   LATEST=true; shift ;;
    -h|--help)  sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

if [[ -z "$VERSION" ]]; then
  [[ -f version.txt ]] || { echo "version.txt not found" >&2; exit 1; }
  VERSION="$(tr -d '[:space:]' < version.txt)"
fi
if [[ "$IMAGE_NAME" != "${IMAGE_NAME,,}" || "$IMAGE_NAME" =~ [[:space:]] ]]; then
  echo "Image name must be lowercase with no spaces: '$IMAGE_NAME'" >&2; exit 1
fi

LOCAL="${IMAGE_NAME}:${VERSION}"
echo "Building ${LOCAL} ..."
docker build --build-arg "APP_VERSION=${VERSION}" -t "$LOCAL" .
$LATEST && docker tag "$LOCAL" "${IMAGE_NAME}:latest"

if ! $PUSH; then
  echo "Built ${LOCAL} (not pushed). Test locally, then re-run with --push."
  exit 0
fi

[[ -n "$REGISTRY" ]] || { echo "Set --registry or DOCKER_REGISTRY (e.g. artifactory-ehv.ta.philips.com/<docker-repo>)" >&2; exit 1; }
REGISTRY="$(echo "${REGISTRY%/}" | tr '[:upper:]' '[:lower:]')"

TAGS=("$VERSION")
$LATEST && TAGS+=("latest")
for tag in "${TAGS[@]}"; do
  REMOTE="${REGISTRY}/${IMAGE_NAME}:${tag}"
  docker tag "$LOCAL" "$REMOTE"
  echo "Pushing ${REMOTE} ..."
  docker push "$REMOTE" || { echo "docker push failed for ${REMOTE} (run 'docker login <registry-host>' first?)" >&2; exit 1; }
done
echo "Done. Image reference: ${REGISTRY}/${IMAGE_NAME}:${VERSION}"
