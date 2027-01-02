#!/usr/bin/env bash
# Build an Edward for Mac DMG, on a Mac with Xcode.
#
#   bash desktop/scripts/release.sh                              # ad hoc
#   EDWARD_TEAM_ID=AB12CD34EF bash desktop/scripts/release.sh    # signed and notarized (Xcode signed in to that team)
#
# With a team it archives with automatic signing, exports with Developer ID and asks Apple to
# notarize through the Xcode account (no passwords in scripts), staples the
# ticket, and wraps the app in build/Edward-<version>.dmg with an Applications
# shortcut. If notarization is unavailable it still produces a Developer ID
# signed DMG and says so (Gatekeeper then asks "Open anyway" once). If the
# account can't sign for Developer ID (a personal team, no certificate) it falls back to an ad hoc build, as
# build-app.sh --adhoc makes, and writes build/release.kind so the publisher
# can say which it was (signed | adhoc).
#
# Without EDWARD_TEAM_ID it goes straight to the ad hoc build, and every
# ad hoc build is then re-signed with the build host's one self-signed
# identity (scripts/self-sign.sh; EDWARD_SELF_SIGN=off skips it), so macOS
# keeps the owner's Accessibility and microphone grants across updates.
# build/release.identity says which (self-signed | adhoc). EDWARD_BUNDLE_PREFIX
# names the app (default com.meet-edward).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$here"
export PATH=/opt/homebrew/bin:/usr/local/bin:$PATH
xcodegen generate --quiet
prefix="${EDWARD_BUNDLE_PREFIX:-com.meet-edward}"

version="$(awk '/MARKETING_VERSION:/ {print $2; exit}' project.yml)"
archive=build/Edward.xcarchive
rm -rf "$archive" build/export build/notarized build/dmg build/adhoc build/release.kind build/release.identity
mkdir -p build
app=""
kind=signed
if [ -z "${EDWARD_TEAM_ID:-}" ] || ! xcodebuild -project EdwardForMac.xcodeproj -scheme Edward -configuration Release -archivePath "$archive" \
  EDWARD_BUNDLE_PREFIX="$prefix" EDWARD_TEAM_ID="$EDWARD_TEAM_ID" -allowProvisioningUpdates archive >build/archive.log 2>&1; then
  if [ -n "${EDWARD_TEAM_ID:-}" ]; then
    grep -E "error:" build/archive.log | head -n 3 >&2 || true
    echo "can't sign with team $EDWARD_TEAM_ID yet; building an ad hoc DMG" >&2
  fi
  kind=adhoc
  xcodebuild -project EdwardForMac.xcodeproj -scheme Edward -configuration Release -derivedDataPath build/adhoc \
    CODE_SIGN_IDENTITY=- CODE_SIGN_STYLE=Manual DEVELOPMENT_TEAM= CODE_SIGN_ENTITLEMENTS=App/Edward-adhoc.entitlements \
    EDWARD_BUNDLE_PREFIX="$prefix" ENABLE_HARDENED_RUNTIME=NO ARCHS="arm64 x86_64" ONLY_ACTIVE_ARCH=NO build | tail -n 2
  app=build/adhoc/Build/Products/Release/Edward.app
  if [ "${EDWARD_SELF_SIGN:-on}" != off ]; then
    bash scripts/self-sign.sh sign "$app" App/Edward-adhoc.entitlements | tail -n 1
    echo self-signed > build/release.identity
  else
    echo adhoc > build/release.identity
  fi
fi
echo "$kind" > build/release.kind

opts=build/ExportOptions.plist
if [ "$kind" = signed ]; then
cat > "$opts" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>method</key><string>developer-id</string>
  <key>teamID</key><string>$EDWARD_TEAM_ID</string>
  <key>signingStyle</key><string>automatic</string>
  <key>destination</key><string>${EDWARD_EXPORT_DESTINATION:-upload}</string>
</dict></plist>
PLIST
if xcodebuild -exportArchive -archivePath "$archive" -exportPath build/export -exportOptionsPlist "$opts" -allowProvisioningUpdates | tail -n 5; then
  if [ "${EDWARD_EXPORT_DESTINATION:-upload}" = upload ]; then
    echo "waiting for Apple's notary service…"
    for _ in $(seq 1 60); do
      if xcodebuild -exportNotarizedApp -archivePath "$archive" -exportPath build/notarized -allowProvisioningUpdates >/dev/null 2>&1; then
        app=build/notarized/Edward.app; break
      fi
      sleep 20
    done
    [ -n "$app" ] || echo "notarization did not finish; shipping the Developer ID signed app instead" >&2
  fi
fi
if [ -z "$app" ]; then
  # Developer ID export without the upload (notarization unavailable).
  sed -i '' 's/<string>upload<\/string>/<string>export<\/string>/' "$opts"
  rm -rf build/export
  xcodebuild -exportArchive -archivePath "$archive" -exportPath build/export -exportOptionsPlist "$opts" -allowProvisioningUpdates | tail -n 3
  app=build/export/Edward.app
fi
fi

mkdir -p build/dmg
cp -R "$app" build/dmg/Edward.app
ln -s /Applications build/dmg/Applications
dmg="build/Edward-$version.dmg"
rm -f "$dmg"
hdiutil create -volname "Edward" -srcfolder build/dmg -ov -format UDZO "$dmg" >/dev/null
[ "$kind" = signed ] && { codesign --sign "Developer ID Application" --timestamp "$dmg" 2>/dev/null || true; }
[ "$kind" = signed ] && { xcrun stapler staple "$dmg" 2>/dev/null || true; }
spctl -a -t open --context context:primary-signature -v "$dmg" 2>&1 | tail -n 1 || true
spctl -a -vv "$app" 2>&1 | tail -n 2 || true
echo "built $dmg ($(du -h "$dmg" | cut -f1))"
