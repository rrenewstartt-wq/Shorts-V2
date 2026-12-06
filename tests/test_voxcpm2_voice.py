"""Tests for VoxCPM2 voice profiles, official API kwarg rules, FastAPI microservice, and mastering."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from shorts_v2.config import AppConfig
from shorts_v2.models import VoiceProfile
from shorts_v2.utils.media import probe_media, run_ffmpeg
from shorts_v2.voice.engine import DryRunVoiceEngine, build_voxcpm2_generate_kwargs
from shorts_v2.voice.postprocess import master_narration_wav
from shorts_v2.voice.profiles import VoiceProfileManager
from shorts_v2.voice.server import create_voxcpm2_app


def _make_voice_sample(path: Path, duration: float = 8.0) -> Path:
    run_ffmpeg(
        [
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=210:sample_rate=44100:duration={duration}",
            "-c:a",
            "pcm_s16le",
            str(path),
        ]
    )
    return path


def test_voxcpm2_profile_register_normalizes_to_48k_mono(test_cfg: AppConfig, tmp_path: Path) -> None:
    raw_wav = _make_voice_sample(tmp_path / "raw_mic.wav", duration=8.0)
    mgr = VoiceProfileManager(test_cfg.voices_dir)

    profile, warnings = mgr.register(
        name="myvoice",
        raw_audio_path=raw_wav,
        cloning_mode="reference_style",
        notes="Test Korean voice",
    )
    assert profile.name == "myvoice"
    assert profile.sample_rate == 48000
    assert 6.0 <= profile.reference_duration_sec <= 9.0
    assert Path(profile.reference_wav_path).exists()
    assert len(mgr.list_profiles()) == 1
    assert isinstance(warnings, list)


def test_voxcpm2_generate_kwargs_respects_official_style_vs_hifi_rules() -> None:
    # 1) reference_style mode: isolated reference_wav_path + parentheses style control tag
    ref_profile = VoiceProfile(
        name="style",
        reference_wav_path="/tmp/ref.wav",
        cloning_mode="reference_style",
    )
    kw_style = build_voxcpm2_generate_kwargs(
        text="아니 이거 진짜 실화인가요?",
        profile=ref_profile,
        style_instruction="Speaking in Korean with sudden comedic surprise",
    )
    assert kw_style["reference_wav_path"] == "/tmp/ref.wav"
    assert kw_style["text"].startswith("(Speaking in Korean with sudden comedic surprise) ")
    assert "prompt_text" not in kw_style
    assert "prompt_wav_path" not in kw_style

    # 2) hifi_combined mode: reference_wav_path + prompt_wav_path + prompt_text, NO style parentheses!
    hifi_profile = VoiceProfile(
        name="hifi",
        reference_wav_path="/tmp/ref.wav",
        cloning_mode="hifi_combined",
        prompt_wav_path="/tmp/ref.wav",
        prompt_text="안녕하세요 오늘도 레전드 영상 가져왔습니다.",
    )
    kw_hifi = build_voxcpm2_generate_kwargs(
        text="바로 이 순간 터져버립니다!",
        profile=hifi_profile,
        style_instruction="Should be ignored in hifi_combined mode",
    )
    assert kw_hifi["text"] == "바로 이 순간 터져버립니다!"
    assert kw_hifi["prompt_wav_path"] == "/tmp/ref.wav"
    assert kw_hifi["prompt_text"] == "안녕하세요 오늘도 레전드 영상 가져왔습니다."
    assert kw_hifi["reference_wav_path"] == "/tmp/ref.wav"


def test_voxcpm2_hifi_requires_prompt_text(test_cfg: AppConfig, tmp_path: Path) -> None:
    raw_wav = _make_voice_sample(tmp_path / "mic.wav", duration=7.0)
    mgr = VoiceProfileManager(test_cfg.voices_dir)
    with pytest.raises(ValueError, match="prompt_text"):
        mgr.register(name="bad_hifi", raw_audio_path=raw_wav, cloning_mode="hifi_combined")


def test_voxcpm2_fastapi_server_contract(test_cfg: AppConfig, tmp_path: Path) -> None:
    class _DummyTtsModel:
        sample_rate = 48000

    class _FakeVoxCPM2:
        tts_model = _DummyTtsModel()

        def __init__(self) -> None:
            self.last_kwargs: dict = {}

        def generate(self, **kwargs):
            self.last_kwargs = kwargs
            return np.zeros(48000, dtype=np.float32)

    fake_model = _FakeVoxCPM2()
    test_cfg.voice.api_token = "secret-test-token"
    app = create_voxcpm2_app(cfg=test_cfg, synthesizer=fake_model)
    client = TestClient(app)

    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["loaded"] is True

    ref_wav = _make_voice_sample(tmp_path / "upload_ref.wav", duration=2.0)

    # Unauthorized request blocked
    unauth = client.post(
        "/v1/clone",
        data={"text": "테스트 대사"},
        files={"reference_audio": ("ref.wav", ref_wav.read_bytes(), "audio/wav")},
    )
    assert unauth.status_code == 401

    # Authorized request returns 48kHz WAV and forwards style control tag
    ok = client.post(
        "/v1/clone",
        headers={"Authorization": "Bearer secret-test-token"},
        data={
            "text": "예상 적중 0퍼센트입니다!",
            "cloning_mode": "reference_style",
            "style_instruction": "Speaking excitedly in Korean",
        },
        files={"reference_audio": ("ref.wav", ref_wav.read_bytes(), "audio/wav")},
    )
    assert ok.status_code == 200
    assert ok.headers["content-type"] == "audio/wav"
    assert ok.content[:4] == b"RIFF"
    assert fake_model.last_kwargs["text"] == "(Speaking excitedly in Korean) 예상 적중 0퍼센트입니다!"


def test_dry_run_engine_and_audio_mastering(tmp_path: Path) -> None:
    engine = DryRunVoiceEngine(sample_rate=48000)
    raw = engine.synthesize_line(
        text="처음 볼 땐 그냥 평범한 영상인 줄 알았는데 결말이 미쳤습니다!",
        output_wav=tmp_path / "raw.wav",
        profile=None,
    )
    master = tmp_path / "master.wav"
    dur = master_narration_wav(raw, master, sample_rate=48000, trim_silence=True)
    probe = probe_media(master)
    assert dur > 2.5
    assert probe.has_audio is True
    assert abs(probe.duration_sec - dur) < 0.1


def test_silence_trim_removes_leading_and_trailing_dead_air(tmp_path: Path) -> None:
    from shorts_v2.voice.postprocess import write_float_wav

    sr = 48000
    t = np.linspace(0.0, 1.0, sr, endpoint=False, dtype=np.float32)
    speech = 0.25 * np.sin(2.0 * np.pi * 240.0 * t)
    padded = np.concatenate([np.zeros(sr, dtype=np.float32), speech, np.zeros(sr, dtype=np.float32)])
    raw_wav = write_float_wav(tmp_path / "padded.wav", padded, sr)
    trimmed_wav = tmp_path / "trimmed.wav"

    dur = master_narration_wav(raw_wav, trimmed_wav, sample_rate=sr, trim_silence=True)
    assert 0.95 <= dur <= 1.35


def test_sanitize_korean_tts_text() -> None:
    from shorts_v2.voice.engine import sanitize_korean_tts_text

    assert (
        sanitize_korean_tts_text("창문 열었으면 바로 연차 각ㅋㅋ 여러분은 이 다리 건널 수 있나요?")
        == "창문 열었으면 바로 연차 각. 여러분은 이 다리 건널 수 있나요?"
    )
    assert (
        sanitize_korean_tts_text("결국 샤워실에 갇히자 나라 잃은 눈빛으로 째려봅니다ㅋㅋ")
        == "결국 샤워실에 갇히자 나라 잃은 눈빛으로 째려봅니다"
    )
    assert (
        sanitize_korean_tts_text("제발 창문 닫혀있어라;;")
        == "제발 창문 닫혀있어라"
    )
    assert (
        sanitize_korean_tts_text("더러운 흙탕물은 천국인데 따뜻한 샤워기 물은 지옥 취급하네요!")
        == "더러운 흙탕물은 천국인데 따뜻한 샤워기 물은 지옥 취급하네요!"
    )


