"""Pluggable VoxCPM2 voice cloning engines (local GPU/MPS/CPU, remote HTTP, pre-recorded, dry-run)."""

from __future__ import annotations

import json
import math
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from shorts_v2.config import AppConfig
from shorts_v2.models import EpisodePlan, VoiceManifest, VoiceProfile
from shorts_v2.utils.text import estimate_korean_speech_duration
from shorts_v2.voice.postprocess import master_narration_wav, write_float_wav
from shorts_v2.voice.profiles import VoiceProfileManager


import re


# Proven cross-lingual VoxCPM2 Japanese homograph / compound misread overrides.
# Viewer-facing `narration_text` keeps 100% natural standard Japanese kanji;
# this map applies strictly inside the TTS engine call so VoxCPM2 pronounces every word accurately.
JAPANESE_TTS_READING_OVERRIDES: tuple[tuple[str, str], ...] = (
    ("真冬", "まふゆ"),
    ("小型犬", "こがたけん"),
    ("水浴び", "みずあび"),
    ("真っ二つ", "まっぷたつ"),
    ("胸元", "むなもと"),
    ("防寒", "ぼうかん"),
    ("二往復", "におうふく"),
    ("露骨", "ろこつ"),
    ("怖くても", "こわくても"),
    ("最後は", "さいごわ"),
    ("証拠隠滅", "しょうこいんめつ"),
    ("両手バンザイ", "りょうてバンザイ"),
    ("大の字", "だいのじ"),
    ("少し整える", "すこしととのえる"),
    ("美容院代", "びよういんだい"),
    ("特等席", "とくとうせき"),
    ("傾ける", "かたむける"),
    ("一匹", "いっぴき"),
    ("八匹", "ハッピキ"),
    ("貸切", "かしきり"),
    ("別犬", "べつけん"),
    ("豹変", "ひょうへん"),
    ("二羽", "にわ"),
    ("三秒間", "さんびょうかん"),
    ("八秒間", "ハチびょうかん"),
    ("八秒", "ハチびょう"),
    ("一秒後", "イチびょうご"),
    ("三秒後", "サンびょうご"),
    ("五倍", "ごばい"),
    ("八倍", "ハチばい"),
    ("大暴走", "だいぼうそう"),
    ("下校", "げこう"),
    ("娘さん", "むすめさん"),
    ("鉄骨", "てっこつ"),
    ("ひとり占め", "ひとりじめ"),
    ("大噴射", "だいふんしゃ"),
)

_JP_KANA_DETECT_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")


def prepare_japanese_tts_text(text: str) -> str:
    """Convert known VoxCPM2 Japanese kanji homograph traps to unambiguous kana strictly for TTS synthesis."""
    s = (text or "").strip()
    if not s or not _JP_KANA_DETECT_RE.search(s):
        return s
    # Strip raw Japanese chat glyphs (`w`/`ｗ`) and brackets just in case
    s = re.sub(r"(?<![A-Za-z0-9])[wｗ]+(?![A-Za-z0-9])", "", s)
    s = re.sub(r"\[[^\]]+\]|【[^】]+】", "", s)
    # Remove quotation brackets that sometimes cause VoxCPM2 hesitation clicks at beat onset
    s = s.replace("「", "").replace("」", "")
    for src, reading in JAPANESE_TTS_READING_OVERRIDES:
        s = s.replace(src, reading)
    # Standalone 蝶 (not already 蝶々) -> ちょうちょう to prevent 地方(ちほう) misreads
    s = re.sub(r"蝶(?!々)", "ちょうちょう", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def sanitize_korean_tts_text(text: str) -> str:
    """Clean chat slang glyphs (ㅋㅋ, ㅎㅎ, ;;) and apply Japanese phonetic safety if Japanese kana is present."""
    s = (text or "").strip()
    # Mid-sentence slang -> clean period pause; trailing slang -> remove cleanly
    s = re.sub(r"[ㅋㅎㅠㅜ]+(?=\s+\S)", ". ", s)
    s = re.sub(r"[ㅋㅎㅠㅜ]+", "", s)
    s = re.sub(r";{2,}", "", s)
    s = re.sub(r"\s+([.!?])", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    if _JP_KANA_DETECT_RE.search(s):
        s = prepare_japanese_tts_text(s)
    return s


def build_voxcpm2_generate_kwargs(
    text: str,
    profile: VoiceProfile,
    style_instruction: str = "",
    cfg_value: float = 2.0,
    inference_timesteps: int = 10,
    denoise: bool = True,
    retry_badcase: bool = True,
) -> dict[str, Any]:
    """Build exact keyword args for `VoxCPM.generate()` respecting official VoxCPM2 constraints.

    Official VoxCPM 2.0 API rules:
    - `reference_style` mode: uses `reference_wav_path` (isolated reference channel) and prepends
      `(style_instruction) ` before text for emotion/pace control.
    - `hifi_combined` mode: passes `reference_wav_path` + `prompt_wav_path` + `prompt_text`.
      Style control parentheses tags MUST NOT be combined with `prompt_text`.
    """
    clean_text = sanitize_korean_tts_text(text)
    if not clean_text:
        raise ValueError("Cannot synthesize empty narration text.")

    kwargs: dict[str, Any] = {
        "reference_wav_path": profile.reference_wav_path,
        "cfg_value": float(cfg_value),
        "inference_timesteps": int(inference_timesteps),
        "denoise": bool(denoise),
        "retry_badcase": bool(retry_badcase),
    }

    if profile.cloning_mode == "hifi_combined":
        if not profile.prompt_wav_path or not profile.prompt_text:
            raise ValueError(
                "Profile uses `hifi_combined` cloning mode but `prompt_wav_path` or `prompt_text` is missing."
            )
        kwargs["text"] = clean_text
        kwargs["prompt_wav_path"] = profile.prompt_wav_path
        kwargs["prompt_text"] = profile.prompt_text
    else:
        clean_style = (style_instruction or "").strip().strip("()")
        kwargs["text"] = f"({clean_style}) {clean_text}" if clean_style else clean_text

    return kwargs


def load_voxcpm2_cpu_low_ram(hf_model_id: str = "openbmb/VoxCPM2") -> Any:
    """Zero-copy meta-device + assign=True loader for openbmb/VoxCPM2 on 8GB RAM CPU hosts (~9.8s, <6GB RSS)."""
    import gc
    import os

    import torch
    from huggingface_hub import snapshot_download
    from safetensors.torch import load_file
    from transformers import LlamaTokenizerFast
    from voxcpm.core import VoxCPM
    from voxcpm.model.voxcpm2 import AudioVAEV2, VoxCPM2Model, VoxCPMConfig

    local_dir = Path(hf_model_id) if os.path.isdir(hf_model_id) else Path(snapshot_download(repo_id=hf_model_id))
    config = VoxCPMConfig.model_validate_json((local_dir / "config.json").read_text(encoding="utf-8"))
    tokenizer = LlamaTokenizerFast.from_pretrained(str(local_dir))
    audio_vae_config = getattr(config, "audio_vae_config", None)

    with torch.device("meta"):
        audio_vae = AudioVAEV2(config=audio_vae_config) if audio_vae_config else AudioVAEV2()
        tts_model = VoxCPM2Model(config, tokenizer, audio_vae, lora_config=None, device="cpu")

    model_sd = load_file(str(local_dir / "model.safetensors"), device="cpu")
    vae_ckpt = torch.load(str(local_dir / "audiovae.pth"), map_location="cpu", weights_only=True)
    vae_sd = vae_ckpt.get("state_dict", vae_ckpt)
    for k, v in vae_sd.items():
        model_sd[f"audio_vae.{k}"] = v.to(torch.float32)
    del vae_ckpt, vae_sd

    tts_model.load_state_dict(model_sd, strict=False, assign=True)
    del model_sd
    gc.collect()

    # Re-materialize non-persistent rotary embeddings on CPU
    for mod in tts_model.modules():
        if hasattr(mod, "_set_cos_sin_cache"):
            for buf in mod._buffers.values():
                if buf is not None and buf.device.type == "meta":
                    if hasattr(mod, "dim") and hasattr(mod, "base"):
                        inv_freq = 1.0 / (
                            mod.base ** (torch.arange(0, mod.dim, 2, dtype=torch.float32) / mod.dim)
                        )
                        mod.register_buffer("inv_freq", inv_freq, persistent=False)
                    mod._set_cos_sin_cache(
                        getattr(mod, "max_seq_len_cached", 4096), device="cpu", dtype=torch.bfloat16
                    )
                    break

    tts_model.eval()
    wrapper = object.__new__(VoxCPM)
    wrapper.tts_model = tts_model
    wrapper.text_normalizer = None
    wrapper.denoiser = None
    return wrapper


class VoiceEngine(ABC):
    backend_name: str = "base"

    @abstractmethod
    def synthesize_line(
        self,
        text: str,
        output_wav: Path,
        profile: VoiceProfile | None,
        style_instruction: str = "",
        beat_index: int = 1,
    ) -> Path:
        """Synthesize a single Korean narration beat into `output_wav`."""


class VoxCPM2LocalEngine(VoiceEngine):
    """Runs OpenBMB's official `openbmb/VoxCPM2` Python package directly on CUDA / MPS / CPU."""

    backend_name = "voxcpm2_local"

    def __init__(self, cfg: AppConfig, lora_weights_path: str | None = None) -> None:
        self.cfg = cfg
        self.lora_weights_path = lora_weights_path
        self._model: Any = None
        self._prompt_caches: dict[str, Any] = {}

    def _ensure_model(self, profile: VoiceProfile | None) -> Any:
        if self._model is not None:
            return self._model
        try:
            import torch
            from voxcpm import VoxCPM  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Python package `voxcpm` is not installed in this environment.\n"
                "Option A (GPU PC / Mac Apple Silicon): `pip install '.[voxcpm]'` (or `pip install voxcpm soundfile`)\n"
                "Option B (Remote GPU / Colab): run `shorts-v2 voice serve` on your GPU host and set "
                "`VOXCPM2_BACKEND=voxcpm2_http` + `VOXCPM2_SERVER_URL=http://<gpu-host>:8765`\n"
                "Option C (Pipeline test without GPU): pass `--voice-backend dry_run`"
            ) from exc

        lora_path = self.lora_weights_path or (profile.lora_weights_path if profile else None)
        use_cpu_low_ram = (
            (self.cfg.voice.device == "cpu")
            or (
                self.cfg.voice.device == "auto"
                and not torch.cuda.is_available()
                and not getattr(torch.backends, "mps", None)
            )
            or (
                self.cfg.voice.device == "auto"
                and not torch.cuda.is_available()
                and not torch.backends.mps.is_available()
            )
        )
        if use_cpu_low_ram and not lora_path:
            self._model = load_voxcpm2_cpu_low_ram(self.cfg.voice.model_id)
            return self._model

        load_kwargs: dict[str, Any] = {
            "hf_model_id": self.cfg.voice.model_id,
            "load_denoiser": self.cfg.voice.denoise,
            "device": self.cfg.voice.device,
            "optimize": self.cfg.voice.optimize,
        }
        if lora_path:
            load_kwargs["lora_weights_path"] = lora_path

        self._model = VoxCPM.from_pretrained(**load_kwargs)
        return self._model

    def synthesize_line(
        self,
        text: str,
        output_wav: Path,
        profile: VoiceProfile | None,
        style_instruction: str = "",
        beat_index: int = 1,
    ) -> Path:
        if profile is None:
            raise ValueError(
                "VoxCPM2 voice cloning requires a registered VoiceProfile. "
                "Run `shorts-v2 voice register --name default --audio my_voice.wav` first."
            )
        model = self._ensure_model(profile)
        kwargs = build_voxcpm2_generate_kwargs(
            text=text,
            profile=profile,
            style_instruction=style_instruction,
            cfg_value=self.cfg.voice.cfg_value,
            inference_timesteps=self.cfg.voice.inference_timesteps,
            denoise=self.cfg.voice.denoise and (getattr(model, "denoiser", None) is not None),
            retry_badcase=self.cfg.voice.retry_badcase,
        )
        # Reuse encoded prompt cache across beats when tts_model exposes build_prompt_cache
        tts_model = getattr(model, "tts_model", None)
        if tts_model is not None and hasattr(tts_model, "build_prompt_cache"):
            cache_key = f"{profile.name}:{profile.cloning_mode}:{profile.reference_wav_path}"
            if cache_key not in self._prompt_caches:
                if profile.cloning_mode == "hifi_combined":
                    self._prompt_caches[cache_key] = tts_model.build_prompt_cache(
                        prompt_wav_path=profile.prompt_wav_path,
                        prompt_text=profile.prompt_text,
                    )
                else:
                    self._prompt_caches[cache_key] = tts_model.build_prompt_cache(
                        reference_wav_path=profile.reference_wav_path,
                    )
            gen_max_len = 85 if len(text) <= 180 else 2000
            wav_tensor, _, _ = next(
                tts_model._generate_with_prompt_cache(
                    target_text=kwargs["text"],
                    prompt_cache=self._prompt_caches[cache_key],
                    max_len=gen_max_len,
                    inference_timesteps=kwargs["inference_timesteps"],
                    cfg_value=kwargs["cfg_value"],
                    retry_badcase=kwargs["retry_badcase"],
                    streaming=False,
                )
            )
            wav = wav_tensor.squeeze(0).cpu().numpy()
        else:
            wav = model.generate(**kwargs)
        sr = int(getattr(tts_model, "sample_rate", self.cfg.voice.sample_rate))
        return write_float_wav(output_wav, wav, sr)


class VoxCPM2HttpEngine(VoiceEngine):
    """Calls a remote VoxCPM2 FastAPI server (`shorts-v2 voice serve`) running on a GPU machine or Colab."""

    backend_name = "voxcpm2_http"

    def __init__(self, cfg: AppConfig, timeout_sec: float = 180.0) -> None:
        self.cfg = cfg
        self.timeout_sec = timeout_sec

    def synthesize_line(
        self,
        text: str,
        output_wav: Path,
        profile: VoiceProfile | None,
        style_instruction: str = "",
        beat_index: int = 1,
    ) -> Path:
        if profile is None:
            raise ValueError("`voxcpm2_http` backend requires a registered VoiceProfile.")
        ref_path = Path(profile.reference_wav_path)
        if not ref_path.exists():
            raise FileNotFoundError(f"Profile reference audio missing: {ref_path}")

        endpoint = self.cfg.voice.server_url.rstrip("/") + "/v1/clone"
        headers: dict[str, str] = {}
        if self.cfg.voice.api_token:
            headers["Authorization"] = f"Bearer {self.cfg.voice.api_token}"

        data: dict[str, Any] = {
            "text": text.strip(),
            "cloning_mode": profile.cloning_mode,
            "style_instruction": "" if profile.cloning_mode == "hifi_combined" else style_instruction,
            "prompt_text": profile.prompt_text or "",
            "cfg_value": str(self.cfg.voice.cfg_value),
            "inference_timesteps": str(self.cfg.voice.inference_timesteps),
            "denoise": "true" if self.cfg.voice.denoise else "false",
        }

        with ref_path.open("rb") as ref_fh:
            files = {"reference_audio": (ref_path.name, ref_fh, "audio/wav")}
            resp = httpx.post(
                endpoint,
                data=data,
                files=files,
                headers=headers,
                timeout=self.timeout_sec,
            )
        resp.raise_for_status()
        output_wav.parent.mkdir(parents=True, exist_ok=True)
        output_wav.write_bytes(resp.content)
        return output_wav


class PreRecordedVoiceEngine(VoiceEngine):
    """Imports user-recorded or externally generated `beat_01.wav`, `beat_02.wav` files."""

    backend_name = "pre_recorded"

    def __init__(self, recordings_dir: Path) -> None:
        self.recordings_dir = recordings_dir

    def synthesize_line(
        self,
        text: str,
        output_wav: Path,
        profile: VoiceProfile | None,
        style_instruction: str = "",
        beat_index: int = 1,
    ) -> Path:
        for candidate_name in (f"beat_{beat_index:02d}.wav", f"{beat_index:02d}.wav", f"{beat_index}.wav"):
            src = self.recordings_dir / candidate_name
            if src.exists():
                output_wav.parent.mkdir(parents=True, exist_ok=True)
                output_wav.write_bytes(src.read_bytes())
                return output_wav
        raise FileNotFoundError(
            f"Pre-recorded beat audio not found for beat #{beat_index} inside {self.recordings_dir}. "
            f"Expected `beat_{beat_index:02d}.wav`."
        )


class DryRunVoiceEngine(VoiceEngine):
    """Offline CPU-only timing preview voice generator (zero GPU needed for E2E pipeline tests)."""

    backend_name = "dry_run"

    def __init__(self, sample_rate: int = 48000) -> None:
        self.sample_rate = sample_rate

    def synthesize_line(
        self,
        text: str,
        output_wav: Path,
        profile: VoiceProfile | None,
        style_instruction: str = "",
        beat_index: int = 1,
    ) -> Path:
        dur = estimate_korean_speech_duration(text)
        sr = self.sample_rate
        n = max(int(sr * dur), int(sr * 0.5))
        t = np.linspace(0.0, n / sr, n, endpoint=False, dtype=np.float32)

        # Gentle syllable-paced warm vocal-range harmonic pulse (distinct pitch per beat)
        base_f0 = 165.0 + (beat_index % 4) * 18.0
        syllable_mod = 0.55 + 0.45 * np.sin(2.0 * math.pi * 4.5 * t)
        envelope = np.minimum(1.0, t / 0.04) * np.minimum(1.0, (dur - t) / 0.06)
        envelope = np.clip(envelope, 0.0, 1.0)
        wave_arr = (
            0.16 * np.sin(2.0 * math.pi * base_f0 * t)
            + 0.08 * np.sin(2.0 * math.pi * base_f0 * 2.0 * t)
            + 0.04 * np.sin(2.0 * math.pi * base_f0 * 3.0 * t)
        ) * syllable_mod * envelope
        return write_float_wav(output_wav, wave_arr, sr)


def create_voice_engine(
    cfg: AppConfig,
    backend_override: str | None = None,
    recordings_dir: Path | None = None,
) -> VoiceEngine:
    backend = backend_override or cfg.voice.backend
    if backend == "voxcpm2_local":
        return VoxCPM2LocalEngine(cfg)
    if backend == "voxcpm2_http":
        return VoxCPM2HttpEngine(cfg)
    if backend == "pre_recorded":
        if recordings_dir is None:
            raise ValueError("`pre_recorded` backend requires `recordings_dir`.")
        return PreRecordedVoiceEngine(recordings_dir)
    if backend == "dry_run":
        return DryRunVoiceEngine(sample_rate=cfg.voice.sample_rate)
    raise ValueError(f"Unsupported voice backend: {backend}")


def synthesize_episode_narration(
    plan: EpisodePlan,
    episode_dir: Path,
    cfg: AppConfig,
    backend_override: str | None = None,
    profile_name: str | None = None,
    recordings_dir: Path | None = None,
) -> VoiceManifest:
    """Synthesize & master all narration beats for an EpisodePlan, updating beat durations in-place."""
    backend = backend_override or cfg.voice.backend
    prof_name = profile_name or cfg.voice.profile_name
    engine = create_voice_engine(cfg, backend_override=backend, recordings_dir=recordings_dir)

    profile: VoiceProfile | None = None
    if backend in ("voxcpm2_local", "voxcpm2_http"):
        manager = VoiceProfileManager(cfg.voices_dir)
        profile = manager.load(prof_name)

    audio_dir = episode_dir / "audio"
    raw_dir = audio_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    segments: list[dict[str, Any]] = []
    total_narration = 0.0

    for beat in plan.beats:
        if not beat.narration_text.strip():
            beat.audio_path = None
            beat.audio_duration_sec = 0.0
            continue

        style = beat.voice_style or cfg.voice.role_style_prompts.get(
            beat.role.value,
            cfg.voice.role_style_prompts.get("narrator", ""),
        )
        raw_wav = raw_dir / f"beat_{beat.index:02d}_raw.wav"
        master_wav = audio_dir / f"beat_{beat.index:02d}.wav"

        spoken_input = (beat.tts_reading_override or "").strip() or beat.narration_text
        engine.synthesize_line(
            text=spoken_input,
            output_wav=raw_wav,
            profile=profile,
            style_instruction=style,
            beat_index=beat.index,
        )
        dur = master_narration_wav(
            input_wav=raw_wav,
            output_wav=master_wav,
            sample_rate=cfg.voice.sample_rate,
            target_lufs=cfg.voice.target_lufs,
            trim_silence=(backend != "dry_run"),
        )
        beat.audio_path = str(master_wav.resolve())
        beat.audio_duration_sec = round(dur, 3)
        total_narration += dur
        segments.append(
            {
                "beat_index": beat.index,
                "role": beat.role.value,
                "style": style,
                "text": beat.narration_text,
                "tts_input_text": spoken_input,
                "wav_path": beat.audio_path,
                "duration_sec": beat.audio_duration_sec,
            }
        )

    manifest = VoiceManifest(
        episode_id=plan.episode_id,
        backend=engine.backend_name,
        profile_name=prof_name,
        cloning_mode=profile.cloning_mode if profile else "dry_run",
        sample_rate=cfg.voice.sample_rate,
        total_narration_sec=round(total_narration, 3),
        segments=segments,
    )
    (episode_dir / "voice_manifest.json").write_text(
        json.dumps(manifest.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (episode_dir / "episode.json").write_text(
        plan.model_dump_json(indent=2), encoding="utf-8"
    )
    return manifest
