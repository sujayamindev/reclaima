#!/usr/bin/env bash
# Decides whether Mobile CI has to run. Writes mobile=true or mobile=false to
# GITHUB_OUTPUT.
#
# Pull requests: when they change a mobile path. Pushes to main: when a mobile
# path changed since Mobile CI last passed on main, when it failed the last time
# it ran, or when the app version still has to be released. Manual runs always.
# Anything unclear (API error, unknown commit, no earlier run) means run.
# Needs the full history and the repository's tags to be fetched.
set -euo pipefail

# The app, and the scripts and workflow that check and release it.
MOBILE_PATHS=(mobile scripts/ci .github/workflows)

decide() {
  echo "$2"
  echo "mobile=$1" >> "$GITHUB_OUTPUT"
  exit 0
}

decide_by_changes_since() {
  local changed
  changed="$(git diff --name-only "$1" HEAD -- "${MOBILE_PATHS[@]}")" ||
    decide true "Could not compare with ${1}; running Mobile CI."
  if [ -n "$changed" ]; then
    decide true "Mobile-affecting files changed since ${1}:"$'\n'"${changed}"
  fi
  decide false "No mobile-affecting files changed since ${1}; skipping Mobile CI."
}

if [ "$EVENT_NAME" = "pull_request" ]; then
  decide_by_changes_since "$PR_BASE_SHA"
fi
if [ "$EVENT_NAME" != "push" ]; then
  decide true "Manual run; running Mobile CI."
fi

# Mobile CI builds the release, so a version without a tag needs it. If the check
# itself fails, Mobile CI runs it again and reports why.
RELEASE_OUTPUT="$(mktemp)"
trap 'rm -f "$RELEASE_OUTPUT"' EXIT
if ! GITHUB_OUTPUT="$RELEASE_OUTPUT" bash scripts/ci/check_release_needed.sh ||
  ! grep -qx "release=false" "$RELEASE_OUTPUT"; then
  decide true "The app version still has to be released; running Mobile CI."
fi

# Newest first. Runs that skipped Mobile CI are passed over: the comparison starts
# at the last run that did not, so it covers their changes too.
RUNS="$(gh api "repos/${GITHUB_REPOSITORY}/actions/workflows/ci-cd.yml/runs?branch=main&event=push&status=completed&per_page=20" \
  --jq '.workflow_runs[] | "\(.id) \(.head_sha)"')" || RUNS=""
while read -r RUN_ID RUN_SHA; do
  [ -n "$RUN_ID" ] || continue
  RESULT="$(gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${RUN_ID}/jobs?per_page=100" \
    --jq '.jobs[] | select(.name == "Mobile CI") | .conclusion' < /dev/null)" ||
    decide true "Could not read run ${RUN_ID}; running Mobile CI."
  case "$RESULT" in
    "" | skipped) continue ;;
    success) ;;
    *) decide true "Mobile CI ended as '${RESULT}' on ${RUN_SHA}; running it again." ;;
  esac
  if ! git merge-base --is-ancestor "$RUN_SHA" HEAD 2>/dev/null; then
    decide true "Commit ${RUN_SHA} is not in this branch's history; running Mobile CI."
  fi
  decide_by_changes_since "$RUN_SHA"
done <<< "$RUNS"

decide true "No recent Mobile CI result found on main; running it."
