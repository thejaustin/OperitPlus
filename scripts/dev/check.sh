#!/usr/bin/env bash
# Fast on-device checks. The real compile gate is CI (android-build.yml):
# a full build needs NDK + Rust + native deps that don't fit on-device.
# Usage: bash scripts/dev/check.sh [--verbose] [FILE...]
set -euo pipefail
cd "$(dirname "$0")/../.."
python3 -P scripts/dev/check_i18n.py "$@"
