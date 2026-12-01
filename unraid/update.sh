#!/bin/bash
# Update the Bookhoard container on Unraid (or any Docker host) in one go.
#
# Most people don't need this: with the published image, Unraid's Docker tab →
# "Check for updates" → "Apply update" does the same. Use it when you build Bookhoard yourself.
#
#   bash update.sh                  # pull the newest published image (ghcr.io) and recreate the container
#   bash update.sh --build          # build from the newest code on GitHub instead (developers)
#   bash update.sh /path/to/folder  # build from a local folder (e.g. an unpacked zip)
#
# The container is RECREATED with all its settings – a plain "docker restart" keeps running the
# old image. Your library, database and settings (/data, /books, /ingest) are not touched.
# Optional: NAME=... if the container has another name, GITHUB_TOKEN=... for a private repository.
set -euo pipefail

REPO="${REPO:-czerwonowlosy666/Bookhoard}"
BRANCH="${BRANCH:-main}"
NAME="${NAME:-bookhoard}"
PUBLISHED="${PUBLISHED:-ghcr.io/czerwonowlosy666/bookhoard:latest}"

if [ $# -eq 0 ]; then
  # use whatever image the container runs now, if it's the published one; else the published one
  IMAGE="$PUBLISHED"
  if docker inspect "$NAME" >/dev/null 2>&1; then
    CUR=$(docker inspect -f '{{.Config.Image}}' "$NAME")
    case "$CUR" in ghcr.io/*) IMAGE="$CUR" ;; esac
  fi
  echo "→ Pulling $IMAGE…"
  docker pull "$IMAGE"
else
  IMAGE="${IMAGE:-bookhoard:latest}"
  if [ "$1" = "--build" ]; then
    SRC=$(mktemp -d /tmp/bookhoard-build.XXXXXX)
    trap 'rm -rf "$SRC"' EXIT
    echo "→ Downloading $REPO ($BRANCH)…"
    AUTH=()
    [ -n "${GITHUB_TOKEN:-}" ] && AUTH=(-H "Authorization: Bearer $GITHUB_TOKEN")
    curl -fsSL "${AUTH[@]}" "https://api.github.com/repos/$REPO/tarball/$BRANCH" | tar -xz -C "$SRC" --strip-components=1
  else
    SRC="$1"
    [ -f "$SRC/Dockerfile" ] || { echo "No Dockerfile in $SRC"; exit 1; }
  fi
  echo "→ Building $IMAGE…"
  docker build --pull -t "$IMAGE" "$SRC"
fi

if docker inspect "$NAME" >/dev/null 2>&1; then
  echo "→ Recreating container $NAME with $IMAGE…"
  docker run --rm --entrypoint python -v /var/run/docker.sock:/var/run/docker.sock "$IMAGE" -m app.updater "$NAME" "$IMAGE"
else
  echo "No container called '$NAME' yet – add it in the Docker tab (template Bookhoard, Repository: $IMAGE)."
fi

docker image prune -f >/dev/null 2>&1 || true
echo "✓ Done. Reload Bookhoard in the browser."
