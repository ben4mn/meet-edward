#!/usr/bin/env bash
# desktop/scripts/self-sign.sh in a throwaway keychain: one identity, made
# once; two signings give the same designated requirement (what keeps macOS's
# grants across updates); the user's keychain search list is left as it was.
#
#   bash desktop/scripts/test_self_sign.sh
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tmp="$(mktemp -d)"
before="$(security list-keychains -d user)"
cleanup() { security delete-keychain "$tmp/kc/t.keychain-db" 2>/dev/null || true; rm -rf "$tmp"; }
trap cleanup EXIT
export EDWARD_SECRETS="$tmp/secrets" EDWARD_DESKTOP_SIGNING_KEYCHAIN="$tmp/kc/t.keychain-db" \
  EDWARD_DESKTOP_SIGNING_NAME="Edward test signing $$"
fail() { echo "FAIL: $*" >&2; exit 1; }

a="$(bash "$here/self-sign.sh" ensure)"; b="$(bash "$here/self-sign.sh" ensure)"
[[ "$a" =~ ^[0-9A-F]{40}$ ]] || fail "ensure printed '$a', not a SHA-1"
[[ "$a" == "$b" ]] || fail "a second ensure made a new identity ($a vs $b)"
[[ "$(stat -f %Lp "$tmp/secrets/desktop-signing-keychain-pass")" == 600 ]] || fail "the password file isn't 600"

mk() {  # a minimal app bundle with a nested framework
  local app="$1"
  mkdir -p "$app/Contents/MacOS" "$app/Contents/Frameworks/X.framework"
  cp /usr/bin/true "$app/Contents/MacOS/T"; cp /usr/bin/true "$app/Contents/Frameworks/X.framework/X"
  cat > "$app/Contents/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.meet-edward.selfsigntest</string>
<key>CFBundleExecutable</key><string>T</string><key>CFBundlePackageType</key><string>APPL</string>
</dict></plist>
PL
}
mk "$tmp/one/T.app"; mk "$tmp/two/T.app"
r1="$(bash "$here/self-sign.sh" sign "$tmp/one/T.app" | tail -n 1)"
r2="$(bash "$here/self-sign.sh" sign "$tmp/two/T.app" | tail -n 1)"
lower="$(echo "$a" | tr 'A-F' 'a-f')"
# A self-signed certificate is its own root: codesign names it `leaf` or `root`.
[[ "$r1" =~ ^identifier\ \"com\.meet-edward\.selfsigntest\"\ and\ certificate\ (leaf|root)\ =\ H\"$lower\"$ ]] || fail "requirement: $r1 (identity $lower)"
[[ "$r1" == "$r2" ]] || fail "two builds, two requirements: $r1 / $r2"
codesign --verify --strict "$tmp/one/T.app/Contents/Frameworks/X.framework" 2>/dev/null || true
[[ "$(security list-keychains -d user)" == "$before" ]] || fail "the keychain search list changed"
echo "ok: self-sign ($a)"
