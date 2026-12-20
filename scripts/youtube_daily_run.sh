#!/usr/bin/env bash
set -euo pipefail

# Shorts-V2 Dual-Channel (허니잼유머 KR + ハニ笑 JP) Daily YouTube Shorts Runner
# Modes:
#   bash scripts/youtube_daily_run.sh upload    -> Schedule next 2 KR + 2 JP at 07:30,19:00 (+09:00)
#   bash scripts/youtube_daily_run.sh comments  -> Post queued pinned comments for newly public Shorts
#   bash scripts/youtube_daily_run.sh status    -> Show OAuth status & Drive paired queue

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if ! command -v shorts-v2 >/dev/null 2>&1; then
  pip install -q -e .
fi

MODE="${1:-status}"
case "$MODE" in
  upload)
    shorts-v2 youtube schedule-batch --channels kr --from-drive --next 2 --time 07:30,19:00 --tz Asia/Seoul --sync-drive-ledger
    shorts-v2 youtube schedule-batch --channels jp --from-drive --next 2 --time 07:30,19:00 --tz Asia/Tokyo --sync-drive-ledger
    ;;
  comments)
    shorts-v2 youtube post-pending-comments --sync-drive-ledger
    ;;
  dry-run)
    shorts-v2 youtube status --verify-channels
    shorts-v2 youtube schedule-batch --channels kr --from-drive --next 2 --time 07:30,19:00 --tz Asia/Seoul --dry-run
    shorts-v2 youtube schedule-batch --channels jp --from-drive --next 2 --time 07:30,19:00 --tz Asia/Tokyo --dry-run
    ;;
  status)
    shorts-v2 youtube status --verify-channels
    ;;
  *)
    echo "Usage: $0 {upload|comments|dry-run|status}" >&2
    exit 2
    ;;
esac
