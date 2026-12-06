"""Voice profile registration and reference audio validation/preprocessing for VoxCPM2."""

from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np

from shorts_v2.models import VoiceProfile
from shorts_v2.utils.media import probe_media, run_ffmpeg
from shorts_v2.voice.postprocess import trim_wav_silence_inplace


class VoiceProfileManager:
    """Manages normalized 48kHz Korean speaker reference profiles under `voices/<name>/`."""

    def __init__(self, voices_dir: Path) -> None:
        self.voices_dir = voices_dir
        self.voices_dir.mkdir(parents=True, exist_ok=True)

    def profile_dir(self, name: str) -> Path:
        return self.voices_dir / name

    def profile_json_path(self, name: str) -> Path:
        return self.profile_dir(name) / "profile.json"

    def list_profiles(self) -> list[VoiceProfile]:
        profiles: list[VoiceProfile] = []
        for path in sorted(self.voices_dir.glob("*/profile.json")):
            profiles.append(VoiceProfile.model_validate_json(path.read_text(encoding="utf-8")))
        return profiles

    def load(self, name: str) -> VoiceProfile:
        p = self.profile_json_path(name)
        if not p.exists():
            raise FileNotFoundError(
                f"Voice profile '{name}' not found at {p}. "
                f"Register your voice first via `shorts-v2 voice register --name {name} --audio my_voice.wav`."
            )
        return VoiceProfile.model_validate_json(p.read_text(encoding="utf-8"))

    def register(
        self,
        name: str,
        raw_audio_path: str | Path,
        cloning_mode: str = "reference_style",
        prompt_text: str | None = None,
        lora_weights_path: str | None = None,
        notes: str = "",
        target_sample_rate: int = 48000,
    ) -> tuple[VoiceProfile, list[str]]:
        """Convert any mic recording to clean 48kHz mono WAV, run quality checks, and save profile."""
        src = Path(raw_audio_path).resolve()
        if not src.exists():
            raise FileNotFoundError(f"Reference audio not found: {src}")

        if cloning_mode not in ("reference_style", "hifi_combined"):
            raise ValueError("cloning_mode must be 'reference_style' or 'hifi_combined'")
        if cloning_mode == "hifi_combined" and not (prompt_text and prompt_text.strip()):
            raise ValueError(
                "`hifi_combined` mode requires `prompt_text` (exact Korean transcript of the recording)."
            )

        pdir = self.profile_dir(name)
        pdir.mkdir(parents=True, exist_ok=True)
        clean_wav = pdir / "reference_48k.wav"

        # Clean studio prep: mono 48kHz, high-pass 75Hz rumble cut, broadcast loudness norm
        run_ffmpeg(
            [
                "-y",
                "-i",
                str(src),
                "-ac",
                "1",
                "-ar",
                str(target_sample_rate),
                "-af",
                "highpass=f=75,loudnorm=I=-16:TP=-1.5:LRA=9",
                "-c:a",
                "pcm_s16le",
                str(clean_wav),
            ]
        )
        trim_wav_silence_inplace(clean_wav, threshold_db=-32.0, pad_sec=0.08)

        warnings = self.inspect_audio_quality(clean_wav)
        probe = probe_media(clean_wav)

        profile = VoiceProfile(
            name=name,
            reference_wav_path=str(clean_wav.resolve()),
            cloning_mode=cloning_mode,  # type: ignore[arg-type]
            prompt_wav_path=str(clean_wav.resolve()) if cloning_mode == "hifi_combined" else None,
            prompt_text=prompt_text.strip() if prompt_text else None,
            lora_weights_path=str(Path(lora_weights_path).resolve()) if lora_weights_path else None,
            sample_rate=target_sample_rate,
            reference_duration_sec=probe.duration_sec,
            notes=notes,
        )
        self.profile_json_path(name).write_text(
            json.dumps(profile.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return profile, warnings

    @staticmethod
    def inspect_audio_quality(wav_path: str | Path) -> list[str]:
        """Validate duration, clipping, and loudness of a VoxCPM2 reference WAV."""
        warnings: list[str] = []
        path = Path(wav_path)
        with wave.open(str(path), "rb") as wf:
            sr = wf.getframerate()
            n_frames = wf.getnframes()
            channels = wf.getnchannels()
            raw = wf.readframes(n_frames)

        duration = n_frames / float(sr) if sr > 0 else 0.0
        if duration < 4.0:
            warnings.append(
                f"레퍼런스 음성이 너무 짧습니다 ({duration:.1f}초). VoxCPM2는 6~15초 분량의 깨끗한 한국어 발화를 권장합니다."
            )
        elif duration > 20.0:
            warnings.append(
                f"레퍼런스 음성이 다소 깁니다 ({duration:.1f}초). 6~15초의 핵심 구간만 자르면 복제 속도와 일관성이 더 좋아집니다."
            )
        if channels != 1:
            warnings.append(f"모노(1ch) 변환을 권장합니다 (현재 {channels}ch).")

        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.size > 0:
            rms = float(np.sqrt(np.mean(samples**2)))
            peak = float(np.max(np.abs(samples)))
            if rms < 0.02:
                warnings.append("녹음 볼륨이 너무 작습니다. 마이크 가까이에서 또렷하게 녹음해 주세요.")
            if peak >= 0.99:
                warnings.append("피크 클리핑(찢어짐)이 감지되었습니다. 녹음 게인을 조금 낮춰 주세요.")

        return warnings
