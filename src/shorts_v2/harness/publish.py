"""Google Drive release delivery courier (`09_release_desk`) using the connected `gdrive` CLI."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from shorts_v2.harness.state import file_sha256, utc_now_iso
from shorts_v2.models import RenderArtifacts


def publish_episode_to_gdrive(
    episode_dir: Path,
    folder_id: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Upload final Short MP4, QA contact sheet, upload pack, YPP report, and council audit to Google Drive."""
    ep_dir = episode_dir.resolve()
    render_manifest = ep_dir / "render_manifest.json"
    if not render_manifest.exists():
        raise FileNotFoundError(f"Render manifest missing: {render_manifest}")

    rm = RenderArtifacts.model_validate_json(render_manifest.read_text(encoding="utf-8"))
    candidates = [
        Path(rm.output_mp4),
        Path(rm.qa_frames_png),
        Path(rm.upload_pack_md),
        Path(rm.srt_path),
        ep_dir / "ypp_report.md",
        ep_dir / "harness" / "council_audit.md",
    ]
    files_to_upload = [p for p in candidates if p.exists()]
    if not files_to_upload:
        raise FileNotFoundError(f"No release artifacts found in {ep_dir}")

    gdrive_bin = shutil.which("gdrive")
    if not dry_run and not gdrive_bin:
        raise RuntimeError("`gdrive` CLI is not available on PATH. Connect Google Drive plugin or run with `--dry-run`.")

    uploaded: list[dict[str, str]] = []
    for path in files_to_upload:
        sha = file_sha256(path)
        if dry_run:
            uploaded.append(
                {
                    "file": path.name,
                    "sha256": sha,
                    "status": "dry_run_ready",
                    "output": "",
                }
            )
            continue

        cmd = [gdrive_bin, "mutate", "upload", str(path)]  # type: ignore[list-item]
        if folder_id:
            cmd.extend(["--parent", folder_id])
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"gdrive upload failed for {path.name}: {proc.stderr.strip()}")
        uploaded.append(
            {
                "file": path.name,
                "sha256": sha,
                "status": "uploaded",
                "output": proc.stdout.strip(),
            }
        )

    receipt = {
        "episode_id": rm.episode_id,
        "published_at": utc_now_iso(),
        "dry_run": dry_run,
        "folder_id": folder_id or "",
        "final_mp4_sha256": file_sha256(rm.output_mp4),
        "artifacts": uploaded,
    }
    receipt_path = ep_dir / "release_receipt.json"
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    return receipt
