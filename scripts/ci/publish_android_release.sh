#!/usr/bin/env bash
# Publishes a signed APK as GitHub Release vVERSION, tagged at GITHUB_SHA.
# Usage: publish_android_release.sh VERSION APK
set -euo pipefail

VERSION="$1"
APK="$2"

# SHA-256 of the certificate that signed v1.0.1. Android refuses an update signed
# with another certificate, and Google Sign-In only works with this one. CI falls
# back to a debug key when the keystore secret is missing, so check every time.
EXPECTED_CERT="00cd04d987fdda97d434046080c145d56cf3719d4396645b17943134a798bc80"

APKSIGNER="$(command -v apksigner || find "${ANDROID_HOME:-/nonexistent}/build-tools" -name apksigner 2>/dev/null | sort -V | tail -n 1)"
if [ -z "$APKSIGNER" ]; then
  echo "ERROR: apksigner not found."
  exit 1
fi

CERTS="$("$APKSIGNER" verify --print-certs "$APK" \
  | sed -nE 's/.*certificate SHA-256 digest: ([0-9a-f]{64}).*/\1/p' | sort -u)"
if [ "$CERTS" != "$EXPECTED_CERT" ]; then
  echo "ERROR: ${APK} is not signed with the release certificate (found: ${CERTS:-none}). Not publishing."
  exit 1
fi
echo "Signature matches the release certificate."

ASSET="$(dirname "$APK")/reclaima-v${VERSION}-release.apk"
cp "$APK" "$ASSET"
gh release create "v${VERSION}" "$ASSET" \
  --repo "$GITHUB_REPOSITORY" \
  --target "$GITHUB_SHA" \
  --title "v${VERSION}" \
  --generate-notes
