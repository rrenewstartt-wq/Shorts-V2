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

    filters = ["highpass=f=95" if presence_boost_db > 0 else "highpass=f=80"]
    if abs(pitch_ratio - 1.0) > 1e-3:
        sr_shifted = int(round(sample_rate * pitch_ratio))
        atempo_val = max(0.5, min(2.0, tempo_ratio / pitch_ratio))
        filters.extend([f"asetrate={sr_shifted}", f"aresample={sample_rate}", f"atempo={atempo_val:.4f}"])
    elif abs(tempo_ratio - 1.0) > 1e-3:
        filters.append(f"atempo={max(0.5, min(2.0, tempo_ratio)):.4f}")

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

    return probe_media(out).duration_sec
