#!/usr/bin/env bash
# Decides whether the version in mobile/pubspec.yaml still has to be released.
# Writes release=true|false and version=X.Y.Z to GITHUB_OUTPUT.
#
# A version is released when its tag (vX.Y.Z) exists, so a release that failed is
# retried by the next push. Fails if a new version would not install as an update.
# Needs the repository's tags to be fetched.
set -euo pipefail

PUBSPEC="mobile/pubspec.yaml"

read_version() { sed -nE 's/^version:[[:space:]]*([^[:space:]#]+).*/\1/p' | head -n 1; }

FULL="$(read_version < "$PUBSPEC")"
if ! [[ "$FULL" =~ ^([0-9]+\.[0-9]+\.[0-9]+)\+([0-9]+)$ ]]; then
  echo "ERROR: version '${FULL}' in ${PUBSPEC} is not in the form X.Y.Z+N."
  exit 1
fi
NAME="${BASH_REMATCH[1]}"
BUILD="${BASH_REMATCH[2]}"
echo "version=${NAME}" >> "$GITHUB_OUTPUT"

# The settings screen shows this constant.
CONSTANTS="mobile/lib/core/constants/app_constants.dart"
if ! grep -qF "appVersion = '${NAME}'" "$CONSTANTS"; then
  echo "ERROR: appVersion in ${CONSTANTS} does not match version ${NAME} in ${PUBSPEC}."
  exit 1
fi

if git rev-parse -q --verify "refs/tags/v${NAME}" >/dev/null; then
  echo "v${NAME} is already released; nothing to publish."
  echo "release=false" >> "$GITHUB_OUTPUT"
  exit 0
fi

LAST_TAG="$(git tag --list 'v[0-9]*.[0-9]*.[0-9]*' --sort=-v:refname | head -n 1)"
if [ -n "$LAST_TAG" ]; then
  if [ "$(printf '%s\n' "${LAST_TAG#v}" "$NAME" | sort -V | tail -n 1)" != "$NAME" ]; then
    echo "ERROR: version ${NAME} is lower than the last release, ${LAST_TAG}."
    exit 1
  fi
  LAST_BUILD="$(git show "${LAST_TAG}:${PUBSPEC}" | read_version)"
  LAST_BUILD="${LAST_BUILD#*+}"
  if [ "$BUILD" -le "$LAST_BUILD" ]; then
    echo "ERROR: build number +${BUILD} must be higher than +${LAST_BUILD}, used by ${LAST_TAG}." \
         "Android uses it to tell which build is newer."
    exit 1
  fi
fi

echo "v${NAME} (build ${BUILD}) is new; it will be released from main."
echo "release=true" >> "$GITHUB_OUTPUT"
