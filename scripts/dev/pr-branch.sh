#!/usr/bin/env bash
# Create a branch for an upstream PR, cut from upstream/dev (upstream's PR target).
# Fork-only files (CLAUDE.md, AI_DEVLOG.md, scripts/dev, .claude) do not exist on it.
# Usage: bash scripts/dev/pr-branch.sh feat/short-description
set -euo pipefail
cd "$(dirname "$0")/../.."
name="${1:?usage: pr-branch.sh <feat|fix|docs|ci|refactor|test>/short-description}"
if ! [[ "$name" =~ ^(feat|fix|docs|ci|refactor|test)/[a-z0-9._-]+$ ]]; then
  echo "branch must match upstream CONTRIBUTING: feat/ fix/ docs/ ci/ refactor/ test/ + kebab description" >&2
  exit 1
fi
git fetch upstream dev
git switch -c "$name" upstream/dev
echo "on $name (from upstream/dev). Open the PR against AAswordman/Operit:dev with their PR template."
