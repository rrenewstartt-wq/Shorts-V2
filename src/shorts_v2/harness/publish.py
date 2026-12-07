"""Google Drive release delivery courier (`09_release_desk`) using the connected `gdrive` CLI."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from shorts_v2.harness.state import file_sha256, utc_now_iso
from shorts_v2.models import RenderArtifacts


import re


def _ensure_episode_subfolder(gdrive_bin: str, parent_folder_id: str, folder_name: str) -> str:
    """Create or reuse `folder_name` directly inside `parent_folder_id` on Google Drive."""
    ls_proc = subprocess.run([gdrive_bin, "readonly", "ls", parent_folder_id], capture_output=True, text=True)
    if ls_proc.returncode == 0:
        for line in ls_proc.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[1] == folder_name and "folder" in parts:
                return parts[0]

    mk_proc = subprocess.run(
        [gdrive_bin, "mutate", "mkdir", folder_name, "--parent", parent_folder_id],
        capture_output=True,
        text=True,
    )
    if mk_proc.returncode != 0:
        raise RuntimeError(f"gdrive mkdir failed for {folder_name}: {mk_proc.stderr.strip()}")
    match = re.search(r"ID:\s*([A-Za-z0-9_-]+)", mk_proc.stdout)
    if not match:
        raise RuntimeError(f"Could not parse created Drive folder ID from: {mk_proc.stdout.strip()}")
    return match.group(1)


def publish_episode_to_gdrive(
    episode_dir: Path,
    folder_id: str | None = None,
    parent_folder_id: str | None = None,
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
        ep_dir / "youtube_seo.txt",
        ep_dir / "ypp_report.md",
        ep_dir / "harness" / "council_audit.md",
        ep_dir / "jev_audit" / "full_5stage_verdict.md",
        ep_dir / "jev_audit" / "jp_native_qa_latest.md",
    ]
    files_to_upload = [p for p in candidates if p.exists()]
    if not files_to_upload:
        raise FileNotFoundError(f"No release artifacts found in {ep_dir}")

    gdrive_bin = shutil.which("gdrive")
    if not dry_run and not gdrive_bin:
        raise RuntimeError("`gdrive` CLI is not available on PATH. Connect Google Drive plugin or run with `--dry-run`.")

    target_folder_id = folder_id
    if not dry_run and not target_folder_id and parent_folder_id:
        target_folder_id = _ensure_episode_subfolder(
            gdrive_bin,  # type: ignore[arg-type]
            parent_folder_id=parent_folder_id,
            folder_name=f"Shorts-V2_{rm.episode_id}",
        )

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
        if target_folder_id:
            cmd.extend(["--parent", target_folder_id])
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
        "parent_folder_id": parent_folder_id or "",
        "folder_id": target_folder_id or "",
        "final_mp4_sha256": file_sha256(rm.output_mp4),
        "artifacts": uploaded,
    }
    receipt_path = ep_dir / "release_receipt.json"
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    return receipt
