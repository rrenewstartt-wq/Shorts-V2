#!/usr/bin/env bash
set -euo pipefail

# One-command setup for running OpenBMB/VoxCPM2 on a local GPU PC (CUDA) or Apple Silicon Mac (MPS).
# Usage:
#   bash scripts/setup_voxcpm2_gpu.sh           # install deps & verify VoxCPM2
#   bash scripts/setup_voxcpm2_gpu.sh --serve   # install & start FastAPI server on port 8765

echo "[Shorts-V2] Installing package with VoxCPM2 dependencies..."
python3 -m pip install -e ".[voxcpm]"

echo "[Shorts-V2] Verifying VoxCPM import & PyTorch accelerator..."
python3 - <<'PY'
import torch
from voxcpm import VoxCPM

device = "cuda" if torch.cuda.is_available() else ("mps" if torch.backends.mps.is_available() else "cpu")
print(f"VoxCPM ready! Detected accelerator: {device}")
if device == "cpu":
    print("WARNING: No CUDA/MPS GPU detected. VoxCPM2 will run slowly on CPU.")
PY

if [[ "${1:-}" == "--serve" ]]; then
  echo "[Shorts-V2] Launching VoxCPM2 HTTP voice cloning server on 0.0.0.0:8765..."
  exec shorts-v2 voice serve --host 0.0.0.0 --port 8765
fi
