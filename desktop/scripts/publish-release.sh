#!/usr/bin/env bash
# On the host Mac: build the release DMG and publish it where Settings → House → Edward for Mac offers it (GET /api/desktop/download)
# and the app's own updater finds it.
#
#   bash desktop/scripts/publish-release.sh                              # build here (needs Xcode)
#   EDWARD_BUILD_HOST=me@my-laptop.local bash desktop/scripts/publish-release.sh   # build on another Mac over SSH
#   EDWARD_TEAM_ID=AB12CD34EF …                                          # signed with your Apple Developer team
#
# Without EDWARD_TEAM_ID the build is ad hoc, re-signed with the build host's
# self-signed identity (scripts/self-sign.sh), so updates keep macOS's grants.
set -euo pipefail
# Add the version's notes to desktop/changelog.json (newest first) before publishing.
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
host="${EDWARD_BUILD_HOST:-local}"
team="${EDWARD_TEAM_ID:-}"
prefix="${EDWARD_BUNDLE_PREFIX:-com.meet-edward}"
out="${EDWARD_DESKTOP_RELEASES:-$HOME/edward-releases/desktop}"
ssh_opts=(-o BatchMode=yes -o ConnectTimeout=10)
[ -n "${EDWARD_BUILD_KEY:-}" ] && ssh_opts+=(-i "$EDWARD_BUILD_KEY")

version="$(awk '/MARKETING_VERSION:/ {print $2; exit}' "$here/project.yml")"
mkdir -p "$out"
if [ "$host" = local ]; then
  (cd "$here" && EDWARD_TEAM_ID="$team" EDWARD_BUNDLE_PREFIX="$prefix" nice -n 10 bash scripts/release.sh)
  cp "$here/build/Edward-$version.dmg" "$out/"
  notarized=$(test -d "$here/build/notarized/Edward.app" && echo true || echo false)
  kind=$(cat "$here/build/release.kind" 2>/dev/null || echo signed)
  identity=$(cat "$here/build/release.identity" 2>/dev/null || echo "$kind")
else
  rsync -az --delete -e "ssh ${ssh_opts[*]}" --exclude .build --exclude build --exclude '*.xcodeproj' "$here/" "$host:edward-desktop/"
  ssh "${ssh_opts[@]}" "$host" "export PATH=/opt/homebrew/bin:/usr/local/bin:\$PATH; cd edward-desktop && EDWARD_TEAM_ID=$team EDWARD_BUNDLE_PREFIX=$prefix bash scripts/release.sh"
  scp "${ssh_opts[@]}" "$host:edward-desktop/build/Edward-$version.dmg" "$out/"
  notarized=$(ssh "${ssh_opts[@]}" "$host" "test -d edward-desktop/build/notarized/Edward.app && echo true || echo false")
  kind=$(ssh "${ssh_opts[@]}" "$host" "cat edward-desktop/build/release.kind 2>/dev/null || echo signed")
  identity=$(ssh "${ssh_opts[@]}" "$host" "cat edward-desktop/build/release.identity 2>/dev/null || echo $kind")
fi
cp "$here/changelog.json" "$out/changelog.json"  # the Mac app's Settings → Version shows it
# `signing` stays signed | adhoc (lib/desktopRelease.ts: anything but adhoc reads as
# Developer ID); `identity` says whether an ad hoc build carries the stable self-signed identity.
cat > "$out/latest.json" <<JSON
{"file": "Edward-$version.dmg", "version": "$version", "built_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)", "notarized": $notarized, "signing": "$kind", "identity": "$identity"}
JSON
echo "published $out/Edward-$version.dmg (signing: $kind, identity: $identity, notarized: $notarized)"
