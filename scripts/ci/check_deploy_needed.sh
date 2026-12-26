#!/usr/bin/env bash
# Decides whether a push to main needs a production deploy. Writes deploy=true
# or deploy=false to GITHUB_OUTPUT.
#
# Compares HEAD with the last deployed commit, not the previous push, so a change
# whose deploy failed or was skipped still goes out with the next push. Anything
# unclear (no deployment found, API error, unknown commit) means deploy.
set -euo pipefail

# What the image is built from, and what the deploy copies to the server.
DEPLOY_PATHS=(backend deploy krakend.tmpl)

decide() {
  echo "$2"
  echo "deploy=$1" >> "$GITHUB_OUTPUT"
  exit 0
}

if [ "$EVENT_NAME" != "push" ]; then
  decide true "Not a push; the deploy input decides."
fi

DEPLOYMENTS="repos/${GITHUB_REPOSITORY}/deployments"
LATEST="$(gh api "${DEPLOYMENTS}?environment=production&per_page=1" --jq '.[0] | select(.) | "\(.id) \(.sha)"')" || LATEST=""
read -r DEPLOYMENT_ID DEPLOYED_SHA <<< "$LATEST" || true
if [ -z "${DEPLOYMENT_ID:-}" ] || [ -z "${DEPLOYED_SHA:-}" ]; then
  decide true "No previous production deployment found; deploying."
fi

# Newest status first. A failed deploy may have left the server half updated.
STATE="$(gh api "${DEPLOYMENTS}/${DEPLOYMENT_ID}/statuses?per_page=1" --jq '.[0].state // ""')" || STATE=""
if [ "$STATE" != "success" ]; then
  decide true "Last deployment (${DEPLOYED_SHA}) ended as '${STATE:-unknown}'; deploying."
fi

if ! git merge-base --is-ancestor "$DEPLOYED_SHA" HEAD 2>/dev/null; then
  decide true "Deployed commit ${DEPLOYED_SHA} is not in this branch's history; deploying."
fi

CHANGED="$(git diff --name-only "$DEPLOYED_SHA" HEAD -- "${DEPLOY_PATHS[@]}")"
if [ -n "$CHANGED" ]; then
  decide true "Deployable files changed since ${DEPLOYED_SHA}:"$'\n'"${CHANGED}"
fi

decide false "No deployable files changed since ${DEPLOYED_SHA}; skipping build and deploy."
