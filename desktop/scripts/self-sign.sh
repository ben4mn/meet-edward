#!/usr/bin/env bash
# Edward for Mac's one self-signed code-signing identity, until a
# Developer ID certificate exists.
#
# WHY: an ad hoc signature is a new identity every build, so macOS forgets the
# Accessibility (Dock) and microphone grants on every update. Signed with one
# certificate, the app's designated requirement is the same every build
# (`identifier "<your app id>" and certificate leaf = H"<sha1>"`) and
# TCC keeps the grants. Gatekeeper still treats the app as unnotarized: the
# first install needs "Open Anyway" once, as before.
#
#   bash desktop/scripts/self-sign.sh ensure            # make the identity once; prints its SHA-1
#   bash desktop/scripts/self-sign.sh sign <Edward.app> [entitlements.plist]
#   bash desktop/scripts/self-sign.sh requirement <Edward.app>
#
# The identity lives in a keychain this script owns on the build host
# (~/edward-build/edward-desktop-signing.keychain-db, password generated into
# ~/.edward-secrets/desktop-signing-keychain-pass), never the login keychain,
# and needs no GUI and no human password. A PKCS#12 copy
# (~/.edward-secrets/desktop-signing.p12, same password) makes it recoverable:
# a lost identity means one more round of grants on the owner's Mac.
#
# codesign only finds an identity in a keychain on the user's search list, so
# `sign` appends this keychain for the few seconds of signing and restores the
# list on the way out (failure and interrupt too). The certificate is not
# trusted by the system and does not need to be: codesign signs with it, and
# TCC compares the leaf's hash.
set -euo pipefail

SECRETS="${EDWARD_SECRETS:-$HOME/.edward-secrets}"
KC="${EDWARD_DESKTOP_SIGNING_KEYCHAIN:-$HOME/edward-build/edward-desktop-signing.keychain-db}"
PASS_FILE="${EDWARD_DESKTOP_SIGNING_PASS:-$SECRETS/desktop-signing-keychain-pass}"
P12="${EDWARD_DESKTOP_SIGNING_P12:-$SECRETS/desktop-signing.p12}"
NAME="${EDWARD_DESKTOP_SIGNING_NAME:-Edward for Mac (self-signed)}"
OPENSSL=/usr/bin/openssl  # LibreSSL: its PKCS#12 is one `security import` reads

die() { echo "self-sign: $*" >&2; exit 1; }

unlock() {
  security unlock-keychain -p "$(cat "$PASS_FILE")" "$KC"
  security set-keychain-settings "$KC" 2>/dev/null || true  # no auto-lock mid-build
}

sha1() {
  security find-certificate -c "$NAME" -Z "$KC" 2>/dev/null | awk '/SHA-1 hash:/ {print $3; exit}'
}

ensure() {
  mkdir -p "$SECRETS" "$(dirname "$KC")"
  chmod 700 "$SECRETS"
  if [[ ! -f "$PASS_FILE" ]]; then
    (umask 077; "$OPENSSL" rand -hex 24 > "$PASS_FILE")
    chmod 600 "$PASS_FILE"
  fi
  local pass; pass="$(cat "$PASS_FILE")"
  [[ -f "$KC" ]] || security create-keychain -p "$pass" "$KC"
  unlock
  if [[ -z "$(sha1)" ]]; then
    local tmp; tmp="$(mktemp -d)"
    if [[ ! -f "$P12" ]]; then
      cat > "$tmp/cert.cnf" <<CNF
[req]
distinguished_name = dn
x509_extensions = ext
prompt = no
[dn]
CN = $NAME
O = Edward
[ext]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,codeSigning
subjectKeyIdentifier = hash
CNF
      "$OPENSSL" req -x509 -newkey rsa:2048 -nodes -keyout "$tmp/key.pem" -out "$tmp/cert.pem" \
        -days 7300 -config "$tmp/cert.cnf" 2>/dev/null
      (umask 077; "$OPENSSL" pkcs12 -export -inkey "$tmp/key.pem" -in "$tmp/cert.pem" -name "$NAME" \
        -out "$P12" -passout "pass:$pass")
    fi
    security import "$P12" -k "$KC" -P "$pass" -T /usr/bin/codesign >/dev/null
    security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$pass" "$KC" >/dev/null
    rm -rf "$tmp"
  fi
  local h; h="$(sha1)"
  [[ -n "$h" ]] || die "no identity in $KC after import"
  echo "$h"
}

sign() {
  local app="${1:?usage: self-sign.sh sign <Edward.app> [entitlements.plist]}" ent="${2:-}"
  [[ -d "$app" ]] || die "no app at $app"
  local h; h="$(ensure)"

  local prev=()
  while IFS= read -r line; do
    line="${line//\"/}"; line="${line#"${line%%[![:space:]]*}"}"
    [[ -n "$line" ]] && prev+=("$line")
  done < <(security list-keychains -d user)
  # shellcheck disable=SC2317
  restore() { security list-keychains -d user -s "${prev[@]}" 2>/dev/null || true; }
  trap restore EXIT INT TERM
  security list-keychains -d user -s "${prev[@]}" "$KC"

  # Inside out: nested code first, then the app (no --deep: it signs the
  # wrong things in the wrong order and drops per-item entitlements).
  local item
  if [[ -d "$app/Contents/Frameworks" ]]; then
    while IFS= read -r item; do
      codesign --force --sign "$h" --timestamp=none "$item"
    done < <(find "$app/Contents/Frameworks" -maxdepth 1 \( -name '*.framework' -o -name '*.dylib' -o -name '*.bundle' \))
  fi
  if [[ -d "$app/Contents/PlugIns" ]]; then
    while IFS= read -r item; do
      codesign --force --sign "$h" --timestamp=none "$item"
    done < <(find "$app/Contents/PlugIns" -maxdepth 1 -name '*.appex')
  fi
  local args=(--force --sign "$h" --timestamp=none)
  [[ -n "$ent" ]] && args+=(--entitlements "$ent")
  codesign "${args[@]}" "$app"
  restore
  trap - EXIT INT TERM

  codesign --verify --strict --deep "$app" || die "the signed app doesn't verify"
  requirement "$app"
}

requirement() {
  codesign -d -r - "${1:?usage: self-sign.sh requirement <app>}" 2>&1 | sed -n 's/^designated => //p'
}

case "${1:-}" in
  ensure) ensure ;;
  sign) shift; sign "$@" ;;
  requirement) shift; requirement "$@" ;;
  *) die "usage: self-sign.sh ensure | sign <app> [entitlements] | requirement <app>" ;;
esac
