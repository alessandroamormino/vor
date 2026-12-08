#!/usr/bin/env bash
# Read-only: compares the live repository settings with .github/rulesets/main.json and the settings
# applied by scripts/bootstrap-github.sh. Prints `ruleset OK` or every mismatch.
#
#   GH_REPO=<owner>/<repo> scripts/verify-ruleset.sh
set -euo pipefail

: "${GH_REPO:?set GH_REPO=<owner>/<repo>}"
# Same variable and format as the gh CLI, so exporting it also points every gh command at the repo.
[[ $GH_REPO == ?*/?* ]] || { echo "set GH_REPO=<owner>/<repo> (got: $GH_REPO)" >&2; exit 1; }
cd "$(git rev-parse --show-toplevel)"
repo="repos/$GH_REPO"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

id=$(gh api "$repo/rulesets" --jq '.[] | select(.name == "main") | .id' | head -n 1)
if [ -z "$id" ]; then
  echo "mismatch: no ruleset named 'main' on $GH_REPO" >&2
  exit 1
fi
gh api "$repo/rulesets/$id" >"$tmp/ruleset.json"
gh api "$repo/actions/permissions" >"$tmp/permissions.json"
gh api "$repo/actions/permissions/workflow" >"$tmp/workflow.json"
gh api "$repo" >"$tmp/repo.json"

python3 - "$tmp" .github/rulesets/main.json <<'PY'
import json
import sys

tmp, local_path = sys.argv[1], sys.argv[2]


def load(path):
    with open(path) as f:
        return json.load(f)


want, live = load(local_path), load(f"{tmp}/ruleset.json")
errors = []


def check(label, expected, actual):
    if expected != actual:
        errors.append(f"{label}: expected {expected!r}, live {actual!r}")


for key in ("target", "enforcement", "bypass_actors"):
    check(key, want[key], live.get(key))
check("conditions", want["conditions"], live.get("conditions"))

want_rules = {r["type"]: r.get("parameters", {}) for r in want["rules"]}
live_rules = {r["type"]: r.get("parameters") or {} for r in live.get("rules", [])}
check("rule types", sorted(want_rules), sorted(live_rules))
for rtype, params in want_rules.items():
    for k, v in params.items():  # GitHub may add default keys; only ours are compared
        check(f"{rtype}.{k}", v, live_rules.get(rtype, {}).get(k))

check("sha_pinning_required", True, load(f"{tmp}/permissions.json").get("sha_pinning_required"))
check("default_workflow_permissions", "read",
      load(f"{tmp}/workflow.json").get("default_workflow_permissions"))
repo = load(f"{tmp}/repo.json")
check("allow_merge_commit", False, repo.get("allow_merge_commit"))
check("allow_rebase_merge", False, repo.get("allow_rebase_merge"))

if errors:
    print("\n".join(f"mismatch: {e}" for e in errors), file=sys.stderr)
    sys.exit(1)
print("ruleset OK")
PY
