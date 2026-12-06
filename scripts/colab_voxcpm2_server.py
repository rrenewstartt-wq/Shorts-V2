"""Standalone Google Colab / remote GPU launcher for the Shorts-V2 VoxCPM2 voice cloning server.

Usage inside a Google Colab notebook (with GPU runtime T4/L4/A100 enabled):
    !pip install -q voxcpm soundfile fastapi uvicorn python-multipart pyngrok
    !git clone <your-Shorts-V2-repo-url> Shorts-V2
    !python Shorts-V2/scripts/colab_voxcpm2_server.py --port 8765 --token my-secret-token

Then copy the printed URL into your local `.env`:
    VOXCPM2_BACKEND=voxcpm2_http
    VOXCPM2_SERVER_URL=https://<public-tunnel-url>
    VOXCPM2_API_TOKEN=my-secret-token
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Shorts-V2 VoxCPM2 FastAPI server on Colab/GPU")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--device", default="auto", help="auto | cuda | mps | cpu")
    parser.add_argument("--token", default="", help="Optional Bearer API token")
    parser.add_argument(
        "--ngrok",
        action="store_true",
        help="Open a public ngrok tunnel automatically (requires NGROK_AUTHTOKEN env var)",
    )
    args = parser.parse_args()

    if args.token:
        os.environ["VOXCPM2_API_TOKEN"] = args.token
    os.environ["VOXCPM2_DEVICE"] = args.device

    import uvicorn

    from shorts_v2.config import load_config
    from shorts_v2.voice.server import create_voxcpm2_app

    cfg = load_config()
    cfg.voice.device = args.device
    if args.token:
        cfg.voice.api_token = args.token

    if args.ngrok:
        try:
            from pyngrok import ngrok  # type: ignore[import-not-found]

            tunnel = ngrok.connect(args.port, "http")
            print(f"[Shorts-V2] Public VoxCPM2 URL: {tunnel.public_url}")
            print(f"[Shorts-V2] Set VOXCPM2_SERVER_URL={tunnel.public_url} in your local .env")
        except ImportError:
            print("[Shorts-V2] pyngrok not installed; run `pip install pyngrok` or expose port manually.")

    app = create_voxcpm2_app(cfg)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
