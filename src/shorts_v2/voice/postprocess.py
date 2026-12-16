"""Audio post-processing for VoxCPM2 narration segments (NumPy silence trim + -14 LUFS mastering)."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

from shorts_v2.utils.media import probe_media, run_ffmpeg


def write_float_wav(path: Path, samples: np.ndarray, sample_rate: int) -> Path:
    """Save a 1-D float32 waveform [-1.0, 1.0] to 16-bit PCM WAV without extra dependencies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    arr = np.clip(arr, -1.0, 1.0)
    pcm = (arr * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())
    return path


def trim_wav_silence_inplace(
    wav_path: Path,
    threshold_db: float = -42.0,
    pad_sec: float = 0.05,
    min_keep_sec: float = 0.25,
) -> float:
    """Fast, deadlock-free leading/trailing silence trimmer operating on 16-bit mono PCM WAV."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())

    if sampwidth != 2 or sr <= 0 or not raw:
        return probe_media(wav_path).duration_sec

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        samples = samples.reshape(-1, n_channels).mean(axis=1)

    if samples.size == 0:
        return 0.0

    # Compute 10ms RMS windows for robust speech boundary detection
    hop = max(1, int(sr * 0.01))
    n_frames = max(1, samples.size // hop)
    framed = samples[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(framed**2, axis=1) + 1e-12)
    thresh = 10.0 ** (threshold_db / 20.0)
    active = np.where(rms >= thresh)[0]

    if active.size == 0:
        return samples.size / float(sr)

    pad_samples = int(sr * pad_sec)
    start = max(0, int(active[0]) * hop - pad_samples)
    end = min(samples.size, (int(active[-1]) + 1) * hop + pad_samples)
    if end - start < int(sr * min_keep_sec):
        return samples.size / float(sr)

    trimmed = samples[start:end]
    write_float_wav(wav_path, trimmed, sr)
    return trimmed.size / float(sr)


def detect_leading_breath_burst_sec(
    wav_path: Path,
    scan_window_sec: float = 0.90,
    min_valley_sec: float = 0.14,
    valley_db: float = -33.0,
    speech_db: float = -24.0,
) -> float:
    """Detect an isolated short leading breath/sigh/filler burst (e.g. 'あの'/chuckle) followed by a silence valley.

    Returns the recommended trim offset in seconds (`0.0` if no isolated pre-speech burst is found).
    """
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        total_frames = wf.getnframes()
        raw = wf.readframes(min(total_frames, int(sr * max(1.6, scan_window_sec + 0.8))))

    if sampwidth != 2 or sr <= 0 or not raw or total_frames < int(sr * 1.4):
        return 0.0

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        samples = samples.reshape(-1, n_channels).mean(axis=1)

    hop = max(1, int(sr * 0.02))  # 20ms frames
    n_frames = samples.size // hop
    if n_frames < 30:
        return 0.0

    framed = samples[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(framed**2, axis=1) + 1e-12)
    db = 20.0 * np.log10(np.maximum(rms, 1e-6))

    # Must start with a short burst in [0.00..0.42s] followed by a clear valley (>= min_valley_sec below valley_db)
    # and then sustained speech (>= speech_db for >= 5 frames).
    max_burst_end = min(n_frames - 10, int(0.42 / 0.02))
    min_valley_frames = max(4, int(round(min_valley_sec / 0.02)))
    max_scan_frame = min(n_frames - 6, int(scan_window_sec / 0.02))

    # Check whether there is energy in the first 0.28s
    if float(np.max(db[: min(14, n_frames)])) < valley_db + 4.0:
        return 0.0

    # Find first valley starting at or after frame 2 and before max_burst_end
    for v_start in range(2, max_burst_end + 1):
        if db[v_start] > valley_db:
            continue
        v_end = v_start
        while v_end < max_scan_frame and db[v_end] <= valley_db:
            v_end += 1
        valley_len = v_end - v_start
        if valley_len >= min_valley_frames and v_end < max_scan_frame:
            # Verify real sustained speech follows the valley
            after = db[v_end : min(n_frames, v_end + 12)]
            if after.size >= 5 and int(np.sum(after >= speech_db)) >= 4:
                # Trim cleanly right at end of valley (minus 1 frame = 20ms safety lead)
                trim_sec = max(0.0, (v_end - 1) * 0.02)
                if 0.16 <= trim_sec <= 0.78:
                    return round(trim_sec, 3)
    return 0.0


def trim_leading_breath_burst_inplace(wav_path: Path) -> tuple[float, float]:
    """Trim an isolated leading breath/filler burst if detected, applying a smooth 15ms fade-in.

    Returns `(trimmed_offset_sec, new_duration_sec)`.
    """
    offset = detect_leading_breath_burst_sec(wav_path)
    if offset <= 0.0:
        return 0.0, probe_media(wav_path).duration_sec

    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())

    if sampwidth != 2 or sr <= 0 or not raw:
        return 0.0, probe_media(wav_path).duration_sec

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        samples = samples.reshape(-1, n_channels).mean(axis=1)

    cut_idx = min(samples.size - int(sr * 0.5), int(round(offset * sr)))
    if cut_idx <= 0:
        return 0.0, samples.size / float(sr)

    trimmed = samples[cut_idx:].copy()
    fade_n = min(trimmed.size, int(sr * 0.015))
    if fade_n > 1:
        trimmed[:fade_n] *= np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
    write_float_wav(wav_path, trimmed, sr)
    return offset, round(trimmed.size / float(sr), 3)


def master_narration_wav(
    input_wav: str | Path,
    output_wav: str | Path,
    sample_rate: int = 48000,
    target_lufs: float = -14.0,
    trim_silence: bool = True,
    pitch_ratio: float = 1.0,
    presence_boost_db: float = 0.0,
    tempo_ratio: float = 1.0,
) -> float:
    """Enhance vocal clarity, optional comedic pitch/presence lift, normalize to Shorts loudness, trim dead air."""
    inp = Path(input_wav).resolve()
    out = Path(output_wav).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    # Hard anti-chipmunk tempo safety clamp
    safe_tempo = max(0.85, min(1.25, float(tempo_ratio)))
    filters = ["highpass=f=95" if presence_boost_db > 0 else "highpass=f=80"]
    if abs(pitch_ratio - 1.0) > 1e-3:
        sr_shifted = int(round(sample_rate * pitch_ratio))
        atempo_val = max(0.5, min(2.0, safe_tempo / pitch_ratio))
        filters.extend([f"asetrate={sr_shifted}", f"aresample={sample_rate}", f"atempo={atempo_val:.4f}"])
    elif abs(safe_tempo - 1.0) > 1e-3:
        filters.append(f"atempo={max(0.5, min(2.0, safe_tempo)):.4f}")

    if presence_boost_db > 0.1:
        filters.append(f"equalizer=f=3200:t=q:w=1.2:g={presence_boost_db:.1f}")
        filters.append(f"equalizer=f=6500:t=q:w=1.5:g={presence_boost_db * 0.6:.1f}")

    filters.extend(
        [
            "acompressor=threshold=-20dB:ratio=2.5:attack=10:release=120:makeup=2",
            f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=7",
        ]
    )
    run_ffmpeg(
        [
            "-y",
            "-i",
            str(inp),
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-af",
            ",".join(filters),
            "-c:a",
            "pcm_s16le",
            str(out),
        ]
    )
    if trim_silence:
        trim_wav_silence_inplace(out, threshold_db=-42.0, pad_sec=0.05)
        trim_leading_breath_burst_inplace(out)

    return probe_media(out).duration_sec
