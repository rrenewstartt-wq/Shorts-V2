#!/usr/bin/env bash
set -euo pipefail

# Shorts-V2 End-to-End Autonomous Production + Drive Publish + YouTube Scheduled Upload Runner
# Usage:
#   bash scripts/auto_produce_daily.sh [count] [max_buffer_days] [--dry-run]

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if ! command -v shorts-v2 >/dev/null 2>&1; then
  pip install -q -e .
fi

COUNT="${1:-1}"
MAX_BUFFER="${2:-5.0}"
EXTRA_FLAG="${3:-}"

if [ -n "$EXTRA_FLAG" ]; then
  shorts-v2 auto-produce --count "$COUNT" --max-buffer-days "$MAX_BUFFER" --upload-youtube "$EXTRA_FLAG"
else
  shorts-v2 auto-produce --count "$COUNT" --max-buffer-days "$MAX_BUFFER" --upload-youtube
fi
