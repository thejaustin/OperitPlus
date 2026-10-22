#!/usr/bin/env bash
# Merge upstream (AAswordman/Operit) into the fork's main. Never rebases, never pushes.
# Usage: bash scripts/dev/sync-upstream.sh [main|dev]   (default: main)
set -euo pipefail
cd "$(dirname "$0")/../.."
ref="${1:-main}"
if [ "$(git branch --show-current)" != "main" ]; then
  echo "switch to main first (current: $(git branch --show-current))" >&2
  exit 1
fi
if ! git diff --quiet || ! git diff --cached --quiet; then
  echo "working tree dirty; commit or stash first" >&2
  exit 1
fi
git fetch upstream main dev
git merge "upstream/$ref" --no-edit
git log --oneline -1
echo "merged upstream/$ref; review, then push when the user says so"
