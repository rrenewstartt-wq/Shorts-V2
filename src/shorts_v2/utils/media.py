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
    """Render a high-clarity timestamped visual QA grid from a finished Short MP4."""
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
                    f"scale={tile_width}:-2:flags=lanczos",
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
        pad = 20
        header_h = 28
        sheet = Image.new(
            "RGB",
            (cols * tw + (cols + 1) * pad, rows * (th + header_h) + (rows + 1) * pad),
            (18, 18, 24),
        )
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default()

        for i, (ts, img) in enumerate(tiles):
            r, c = divmod(i, cols)
            x = pad + c * (tw + pad)
            y = pad + r * (th + header_h + pad)
            label = f"#{i + 1}  {ts:05.2f}s"
            draw.text((x + 6, y + 6), label, fill=(195, 205, 225), font=font)
            sheet.paste(img, (x, y + header_h))

        sheet.save(out_path, format="PNG")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return out_path


def extract_hero_frame(
    video_path: str | Path,
    output_image: str | Path,
    timestamp_sec: float | None = None,
    width: int = 540,
    candidate_timestamps: list[float] | None = None,
) -> Path:
    """Extract a crisp, sharp full-detail frame (540x960) for multimodal typography & glitch inspection."""
    import numpy as np

    probe = probe_media(video_path)
    dur = max(0.5, probe.duration_sec)
    out_path = Path(output_image)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if timestamp_sec is not None:
        candidates = [timestamp_sec]
    elif candidate_timestamps:
        candidates = [
            round(min(dur - 0.3, max(0.5, float(t))), 2)
            for t in candidate_timestamps
        ]
    else:
        candidates = [
            round(min(dur - 0.3, max(0.7, dur * frac)), 2)
            for frac in (0.14, 0.22, 0.34, 0.48, 0.58, 0.67, 0.84)
        ]

    best_img: Image.Image | None = None
    best_sharp = -1.0
    tmp_path = out_path.with_suffix(".tmp.png")
    try:
        for ts in candidates:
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
                    f"scale={width}:-2:flags=lanczos",
                    str(tmp_path),
                ]
            )
            if tmp_path.exists():
                with Image.open(tmp_path) as im:
                    rgb = im.convert("RGB")
                    arr = np.asarray(rgb.convert("L"), dtype=np.float32)
                    # Center-subject gradient-energy sharpness inside the video stage
                    h, w = arr.shape
                    roi = arr[int(h * 0.30) : int(h * 0.68), int(w * 0.15) : int(w * 0.85)]
                    gx = np.diff(roi, axis=1)
                    gy = np.diff(roi, axis=0)
                    sharp = float(np.mean(gx ** 2) + np.mean(gy ** 2))
                    if sharp > best_sharp:
                        best_sharp = sharp
                        best_img = rgb.copy()
    finally:
        tmp_path.unlink(missing_ok=True)

    if best_img is not None:
        best_img.save(out_path, format="PNG")
    return out_path


def pick_sharp_beat_timestamps(
    video_path: str | Path,
    beat_ranges: list[tuple[float, float]],
    fractions: tuple[float, ...] = (0.20, 0.38, 0.54, 0.72),
) -> list[float]:
    """Select the sharpest (highest gradient-energy) timestamp within each beat window for honest QA sheets."""
    import numpy as np

    probe = probe_media(video_path)
    dur = max(0.4, probe.duration_sec)
    tmp_dir = Path(video_path).parent / "_sharp_pick_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    picked: list[float] = []
    try:
        for idx, (s, e) in enumerate(beat_ranges):
            span = max(0.2, e - s)
            best_ts = round(min(dur - 0.12, max(0.15, (s + e) / 2.0)), 2)
            best_sharp = -1.0
            for fi, frac in enumerate(fractions):
                ts = round(min(dur - 0.12, max(0.15, s + span * frac)), 2)
                tmp_png = tmp_dir / f"b{idx:02d}_{fi}.png"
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
                        "scale=240:-2",
                        str(tmp_png),
                    ]
                )
                if tmp_png.exists():
                    with Image.open(tmp_png) as im:
                        arr = np.asarray(im.convert("L"), dtype=np.float32)
                    h = arr.shape[0]
                    roi = arr[int(h * 0.22) : int(h * 0.68), :]
                    gx = np.diff(roi, axis=1)
                    gy = np.diff(roi, axis=0)
                    sharp = float(np.mean(gx ** 2) + np.mean(gy ** 2))
                    if sharp > best_sharp:
                        best_sharp = sharp
                        best_ts = ts
            picked.append(best_ts)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return picked


def measure_live_motion_metrics(
    video_path: str | Path,
    sample_fps: float = 5.0,
    stage_top_ratio: float = 0.19,
    stage_bottom_ratio: float = 0.72,
    diff_threshold: float = 0.20,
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

