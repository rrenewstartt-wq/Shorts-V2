#!/usr/bin/env python3
"""Top-level convenience runner for the Shorts-V2 Standalone Studio Harness.

Examples:
    python3 studio_harness.py status workspace/demo_episode
    python3 studio_harness.py jev-hook workspace/demo_episode --offline-eval
    python3 studio_harness.py jev-score workspace/demo_episode --offline-eval
    python3 studio_harness.py jev-video workspace/demo_episode --offline-eval
    python3 studio_harness.py watch-qa workspace/demo_episode --agent-id qa_independent_01
    python3 studio_harness.py council workspace/demo_episode
    python3 studio_harness.py full-demo
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from shorts_v2.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["harness", *sys.argv[1:]]))
