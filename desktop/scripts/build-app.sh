#!/usr/bin/env bash
# Build and install Edward for Mac, on any Mac with Xcode (the one Edward lives
# on or your laptop). Installs to ~/Applications/Edward.app.
#
#   bash desktop/scripts/build-app.sh                              # ad hoc signed: no Apple account needed
#   EDWARD_TEAM_ID=AB12CD34EF bash desktop/scripts/build-app.sh    # signed with your Apple Developer team
#
# An ad hoc build has no Focus status, and macOS asks for its grants again after
# every build. EDWARD_BUNDLE_PREFIX (default com.meet-edward) names the app; with
# a team, use a prefix of your own. A signed build uses Xcode's automatic signing.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$here"
team="${EDWARD_TEAM_ID:-}"
[ "${1:-}" = "--adhoc" ] && team=""

command -v xcodebuild >/dev/null || { echo "Xcode is needed (xcodebuild not found)" >&2; exit 1; }
if ! command -v xcodegen >/dev/null; then
  command -v brew >/dev/null || { echo "install XcodeGen (brew install xcodegen)" >&2; exit 1; }
  brew install xcodegen
fi

xcodegen generate --quiet
args=(-project EdwardForMac.xcodeproj -scheme Edward -configuration Release -derivedDataPath build
  EDWARD_BUNDLE_PREFIX="${EDWARD_BUNDLE_PREFIX:-com.meet-edward}")
if [ -z "$team" ]; then
  # Ad hoc signatures carry no Team ID, so the hardened runtime's library
  # validation would refuse the app's own frameworks (dyld "Library missing"):
  # an ad hoc build runs without it. Signed builds keep it.
  args+=(CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual DEVELOPMENT_TEAM= CODE_SIGN_ENTITLEMENTS=App/Edward-adhoc.entitlements ENABLE_HARDENED_RUNTIME=NO)
else
  args+=(EDWARD_TEAM_ID="$team" -allowProvisioningUpdates)
fi
xcodebuild "${args[@]}" build | tail -n 20

app="build/Build/Products/Release/Edward.app"
mkdir -p "$HOME/Applications"
rm -rf "$HOME/Applications/Edward.app"
cp -R "$app" "$HOME/Applications/Edward.app"
echo "installed $HOME/Applications/Edward.app"
echo "open it with: open \"$HOME/Applications/Edward.app\""
