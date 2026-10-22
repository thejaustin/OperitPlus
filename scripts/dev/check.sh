#!/usr/bin/env bash
# Fast on-device checks. The real compile gate is CI (android-build.yml):
# a full build needs NDK + Rust + native deps that don't fit on-device.
# Checks the git worktree you run it from, so it also works inside
# upstream-PR worktrees: bash ~/projects/OperitPlus/scripts/dev/check.sh
# Usage: bash scripts/dev/check.sh [--verbose] [FILE...]
set -euo pipefail
python3 -P "$(dirname "$0")/check_i18n.py" "$@"
