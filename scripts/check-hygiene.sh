#!/usr/bin/env bash
# Repository hygiene guard (ADR 0009): no AI-attribution trailers in the commit range or the PR body,
# no tracked planning/assistant paths, no absolute local paths in the tree.
#
# Env (all optional): HYGIENE_BASE  start of the range (exclusive); unset, empty or all zeros means
#                                   scan all history reachable from HYGIENE_HEAD
#                     HYGIENE_HEAD  end of the range (default HEAD)
#                     PR_BODY       pull request description to scan with the same pattern
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

attribution='^[[:space:]]*(co-authored-by|claude-session):|noreply@anthropic\.com|generated with .?claude'
head_ref="${HYGIENE_HEAD:-HEAD}"
base="${HYGIENE_BASE:-}"
range="$head_ref"
if [ -n "$base" ] && [[ ! "$base" =~ ^0+$ ]] && git cat-file -e "$base^{commit}" 2>/dev/null; then
  range="$base..$head_ref"
fi

failures=0
fail() {
  echo "hygiene FAIL: $*" >&2
  failures=$((failures + 1))
}

# 1. commit messages
commits=$(git rev-list "$range")
count=0
for sha in $commits; do
  count=$((count + 1))
  message=$(git log -1 --format=%B "$sha")
  if grep -qiE "$attribution" <<<"$message"; then
    fail "commit ${sha:0:12} carries an AI-attribution trailer"
  fi
done

# 2. pull request description
if [ -n "${PR_BODY:-}" ] && grep -qiE "$attribution" <<<"$PR_BODY"; then
  fail "the pull request description carries an AI-attribution trailer or footer"
fi

# 3. planning and assistant working directories must never be tracked
tracked=$(git ls-files -- .planning .claude)
if [ -n "$tracked" ]; then
  fail "tracked planning/assistant paths: $(echo "$tracked" | head -5 | tr '\n' ' ')"
fi

# 4. no absolute local paths (git grep: 0 = match, 1 = none, other = error)
rc=0
paths=$(git grep -nI -e '/Users/' -- . ':!scripts/check-hygiene.sh' ':!tests/repo/**') || rc=$?
if [ "$rc" -eq 0 ]; then
  fail "absolute local path in the tree: $(echo "$paths" | head -5 | tr '\n' ' ')"
elif [ "$rc" -ne 1 ]; then
  echo "hygiene FAIL: git grep errored (exit $rc)" >&2
  exit 1
fi

if [ "$failures" -ne 0 ]; then
  exit 1
fi
echo "hygiene OK ($count commits checked)"
