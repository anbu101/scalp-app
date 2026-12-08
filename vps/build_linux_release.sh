#!/usr/bin/env bash
# vps/build_linux_release.sh — ── VPS_UPDATER_20261208 ── (TD-171)
# Packs the Linux (VPS) release: Scalp-v<VERSION>-linux-x86_64.tar.gz holding
#   scalp-<VERSION>/backend/        (from git: tracked files only)
#   scalp-<VERSION>/vps/            (updater + installer)
#   scalp-<VERSION>/frontend/build/ (built beforehand: cd frontend && npm run build)
#   scalp-<VERSION>/RELEASE.json
# CI signs it (tauri signer) and publishes it with latest-linux-x86_64.json.
#
#   bash vps/build_linux_release.sh 12.0.51 /tmp/out      (from the repo root)
set -euo pipefail

VERSION="${1:?usage: build_linux_release.sh VERSION OUTDIR}"
VERSION="${VERSION#v}"
OUT="${2:?usage: build_linux_release.sh VERSION OUTDIR}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

STAMP="$(tr -d '[:space:]' < backend/app/version_stamp.txt)"
if [ "${STAMP#v}" != "$VERSION" ]; then
  echo "ERROR: backend/app/version_stamp.txt says ${STAMP}, not ${VERSION}" >&2
  exit 1
fi
test -f frontend/build/index.html || { echo "ERROR: frontend/build is missing — build the UI first" >&2; exit 1; }

NAME="scalp-${VERSION}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/$NAME/frontend" "$OUT"

# tracked files only (no venv, data, caches or local backups)
git archive --format=tar HEAD backend vps | tar -x -C "$WORK/$NAME"
# the stamp CI just wrote may be newer than HEAD's copy
cp backend/app/version_stamp.txt "$WORK/$NAME/backend/app/version_stamp.txt"
cp -R frontend/build "$WORK/$NAME/frontend/build"
find "$WORK/$NAME" \( -name '*.bak-*' -o -name '__pycache__' -o -name '.DS_Store' \) -prune -exec rm -rf {} +

COMMIT="$(git rev-parse --short HEAD)"
printf '{"version": "%s", "commit": "%s", "built_at": "%s", "fence": "VPS_UPDATER_20261208"}\n' \
  "$VERSION" "$COMMIT" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$WORK/$NAME/RELEASE.json"

TARBALL="$OUT/Scalp-v${VERSION}-linux-x86_64.tar.gz"
# GNU tar (CI): owner-neutral. macOS bsdtar: no AppleDouble ._ files / xattrs
# (the updater refuses a tarball with more than one top-level folder).
export COPYFILE_DISABLE=1
if tar --version 2>/dev/null | grep -q "GNU tar"; then
  tar -C "$WORK" --owner=0 --group=0 --numeric-owner -czf "$TARBALL" "$NAME"
else
  tar -C "$WORK" --no-mac-metadata --no-xattrs -czf "$TARBALL" "$NAME"
fi
if tar -tzf "$TARBALL" | grep -q '\._'; then
  echo "ERROR: AppleDouble ._ files in $TARBALL" >&2; exit 1
fi
echo "built $TARBALL ($(du -h "$TARBALL" | cut -f1))"
