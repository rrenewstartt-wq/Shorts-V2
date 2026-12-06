"""FFmpeg / ffprobe media inspection, keyframe extraction, and QA contact sheet helpers."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from shorts_v2.models import KeyframeInfo, MediaProbe


class MediaToolError(RuntimeError):
    """Raised when ffmpeg or ffprobe fails."""


def require_binary(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise MediaToolError(
            f"Required binary `{name}` is not installed or not on PATH. "
            f"Install FFmpeg (e.g. `sudo apt-get install ffmpeg` or `brew install ffmpeg`)."
        )
    return path


def run_ffmpeg(args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    ffmpeg_bin = require_binary("ffmpeg")
    cmd = [ffmpeg_bin, "-hide_banner", "-loglevel", "error", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise MediaToolError(
            f"FFmpeg command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr.strip()}"
        )
    return proc


def probe_media(path: str | Path) -> MediaProbe:
    """Extract duration, resolution, fps, and codec metadata via ffprobe."""
    ffprobe_bin = require_binary("ffprobe")
    media_path = Path(path).resolve()
    if not media_path.exists():
        raise FileNotFoundError(f"Media file not found: {media_path}")

    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(media_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise MediaToolError(f"ffprobe failed on {media_path}: {proc.stderr.strip()}")

    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = float(fmt.get("duration") or 0.0)
    if duration <= 0.0 and v_stream and v_stream.get("duration"):
        duration = float(v_stream["duration"])
    if duration <= 0.0 and a_stream and a_stream.get("duration"):
        duration = float(a_stream["duration"])

    width = int(v_stream.get("width", 0)) if v_stream else 0
    height = int(v_stream.get("height", 0)) if v_stream else 0
    fps = 30.0
    if v_stream:
        rate_str = v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "30/1"
        if "/" in rate_str:
            num, den = rate_str.split("/", 1)
            if float(den) > 0:
                fps = round(float(num) / float(den), 3)
        else:
            fps = float(rate_str)

    return MediaProbe(
        path=str(media_path),
        duration_sec=round(duration, 3),
        width=width,
        height=height,
        fps=fps if fps > 0 else 30.0,
        has_audio=a_stream is not None,
        video_codec=str(v_stream.get("codec_name", "")) if v_stream else "",
        audio_codec=str(a_stream.get("codec_name", "")) if a_stream else "",
    )


def extract_keyframes(
    video_path: str | Path,
    out_dir: str | Path,
    count: int = 8,
    max_width: int = 640,
) -> list[KeyframeInfo]:
    """Extract evenly distributed keyframes across the clip for LLM visual analysis."""
    probe = probe_media(video_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    duration = max(0.5, probe.duration_sec)
    n = max(2, count)
    # Avoid exact 0.0 and exact EOF where decoders sometimes return blank frames
    timestamps = [
        round(min(duration - 0.08, max(0.05, duration * (i + 0.5) / n)), 3)
        for i in range(n)
    ]

    frames: list[KeyframeInfo] = []
    for idx, ts in enumerate(timestamps, start=1):
        frame_path = out / f"frame_{idx:02d}_{ts:.2f}s.jpg"
        run_ffmpeg(
            [
                "-y",
                "-ss",
                f"{ts:.3f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-vf",
                f"scale='min({max_width},iw)':-2",
                "-q:v",
                "3",
                str(frame_path),
            ]
        )
        if frame_path.exists():
            frames.append(
                KeyframeInfo(index=idx, timestamp_sec=ts, image_path=str(frame_path.resolve()))
            )
    return frames


def build_contact_sheet(
    video_path: str | Path,
    output_image: str | Path,
    timestamps: list[float] | None = None,
    cols: int = 3,
    tile_width: int = 360,
) -> Path:
    """Render a timestamped visual QA grid from a finished Short MP4."""
    probe = probe_media(video_path)
    duration = max(0.5, probe.duration_sec)
    if not timestamps:
        num_frames = 6
        timestamps = [
            round(min(duration - 0.1, max(0.1, duration * (i + 0.5) / num_frames)), 2)
            for i in range(num_frames)
        ]

    out_path = Path(output_image)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = out_path.parent / "_qa_frames_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    tiles: list[tuple[float, Image.Image]] = []
    try:
        for idx, ts in enumerate(timestamps):
            jpg = tmp_dir / f"qa_{idx:02d}.png"
            run_ffmpeg(
                [
                    "-y",
                    "-ss",
                    f"{ts:.3f}",
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale={tile_width}:-2",
                    str(jpg),
                ]
            )
            if jpg.exists():
                with Image.open(jpg) as im:
                    tiles.append((ts, im.convert("RGB")))

        if not tiles:
            raise MediaToolError(f"Could not extract any QA frames from {video_path}")

        tw, th = tiles[0][1].size
        rows = math.ceil(len(tiles) / cols)
        pad = 16
        sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * th + (rows + 1) * pad), (18, 18, 22))
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default()

        for i, (ts, img) in enumerate(tiles):
            r, c = divmod(i, cols)
            x = pad + c * (tw + pad)
            y = pad + r * (th + pad)
            sheet.paste(img, (x, y))
            label = f"t={ts:.2f}s"
            draw.rectangle([x + 8, y + 8, x + 98, y + 32], fill=(0, 0, 0))
            draw.text((x + 14, y + 14), label, fill=(255, 230, 0), font=font)

        sheet.save(out_path, format="PNG")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return out_path


def measure_live_motion_metrics(
    video_path: str | Path,
    sample_fps: float = 5.0,
    stage_top_ratio: float = 0.20,
    stage_bottom_ratio: float = 0.85,
    diff_threshold: float = 0.6,
) -> dict[str, float]:
    """Measure real frame-to-frame motion inside the video stage to catch accidental freezes/stutters."""
    import numpy as np

    probe = probe_media(video_path)
    if probe.duration_sec <= 0.2:
        return {"live_motion_pct": 0.0, "max_static_streak_sec": 0.0, "sampled_frames": 0}

    ffmpeg_bin = require_binary("ffmpeg")
    w, h = 160, 284
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vf",
        f"fps={sample_fps},scale={w}:{h}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        return {"live_motion_pct": 0.0, "max_static_streak_sec": probe.duration_sec, "sampled_frames": 0}

    frame_size = w * h
    n_frames = len(proc.stdout) // frame_size
    if n_frames < 2:
        return {"live_motion_pct": 100.0, "max_static_streak_sec": 0.0, "sampled_frames": n_frames}

    buf = np.frombuffer(proc.stdout[: n_frames * frame_size], dtype=np.uint8).reshape(n_frames, h, w)
    y0 = int(h * stage_top_ratio)
    y1 = int(h * stage_bottom_ratio)
    stage = buf[:, y0:y1, :].astype(np.float32)

    diffs = np.mean(np.abs(stage[1:] - stage[:-1]), axis=(1, 2))
    moving = diffs >= diff_threshold
    live_pct = round(float(np.mean(moving)) * 100.0, 2)

    max_static_frames = 0
    cur_static = 0
    for is_moving in moving:
        if is_moving:
            cur_static = 0
        else:
            cur_static += 1
            if cur_static > max_static_frames:
                max_static_frames = cur_static

    max_static_sec = round(max_static_frames / sample_fps, 2)
    return {
        "live_motion_pct": live_pct,
        "max_static_streak_sec": max_static_sec,
        "sampled_frames": float(n_frames),
    }

