#!/usr/bin/env bash
# Owner-run, idempotent: applies the repository guardrails (ruleset, Actions hardening, merge settings,
# Pages) to the remote repository. Needs: gh logged in as a repository admin, `main` already pushed.
#
#   GH_REPO=<owner>/<repo> scripts/bootstrap-github.sh
#
# The owner and repository come only from the environment; nothing here is specific to one account.
set -euo pipefail

: "${GH_REPO:?set GH_REPO=<owner>/<repo>}"
# Same variable and format as the gh CLI, so exporting it also points every gh command at the repo.
[[ $GH_REPO == ?*/?* ]] || { echo "set GH_REPO=<owner>/<repo> (got: $GH_REPO)" >&2; exit 1; }
cd "$(git rev-parse --show-toplevel)"
repo="repos/$GH_REPO"

gh auth status >/dev/null

# The first push must precede the ruleset: with the ruleset active, even the owner cannot push to main.
if ! git ls-remote --exit-code --heads origin main >/dev/null 2>&1; then
  echo "origin has no main branch: push main first (git push -u origin main), then re-run." >&2
  exit 1
fi

echo "1/5 ruleset 'main' (from .github/rulesets/main.json)"
id=$(gh api "$repo/rulesets" --jq '.[] | select(.name == "main") | .id' | head -n 1)
if [ -n "$id" ]; then
  gh api -X PUT "$repo/rulesets/$id" --input .github/rulesets/main.json >/dev/null
  echo "    updated ruleset $id"
else
  gh api -X POST "$repo/rulesets" --input .github/rulesets/main.json >/dev/null
  echo "    created ruleset"
fi

echo "2/5 Actions: all actions allowed but SHA pinning required"
gh api -X PUT "$repo/actions/permissions" -F enabled=true -f allowed_actions=all \
  -F sha_pinning_required=true >/dev/null

echo "3/5 Actions: read-only default token, workflows cannot approve pull requests"
gh api -X PUT "$repo/actions/permissions/workflow" -f default_workflow_permissions=read \
  -F can_approve_pull_request_reviews=false >/dev/null

echo "4/5 merge settings: squash only, PR title as commit title, blank body (no generated co-author lines)"
gh api -X PATCH "$repo" -F allow_squash_merge=true -F allow_merge_commit=false \
  -F allow_rebase_merge=false -f squash_merge_commit_title=PR_TITLE \
  -f squash_merge_commit_message=BLANK -F delete_branch_on_merge=true >/dev/null ||
  echo "    FAILED: set it in the UI: Settings > General > Pull Requests: squash only, default message 'Pull request title', body blank"

echo "5/5 GitHub Pages from Actions"
if ! gh api -X POST "$repo/pages" -f build_type=workflow >/dev/null 2>&1; then
  gh api -X PUT "$repo/pages" -f build_type=workflow >/dev/null 2>&1 ||
    echo "    FAILED: set it in the UI: Settings > Pages > Build and deployment > Source: GitHub Actions"
fi

echo
echo "Remaining manual step: store the release-please token (prompts for the value, never echoed here):"
echo "  gh secret set RELEASE_PLEASE_TOKEN --repo \"$GH_REPO\""
echo "Then check everything with: GH_REPO=$GH_REPO scripts/verify-ruleset.sh"
