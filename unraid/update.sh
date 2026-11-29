#!/bin/bash
# Update Bookhoard on Unraid in one go:
#   1. download the newest code from GitHub into an EMPTY temporary folder (no git needed,
#      no leftovers from older versions),
#   2. build the image bookhoard:latest,
#   3. recreate the "bookhoard" container from the new image with all its settings
#      (a plain "docker restart" would keep running the OLD image).
# Your library, database and settings (/data, /books, /ingest) are not touched.
#
# Usage (Unraid terminal):
#   bash update.sh                 # newest code from GitHub
#   bash update.sh /path/to/folder # build from a local folder instead (e.g. an unpacked zip)
# Optional: GITHUB_TOKEN=... for a private repository, NAME=... if the container has another name.
set -euo pipefail

REPO="${REPO:-czerwonowlosy666/Bookhoard}"
BRANCH="${BRANCH:-main}"
NAME="${NAME:-bookhoard}"
IMAGE="${IMAGE:-bookhoard:latest}"

if [ $# -ge 1 ]; then
  SRC="$1"
  [ -f "$SRC/Dockerfile" ] || { echo "No Dockerfile in $SRC"; exit 1; }
else
  SRC=$(mktemp -d /tmp/bookhoard-build.XXXXXX)
  trap 'rm -rf "$SRC"' EXIT
  echo "→ Downloading $REPO ($BRANCH)…"
  AUTH=()
  [ -n "${GITHUB_TOKEN:-}" ] && AUTH=(-H "Authorization: Bearer $GITHUB_TOKEN")
  curl -fsSL "${AUTH[@]}" "https://api.github.com/repos/$REPO/tarball/$BRANCH" | tar -xz -C "$SRC" --strip-components=1
fi

echo "→ Building $IMAGE…"
docker build --pull -t "$IMAGE" "$SRC"

if docker inspect "$NAME" >/dev/null 2>&1; then
  echo "→ Recreating container $NAME with the new image…"
  docker run --rm --entrypoint python -v /var/run/docker.sock:/var/run/docker.sock "$IMAGE" -m app.updater "$NAME" "$IMAGE"
else
  echo "No container called '$NAME' yet – add it in the Docker tab (template Bookhoard, Repository: $IMAGE)."
fi

docker image prune -f >/dev/null 2>&1 || true
echo "✓ Done. Reload Bookhoard in the browser."
