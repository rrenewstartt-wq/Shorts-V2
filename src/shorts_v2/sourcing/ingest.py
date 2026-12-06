"""Ingest a local video file (or manually downloaded clip) into a standardized RedditCandidate."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from shorts_v2.config import AppConfig
from shorts_v2.models import RedditCandidate
from shorts_v2.sourcing.risk_guard import assess_candidate_risk
from shorts_v2.utils.media import probe_media
from shorts_v2.utils.text import slugify


def ingest_local_video(
    video_path: str | Path,
    cfg: AppConfig,
    title: str = "",
    author: str = "original_creator",
    subreddit: str = "Unexpected",
    source_url: str = "",
    platform: str = "Reddit",
    episode_dir: Path | None = None,
) -> tuple[RedditCandidate, Path]:
    """Copy and probe a local video into a Shorts-V2 episode workspace."""
    src = Path(video_path).resolve()
    if not src.exists():
        raise FileNotFoundError(f"Source video not found: {src}")

    probe = probe_media(src)
    short_hash = hashlib.sha1(f"{src.name}:{probe.duration_sec}".encode("utf-8")).hexdigest()[:8]
    clean_title = title.strip() or src.stem.replace("_", " ").replace("-", " ")
    episode_id = f"{slugify(clean_title, max_len=28)}-{short_hash}"

    target_dir = episode_dir or (cfg.workspace_dir / "episodes" / episode_id)
    target_dir.mkdir(parents=True, exist_ok=True)

    dst_video = target_dir / f"source{src.suffix or '.mp4'}"
    if src != dst_video.resolve():
        shutil.copy2(src, dst_video)

    cand = RedditCandidate(
        id=episode_id,
        subreddit=subreddit,
        title=clean_title,
        author=author,
        permalink=source_url or f"https://www.reddit.com/r/{subreddit}",
        url=source_url or str(src),
        duration_sec=probe.duration_sec,
        has_audio=probe.has_audio,
        domain="local",
        platform=platform,
        viral_score=85.0,
        local_video_path=str(dst_video.resolve()),
    )
    cand.risk = assess_candidate_risk(
        cand,
        agency_blocklist=cfg.sourcing.agency_blocklist,
        allow_nsfw=cfg.sourcing.allow_nsfw,
        channel_name=cfg.channel.name,
        channel_handle=cfg.channel.handle,
    )
    (target_dir / "candidate.json").write_text(
        cand.model_dump_json(indent=2), encoding="utf-8"
    )
    return cand, target_dir
