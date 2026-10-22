#!/usr/bin/env bash
# Create a worktree + branch for an upstream PR, cut from upstream/dev (upstream's PR target).
# A worktree (not `git switch`) keeps the main checkout on fork main, so CLAUDE.md,
# .claude/ and scripts/dev/ stay present. Fork-only files do not exist in the worktree.
# Usage: bash scripts/dev/pr-branch.sh feat/short-description
#   -> ~/projects/OperitPlus-wt/feat-short-description
# Remove when merged: git worktree remove ../OperitPlus-wt/<dir>
set -euo pipefail
cd "$(dirname "$0")/../.."
name="${1:?usage: pr-branch.sh <feat|fix|docs|ci|refactor|test>/short-description}"
if ! [[ "$name" =~ ^(feat|fix|docs|ci|refactor|test)/[a-z0-9._-]+$ ]]; then
  echo "branch must match upstream CONTRIBUTING: feat/ fix/ docs/ ci/ refactor/ test/ + kebab description" >&2
  exit 1
fi
dir="$(cd .. && pwd)/OperitPlus-wt/${name//\//-}"
git fetch upstream dev
git worktree add -b "$name" "$dir" upstream/dev
echo "worktree: $dir  (branch $name from upstream/dev)"
echo "check:    cd $dir && bash $(pwd)/scripts/dev/check.sh"
echo "PR:       against AAswordman/Operit:dev with their PR template"
