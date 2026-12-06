"""Procedural 100% copyright-free comedy SFX synthesizer (48kHz WAV)."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from shorts_v2.models import SfxCue
from shorts_v2.voice.postprocess import write_float_wav


def synthesize_sfx(cue: SfxCue, output_wav: Path, sample_rate: int = 48000) -> Path | None:
    """Generate clean royalty-free comedy sound effects purely in numpy (zero external copyright risk)."""
    if cue == SfxCue.NONE:
        return None

    sr = sample_rate
    if cue == SfxCue.POP:
        dur = 0.14
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
        freq = 320.0 + 950.0 * np.exp(-t * 28.0)
        phase = 2.0 * math.pi * np.cumsum(freq) / sr
        env = np.exp(-t * 24.0) * np.minimum(1.0, t / 0.004)
        samples = 0.65 * np.sin(phase) * env
    elif cue == SfxCue.WHOOSH:
        dur = 0.28
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        rng = np.random.default_rng(42)
        noise = rng.standard_normal(n).astype(np.float32)
        # Smooth moving average to create airy swoosh
        kernel = np.ones(18, dtype=np.float32) / 18.0
        filtered = np.convolve(noise, kernel, mode="same")
        env = np.sin(math.pi * t / dur) ** 1.6
        tone = 0.18 * np.sin(2.0 * math.pi * (180.0 + 420.0 * (t / dur)) * t)
        samples = (0.55 * filtered + tone) * env
    elif cue == SfxCue.FREEZE_STOP:
        # Classic comedy vinyl-stop downward pitch dive
        dur = 0.32
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
        freq = 920.0 * np.exp(-t * 9.5) + 75.0
        phase = 2.0 * math.pi * np.cumsum(freq) / sr
        env = np.minimum(1.0, t / 0.008) * np.exp(-t * 6.0)
        samples = (0.5 * np.sin(phase) + 0.22 * np.sin(2.0 * phase)) * env
    elif cue == SfxCue.PUNCHLINE_HIT:
        # Crisp comedic bass thump + bright harmonic accent
        dur = 0.36
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
        sub_f = 135.0 * np.exp(-t * 8.0) + 46.0
        sub_phase = 2.0 * math.pi * np.cumsum(sub_f) / sr
        sub = 0.65 * np.sin(sub_phase) * np.exp(-t * 7.5)
        chime = 0.20 * np.sin(2.0 * math.pi * 880.0 * t) * np.exp(-t * 14.0)
        samples = (sub + chime) * np.minimum(1.0, t / 0.005)
    else:
        return None

    return write_float_wav(output_wav, np.clip(samples, -0.95, 0.95), sr)
