"""Shared pytest fixtures generating synthetic vertical & landscape clips with FFmpeg."""

from __future__ import annotations

from pathlib import Path

import pytest

from shorts_v2.config import AppConfig, load_config
from shorts_v2.utils.media import run_ffmpeg


@pytest.fixture
def test_cfg(tmp_path: Path) -> AppConfig:
    cfg = load_config()
    cfg.workspace_dir = tmp_path / "workspace"
    cfg.voices_dir = tmp_path / "voices"
    cfg.workspace_dir.mkdir(parents=True, exist_ok=True)
    cfg.voices_dir.mkdir(parents=True, exist_ok=True)
    cfg.render.preset = "ultrafast"
    return cfg


@pytest.fixture
def vertical_sample_video(tmp_path: Path) -> Path:
    out = tmp_path / "sample_vertical.mp4"
    run_ffmpeg(
        [
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=720x960:rate=30:duration=12",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=300:sample_rate=48000:duration=12",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(out),
        ]
    )
    return out


@pytest.fixture
def landscape_sample_video(tmp_path: Path) -> Path:
    out = tmp_path / "sample_landscape.mp4"
    run_ffmpeg(
        [
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1280x720:rate=30:duration=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=240:sample_rate=48000:duration=10",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(out),
        ]
    )
    return out
