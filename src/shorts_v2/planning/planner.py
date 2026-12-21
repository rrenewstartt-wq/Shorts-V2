"""Episode planner supporting multimodal OpenAI-compatible Vision LLMs and offline template planning."""

from __future__ import annotations

import base64
import json
import os
import re
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from PIL import Image

from shorts_v2.config import AppConfig
from shorts_v2.models import (
    Beat,
    BeatPhase,
    BlurZone,
    CreditInfo,
    EffectType,
    EpisodePlan,
    KeyframeInfo,
    RedditCandidate,
    SfxCue,
    SpeakerRole,
    TopBanner,
    VisualEffect,
    YouTubeMetadata,
)
from shorts_v2.planning.prompts import (
    DIRECTOR_SYSTEM_PROMPT,
    build_director_user_prompt,
    get_director_system_prompt,
)
from shorts_v2.utils.media import extract_keyframes, probe_media

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
OPENROUTER_OPENAI_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "google/gemma-4-31b-it:free"
DEFAULT_OLLAMA_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_OLLAMA_MODEL = "gemma3:4b"


def is_local_ollama_url(base_url: str) -> bool:
    """Return True when `base_url` points to a local Ollama OpenAI-compatible server."""
    raw = (base_url or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1", "0.0.0.0"} or parsed.port == 11434


def unload_local_ollama_model(base_url: str, model_name: str) -> None:
    """Best-effort unload of a local Ollama model so VoxCPM2 / Whisper get full runner RAM."""
    if not is_local_ollama_url(base_url) or not model_name.strip():
        return
    parsed = urlparse(base_url)
    origin = f"{parsed.scheme or 'http'}://{parsed.netloc}"
    try:
        httpx.post(
            f"{origin}/api/generate",
            json={"model": model_name, "keep_alive": 0},
            timeout=15.0,
        )
    except Exception:
        pass


def resolve_llm_connection(cfg: AppConfig) -> tuple[str, str, str]:
    """Resolve `(api_key, base_url, model)` supporting local Ollama, OpenRouter, Gemini, and OpenAI."""
    api_key = os.getenv("LLM_API_KEY", "").strip() or os.getenv("GEMINI_API_KEY", "").strip()
    env_base = os.getenv("LLM_BASE_URL", "").strip()
    env_model = os.getenv("LLM_MODEL", "").strip()

    if env_base:
        if is_local_ollama_url(env_base):
            return (api_key or "ollama"), env_base.rstrip("/"), (env_model or DEFAULT_OLLAMA_MODEL)
        return api_key, env_base.rstrip("/"), (env_model or cfg.planning.model)

    if api_key.startswith("sk-or-"):
        return api_key, OPENROUTER_OPENAI_BASE_URL, (env_model or DEFAULT_OPENROUTER_MODEL)

    is_gemini_key = api_key.startswith(("AIza", "AQ.")) or (
        bool(os.getenv("GEMINI_API_KEY", "").strip()) and not os.getenv("LLM_API_KEY", "").strip()
    )
    if is_gemini_key:
        return api_key, GEMINI_OPENAI_BASE_URL, (env_model or DEFAULT_GEMINI_MODEL)

    return api_key, cfg.planning.base_url.rstrip("/"), (env_model or cfg.planning.model)


def _sample_keyframes(keyframes: list[KeyframeInfo], max_count: int) -> list[KeyframeInfo]:
    if len(keyframes) <= max_count or max_count <= 0:
        return keyframes
    if max_count == 1:
        return [keyframes[0]]
    idxs = [round(i * (len(keyframes) - 1) / (max_count - 1)) for i in range(max_count)]
    picked: list[KeyframeInfo] = []
    seen: set[int] = set()
    for idx in idxs:
        if idx not in seen:
            seen.add(idx)
            picked.append(keyframes[idx])
    return picked


def _encode_image_data_url(path: str | Path, max_dim: int = 0) -> str:
    p = Path(path)
    if max_dim > 0:
        try:
            with Image.open(p) as im:
                im = im.convert("RGB")
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                buf = BytesIO()
                im.save(buf, format="JPEG", quality=78, optimize=True)
                b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                return f"data:image/jpeg;base64,{b64}"
        except Exception:
            pass
    raw = p.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    ext = p.suffix.lower()
    mime = "image/png" if ext == ".png" else "image/jpeg"
    return f"data:{mime};base64,{b64}"


def _stitch_keyframes_grid_data_url(
    keyframes: list[KeyframeInfo],
    tile_w: int = 320,
    tile_h: int = 240,
) -> str:
    """Stitch up to 4 keyframes into one 2x2 JPEG contact sheet (4x faster vision prefill on CPU Ollama)."""
    from PIL import ImageDraw

    picked = _sample_keyframes(keyframes, 4)
    canvas = Image.new("RGB", (tile_w * 2, tile_h * 2), (16, 16, 20))
    draw = ImageDraw.Draw(canvas)
    for slot, kf in enumerate(picked[:4]):
        col = slot % 2
        row = slot // 2
        ox, oy = col * tile_w, row * tile_h
        try:
            with Image.open(kf.image_path) as im:
                im = im.convert("RGB")
                im.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
                px = ox + (tile_w - im.width) // 2
                py = oy + (tile_h - im.height) // 2
                canvas.paste(im, (px, py))
        except Exception:
            pass
        draw.rectangle([ox + 4, oy + 4, ox + 108, oy + 24], fill=(0, 0, 0))
        draw.text((ox + 8, oy + 7), f"#{slot + 1} t={kf.timestamp_sec:.1f}s", fill=(255, 230, 0))
    buf = BytesIO()
    canvas.save(buf, format="JPEG", quality=78, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"<\|channel>thought.*?<channel\|>", "", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.DOTALL).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not match:
        raise json.JSONDecodeError("No JSON object found in LLM output", cleaned, 0)
    parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise json.JSONDecodeError("Top-level JSON value must be an object", cleaned, 0)
    return parsed


def _format_credit(candidate: RedditCandidate, cfg: AppConfig | None = None) -> CreditInfo:
    author = (candidate.author or "original_creator").lstrip("u/")
    platform = candidate.platform or "Reddit"
    is_jp = bool(cfg and (cfg.planning.default_language or "ko").strip().lower().startswith("ja"))
    if cfg is not None:
        display = "出典：海外SNS" if is_jp else "출처: 해외 커뮤니티"
    elif platform.lower() == "reddit":
        display = f"Source: Reddit u/{author} (r/{candidate.subreddit})"
    else:
        display = f"Source: {platform} @{author}"
    return CreditInfo(
        platform=platform,
        creator_handle=f"u/{author}" if platform.lower() == "reddit" else f"@{author}",
        source_url=candidate.permalink or candidate.url,
        display_text=display,
    )


def _append_attribution_footer(description: str, credit: CreditInfo, cfg: AppConfig) -> str:
    is_jp = (cfg.planning.default_language or "ko").strip().lower().startswith("ja")
    if is_jp:
        if "権利・削除のお問い合わせ" in description or "Credit:" in description:
            return description
        footer = (
            f"\n\nCredit: 海外SNS / 権利・削除のお問い合わせ: {cfg.channel.takedown_email}"
        )
        return description.strip() + footer

    footer = (
        f"\n\n---\n"
        f"[출처 / Credit]\n"
        f"{credit.display_text}\n"
        f"{credit.source_url}\n\n"
        f"[안내]\n"
        f"본 영상은 해외 화제 클립에 {cfg.channel.name}만의 독창적인 한국어 스토리텔링 해설, "
        f"코미디 각색 및 시각 연출을 더해 새롭게 재창작한 리뷰·해설 쇼츠입니다.\n"
        f"저작권/삭제 문의: {cfg.channel.takedown_email}"
    )
    if "[출처 / Credit]" in description or "[출처 및 저작권 안내]" in description:
        return description
    return description.strip() + footer


def _sanitize_slug(raw_slug: str, fallback: str = "viral_moment") -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", (raw_slug or "").lower()).strip("_")
    parts = [p for p in cleaned.split("_") if p][:3]
    return "_".join(parts) if parts else fallback


class EpisodePlanner:
    """Transforms a sourced clip into a YPP-safe, @해치웠나/ハニ笑-style structured EpisodePlan."""

    def __init__(self, cfg: AppConfig, timeout_sec: float = 120.0) -> None:
        self.cfg = cfg
        self.timeout_sec = timeout_sec
        self.last_suggested_slug: str = ""

    def create_plan(
        self,
        candidate: RedditCandidate,
        episode_dir: Path,
        mode: str = "auto",
        feedback: str = "",
        episode_id_override: str | None = None,
    ) -> EpisodePlan:
        """Build an EpisodePlan using multimodal LLM when available, or rich template fallback."""
        if not candidate.local_video_path:
            raise ValueError("Candidate must have `local_video_path` populated before planning.")

        probe = probe_media(candidate.local_video_path)
        keyframes = extract_keyframes(
            candidate.local_video_path,
            out_dir=episode_dir / "keyframes",
            count=self.cfg.planning.keyframes_count,
        )

        api_key, _, _ = resolve_llm_connection(self.cfg)
        use_llm = mode == "llm" or (mode == "auto" and bool(api_key))

        if use_llm:
            if not api_key:
                raise RuntimeError(
                    "LLM planning requested (`mode=llm`) but LLM_API_KEY / GEMINI_API_KEY is not set."
                )
            plan = self._plan_with_llm(
                candidate,
                probe.duration_sec,
                keyframes,
                api_key,
                feedback=feedback,
                episode_id_override=episode_id_override,
            )
        else:
            plan = self._plan_offline_template(candidate, probe.duration_sec)
            if episode_id_override:
                plan.episode_id = episode_id_override

        self._normalize_plan_timestamps(plan, probe.duration_sec)
        (episode_dir / "episode.json").write_text(
            plan.model_dump_json(indent=2), encoding="utf-8"
        )
        return plan

    def _chat_completion_json(
        self,
        *,
        api_key: str,
        base_url: str,
        model_name: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.5,
    ) -> dict[str, Any]:
        """Call OpenAI-compatible Vision chat endpoint with local-Ollama CPU optimizations & JSON retry."""
        local_ollama = is_local_ollama_url(base_url)
        timeout = max(self.timeout_sec, 360.0) if local_ollama else self.timeout_sec
        endpoint = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key or 'ollama'}",
            "Content-Type": "application/json",
        }
        base_payload: dict[str, Any] = {
            "model": model_name,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": messages,
        }
        if local_ollama and any(tok in model_name.lower() for tok in ("gemma4", "qwen3", "deepseek")):
            base_payload["reasoning_effort"] = "none"

        last_err: Exception | None = None
        for attempt in range(2):
            payload = dict(base_payload)
            if attempt == 1:
                payload["temperature"] = min(0.25, temperature)
                payload["messages"] = list(messages) + [
                    {
                        "role": "user",
                        "content": "Return ONLY a single valid JSON object matching the exact requested schema. No markdown fences or extra text.",
                    }
                ]
            resp = httpx.post(endpoint, json=payload, headers=headers, timeout=timeout)
            resp.raise_for_status()
            raw_text = resp.json()["choices"][0]["message"]["content"]
            try:
                return _extract_json_block(raw_text)
            except Exception as exc:
                last_err = exc
        assert last_err is not None
        raise last_err

    @staticmethod
    def _coerce_phase(raw_val: Any, idx: int) -> str:
        val = str(raw_val or "").strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "hook": "hook",
            "intro": "hook",
            "opening": "hook",
            "buildup": "buildup",
            "build_up": "buildup",
            "setup": "buildup",
            "development": "buildup",
            "climax": "climax",
            "punchline": "climax",
            "reveal": "climax",
            "twist": "climax",
            "payoff": "climax",
            "reaction": "reaction",
            "takeaway": "takeaway",
            "outro": "takeaway",
            "ending": "takeaway",
            "cta": "takeaway",
        }
        if val in aliases:
            return aliases[val]
        defaults = ["hook", "buildup", "climax", "takeaway"]
        return defaults[min(max(idx - 1, 0), len(defaults) - 1)]

    @staticmethod
    def _coerce_role(raw_val: Any, idx: int) -> str:
        val = str(raw_val or "").strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "narrator": "narrator",
            "narration": "narrator",
            "host": "narrator",
            "dialogue": "dialogue",
            "inner_thought": "inner_thought",
            "thought": "inner_thought",
            "monologue": "inner_thought",
            "punchline": "punchline",
            "climax": "punchline",
            "cta": "cta",
            "ending": "cta",
            "outro": "cta",
        }
        if val in aliases:
            return aliases[val]
        defaults = ["narrator", "inner_thought", "punchline", "cta"]
        return defaults[min(max(idx - 1, 0), len(defaults) - 1)]

    @staticmethod
    def _coerce_sfx(raw_val: Any) -> str:
        val = str(raw_val or "").strip().lower().replace("-", "_").replace(" ", "_")
        valid = {"none", "pop", "whoosh", "freeze_stop", "punchline_hit"}
        if val in valid:
            return val
        if "whoosh" in val or "swoosh" in val:
            return "whoosh"
        if "freeze" in val or "stop" in val or "record" in val:
            return "freeze_stop"
        if "hit" in val or "boom" in val or "punch" in val or "slam" in val or "crash" in val:
            return "punchline_hit"
        if "pop" in val or "ding" in val or "boing" in val:
            return "pop"
        return "none"

    @staticmethod
    def _coerce_effect_type(raw_val: Any) -> str | None:
        val = str(raw_val or "").strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "zoom_in": "zoom_in",
            "zoom": "zoom_in",
            "punch_zoom": "zoom_in",
            "freeze_frame": "freeze_frame",
            "freeze": "freeze_frame",
            "callout_arrow": "callout_arrow",
            "arrow": "callout_arrow",
            "callout_circle": "callout_circle",
            "circle": "callout_circle",
            "thought_bubble": "thought_bubble",
            "bubble": "thought_bubble",
            "reaction_badge": "reaction_badge",
            "badge": "reaction_badge",
            "stamp": "reaction_badge",
        }
        return aliases.get(val)

    @staticmethod
    def _sanitize_narration_text(text: str, is_jp: bool) -> str:
        s = (text or "").strip()
        s = re.sub(r"\[[^\]]*\]", "", s)
        s = re.sub(r"https?://\S+", "", s)
        s = re.sub(r"[ㅋㅎ]+", "", s)
        s = s.replace(";;", "").replace(";", "")
        if is_jp:
            s = re.sub(r"[가-힣ㄱ-ㅎㅏ-ㅣ]+", "", s)
            s = re.sub(r"(?:^|(?<=[\s、。！？]))[wWｗＷ]+(?=$|[\s、。！？])", "", s)
            s = s.replace("草", "")
        s = re.sub(r"\s{2,}", " ", s).strip()
        return s

    def _plan_with_llm(
        self,
        candidate: RedditCandidate,
        duration_sec: float,
        keyframes: list[KeyframeInfo],
        api_key: str,
        feedback: str = "",
        episode_id_override: str | None = None,
    ) -> EpisodePlan:
        _, base_url, model_name = resolve_llm_connection(self.cfg)
        local_ollama = is_local_ollama_url(base_url)
        used_kfs = _sample_keyframes(keyframes, 4) if local_ollama else keyframes

        system_prompt = get_director_system_prompt(self.cfg)
        user_prompt = build_director_user_prompt(
            candidate, duration_sec, used_kfs, self.cfg, feedback=feedback
        )
        content: list[dict[str, Any]] = [{"type": "text", "text": user_prompt}]
        if local_ollama and used_kfs:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": _stitch_keyframes_grid_data_url(used_kfs, tile_w=320, tile_h=240),
                        "detail": "low",
                    },
                }
            )
        else:
            for kf in used_kfs:
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": _encode_image_data_url(kf.image_path),
                            "detail": "low",
                        },
                    }
                )

        data = self._chat_completion_json(
            api_key=api_key,
            base_url=base_url,
            model_name=model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": content},
            ],
            temperature=0.65,
        )
        self.last_suggested_slug = _sanitize_slug(str(data.get("slug", "")))

        credit = _format_credit(candidate, self.cfg)
        is_jp = (self.cfg.planning.default_language or "ko").strip().lower().startswith("ja")
        top_raw = data.get("top_banner") if isinstance(data.get("top_banner"), dict) else {}
        top_banner = TopBanner(
            line1=str(
                top_raw.get("line1") or ("最後まで見たら爆笑確定" if is_jp else "끝까지 보면 절대 못 참는")
            ).strip(),
            line2=str(
                top_raw.get("line2") or ("1秒後の予想外すぎるオチ" if is_jp else "해외 레전드 반전 상황")
            ).strip(),
            line1_color=self.cfg.render.top_line1_color,
            line2_color=self.cfg.render.top_line2_color,
        )

        blur_zones: list[BlurZone] = []
        for z in data.get("blur_zones") or []:
            if not isinstance(z, dict):
                continue
            try:
                blur_zones.append(BlurZone.model_validate(z))
            except Exception:
                continue

        raw_beats = [b for b in (data.get("beats") or []) if isinstance(b, dict)]
        if not raw_beats:
            raise ValueError("LLM response contained zero valid beats.")
        seg_len = max(0.5, duration_sec / max(1, len(raw_beats)))

        beats: list[Beat] = []
        for idx, raw_beat in enumerate(raw_beats, start=1):
            rb = dict(raw_beat)
            rb["index"] = idx
            rb["phase"] = self._coerce_phase(rb.get("phase"), idx)
            role_val = self._coerce_role(rb.get("role"), idx)
            rb["role"] = role_val
            rb["sfx"] = self._coerce_sfx(rb.get("sfx"))
            if not rb.get("voice_style"):
                rb["voice_style"] = self.cfg.voice.role_style_prompts.get(
                    role_val,
                    self.cfg.voice.role_style_prompts["narrator"],
                )
            default_start = round((idx - 1) * seg_len, 2)
            default_end = round(min(duration_sec, idx * seg_len), 2)
            try:
                s_start = float(rb.get("source_start", default_start))
            except (TypeError, ValueError):
                s_start = default_start
            try:
                s_end = float(rb.get("source_end", default_end))
            except (TypeError, ValueError):
                s_end = default_end
            if s_end <= s_start + 0.15:
                s_start, s_end = default_start, max(default_start + 0.4, default_end)
            rb["source_start"] = max(0.0, s_start)
            rb["source_end"] = max(rb["source_start"] + 0.2, s_end)
            try:
                rb["speed"] = max(0.6, min(1.8, float(rb.get("speed", 1.0))))
            except (TypeError, ValueError):
                rb["speed"] = 1.0
            rb["keep_source_audio"] = bool(rb.get("keep_source_audio", idx == 3))
            rb["narration_text"] = self._sanitize_narration_text(str(rb.get("narration_text") or ""), is_jp=is_jp)
            override = rb.get("tts_reading_override")
            if isinstance(override, str) and override.strip():
                rb["tts_reading_override"] = self._sanitize_narration_text(override, is_jp=is_jp) or None
            else:
                rb["tts_reading_override"] = None

            raw_chunks = rb.get("subtitle_chunks")
            if isinstance(raw_chunks, list):
                chunks = [str(c).strip() for c in raw_chunks if str(c).strip()]
            else:
                chunks = []
            sub_txt = str(rb.get("subtitle_text") or "").strip()
            if chunks and not sub_txt:
                sub_txt = "\n".join(chunks[:2])
            elif sub_txt and not chunks:
                chunks = [line.strip() for line in sub_txt.splitlines() if line.strip()][:2]
            rb["subtitle_text"] = sub_txt or rb["narration_text"][:28]
            rb["subtitle_chunks"] = chunks or [rb["subtitle_text"]]

            fixed_fx = []
            for fx in rb.get("effects") or []:
                if not isinstance(fx, dict):
                    continue
                fx_type = self._coerce_effect_type(fx.get("type"))
                if not fx_type:
                    continue
                fixed_fx.append(
                    {
                        "type": fx_type,
                        "target_x": max(0.05, min(0.95, float(fx.get("target_x", 0.5)))),
                        "target_y": max(0.05, min(0.95, float(fx.get("target_y", 0.45)))),
                        "zoom_factor": max(1.0, min(2.0, float(fx.get("zoom_factor", 1.2)))),
                        "freeze_hold_sec": max(0.3, min(4.0, float(fx.get("freeze_hold_sec", 1.0)))),
                        "radius_px": max(40, min(320, int(float(fx.get("radius_px", 105))))),
                        "label": str(fx.get("label") or "").strip()[:16],
                        "color": str(fx.get("color") or "#FFE600").strip(),
                    }
                )
            rb["effects"] = fixed_fx
            beats.append(Beat.model_validate(rb))

        # Guarantee monotonic zero-repeat clip timeline and YPP-ready transformative visual edits
        prev_end = 0.0
        for idx, b in enumerate(beats):
            if b.source_start < prev_end - 0.05 or b.source_end <= b.source_start + 0.15:
                seg = max(0.3, duration_sec / max(1, len(beats)))
                b.source_start = round(idx * seg, 2)
                b.source_end = round(min(duration_sec, (idx + 1) * seg), 2)
            prev_end = b.source_end

        if sum(len(b.effects) for b in beats) < 4 and len(beats) >= 4:
            default_fx = [
                VisualEffect(
                    type=EffectType.CALLOUT_ARROW,
                    target_x=0.5,
                    target_y=0.45,
                    label="ここ注目!!" if is_jp else "여기 주목!!",
                    color="#FFE600",
                ),
                VisualEffect(
                    type=EffectType.REACTION_BADGE,
                    target_x=0.76,
                    target_y=0.08,
                    label="まさかの展開" if is_jp else "예상 밖 전개",
                    color="#FF4D6D" if is_jp else "#FFE600",
                ),
                VisualEffect(
                    type=EffectType.ZOOM_IN,
                    target_x=0.5,
                    target_y=0.48,
                    zoom_factor=1.24,
                ),
                VisualEffect(
                    type=EffectType.REACTION_BADGE,
                    target_x=0.24,
                    target_y=0.08,
                    label="完全優勝" if is_jp else "레전드 결말",
                    color="#FF4D6D" if is_jp else "#FFE600",
                ),
            ]
            for idx, fx in enumerate(default_fx):
                if not beats[idx].effects:
                    beats[idx].effects.append(fx)

        yt_raw = data.get("youtube") if isinstance(data.get("youtube"), dict) else {}
        default_tags = (
            ["#shorts", "#面白動画", "#ハプニング", "#爆笑", "#ハニ笑"]
            if is_jp
            else ["#shorts", "#유머", "#웃긴영상", "#반전", "#허니잼유머"]
        )
        raw_tags = yt_raw.get("hashtags")
        tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []
        yt = YouTubeMetadata(
            title=str(yt_raw.get("title") or f"{top_banner.line1} {top_banner.line2} #shorts").strip(),
            description=_append_attribution_footer(
                str(yt_raw.get("description") or data.get("concept_summary") or ""),
                credit,
                self.cfg,
            ),
            hashtags=tags or default_tags,
            pinned_comment=str(
                yt_raw.get("pinned_comment") or self.cfg.channel.closing_cta_default
            ).strip(),
        )

        return EpisodePlan(
            episode_id=episode_id_override or candidate.id,
            source_video_path=candidate.local_video_path or "",
            source_duration_sec=duration_sec,
            candidate=candidate,
            concept_summary=str(data.get("concept_summary", "")).strip(),
            original_angle=str(data.get("original_angle", "")).strip(),
            top_banner=top_banner,
            blur_zones=blur_zones,
            beats=beats,
            credit=credit,
            youtube=yt,
            use_audio_ducking=True,
        )

    def screen_candidate_with_vision_llm(
        self,
        candidate: RedditCandidate,
        keyframes: list[KeyframeInfo],
    ) -> dict[str, Any]:
        """Screen sourced keyframes for genuine comedy payoff, ordinary UGC safety, and zero watermarks."""
        api_key, base_url, model_name = resolve_llm_connection(self.cfg)
        if not api_key:
            return {"approved": True, "score": 85, "reason": "no_llm_key_fallback"}

        local_ollama = is_local_ollama_url(base_url)
        used_kfs = _sample_keyframes(keyframes, 4) if local_ollama else keyframes[:6]

        prompt = (
            "You are a YouTube Shorts Viral Comedy & Copyright Safety Screener.\n"
            f"Candidate: platform={candidate.platform}, community={candidate.source_community or candidate.subreddit}, "
            f"title={candidate.title!r}, score={candidate.score}, duration={candidate.duration_sec}s.\n"
            "Inspect the attached 2x2 chronological keyframes carefully and judge:\n"
            "1. Is this an enjoyable, funny, surprising, or cute pet/slapstick/everyday reaction video with visual motion?\n"
            "2. Is it ordinary home/street UGC (NOT a TV news broadcast, movie/anime clip, pro sports broadcast, or ViralHog/Jukin/LADBible watermarked clip)?\n"
            "3. Is it harmless and YouTube-safe (NO severe injury, blood, graphic crash, NSFW, profanity overlay, or giant subtitles blocking the center)?\n"
            "Approve genuine harmless pet/human comedy clips with comedy_score 70-95; reject static memes, news, profanity, or TV clips.\n"
            'Return pure JSON only: {"approved": true|false, "comedy_score": 0-100, "slug": "3_word_snake_slug", "reason": "concise reason"}'
        )
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        if local_ollama and used_kfs:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": _stitch_keyframes_grid_data_url(used_kfs, tile_w=320, tile_h=240),
                        "detail": "low",
                    },
                }
            )
        else:
            for kf in used_kfs:
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": _encode_image_data_url(kf.image_path), "detail": "low"},
                    }
                )
        res = self._chat_completion_json(
            api_key=api_key,
            base_url=base_url,
            model_name=model_name,
            messages=[{"role": "user", "content": content}],
            temperature=0.2,
        )
        try:
            score = int(float(res.get("comedy_score", 0)))
        except (TypeError, ValueError):
            score = 0
        min_score = 65 if local_ollama else 75
        return {
            "approved": bool(res.get("approved", False)) and score >= min_score,
            "score": score,
            "slug": _sanitize_slug(str(res.get("slug", ""))),
            "reason": str(res.get("reason", "")),
        }

    def audit_rendered_short_with_vision_llm(
        self,
        qa_frames_png: Path,
        plan: EpisodePlan,
        loudnorm: dict[str, Any],
        asr_lines: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Independent multimodal Vision-Audio QA check on the final rendered contact sheet + mix/ASR."""
        api_key, base_url, model_name = resolve_llm_connection(self.cfg)
        if not api_key or not qa_frames_png.exists():
            return {"verdict": "PASS", "issues": [], "fix_instructions": ""}

        local_ollama = is_local_ollama_url(base_url)
        max_dim = 640 if local_ollama else 0

        is_jp = (self.cfg.planning.default_language or "ko").strip().lower().startswith("ja")
        lang_label = "Japanese (ハニ笑)" if is_jp else "Korean (허니잼유머)"
        asr_block = json.dumps(asr_lines or [], ensure_ascii=False)
        prompt = (
            f"You are an independent, strict broadcast QA reviewer for a {lang_label} YouTube Short.\n"
            f"Inspect the attached 2x2 QA contact sheet of the final rendered MP4 plus technical audio metrics.\n"
            f"Audio loudness: {json.dumps(loudnorm, ensure_ascii=False)}\n"
            f"Whisper ASR check (if JP): {asr_block}\n"
            f"Top banner expected: {plan.top_banner.line1} / {plan.top_banner.line2}\n"
            "Fail ONLY for genuine viewer-facing defects:\n"
            "- Overlapping text/badges blocking main subject or banner/subtitles\n"
            "- Garbled/tofu/cropped characters or wrong-language leak (e.g. Korean text in JP video)\n"
            "- Main funny action hidden under bottom subtitle box\n"
            "- Severe audio loudness/clipping issue (outside -17..-11 LUFS or true peak > +0.5 dBFS)\n"
            "- Severe Whisper ASR misreading of key words in JP (ignore pure homophones like 塩対応/死を対応)\n"
            'Return pure JSON only: {"verdict": "PASS"|"FAIL", "issues": ["..."], "fix_instructions": "..."}'
        )
        content = [
            {"type": "text", "text": prompt},
            {
                "type": "image_url",
                "image_url": {
                    "url": _encode_image_data_url(qa_frames_png, max_dim=max_dim),
                    "detail": "high" if not local_ollama else "low",
                },
            },
        ]
        data = self._chat_completion_json(
            api_key=api_key,
            base_url=base_url,
            model_name=model_name,
            messages=[{"role": "user", "content": content}],
            temperature=0.1,
        )
        verdict = str(data.get("verdict", "PASS")).strip().upper()
        return {
            "verdict": "PASS" if verdict == "PASS" else "FAIL",
            "issues": list(data.get("issues") or []),
            "fix_instructions": str(data.get("fix_instructions", "")).strip(),
        }

    def _plan_offline_template(
        self,
        candidate: RedditCandidate,
        duration_sec: float,
    ) -> EpisodePlan:
        """Create a complete, YPP-compliant @해치웠나-style Korean template ready for editing or rendering."""
        d = max(6.0, duration_sec)
        # Partition clip into 6 rhythmic narrative segments
        t0 = 0.0
        t1 = round(d * 0.18, 2)
        t2 = round(d * 0.40, 2)
        t3 = round(d * 0.62, 2)
        t4 = round(d * 0.80, 2)
        t5 = round(d * 0.92, 2)
        t6 = round(d, 2)

        styles = self.cfg.voice.role_style_prompts
        credit = _format_credit(candidate)

        top_banner = TopBanner(
            line1="평범하게 시작했는데",
            line2="결말이 상상 초월인 이유",
            line1_color=self.cfg.render.top_line1_color,
            line2_color=self.cfg.render.top_line2_color,
        )

        beats = [
            Beat(
                index=1,
                phase=BeatPhase.HOOK,
                role=SpeakerRole.NARRATOR,
                source_start=t0,
                source_end=t1,
                speed=1.08,
                narration_text="처음엔 그냥 평범한 해외 일상 영상인 줄 알았거든요?",
                subtitle_text="처음엔 평범해 보이는데",
                voice_style=styles["narrator"],
                sfx=SfxCue.WHOOSH,
                effects=[
                    VisualEffect(
                        type=EffectType.ZOOM_IN,
                        target_x=0.5,
                        target_y=0.45,
                        zoom_factor=1.18,
                    )
                ],
            ),
            Beat(
                index=2,
                phase=BeatPhase.BUILDUP,
                role=SpeakerRole.INNER_THOUGHT,
                source_start=t1,
                source_end=t2,
                speed=1.0,
                narration_text="근데 주인공 표정 보세요. 이미 머릿속 계산이 끝난 얼굴입니다.",
                subtitle_text="(계획대로 되고 있어ㅋㅋ)",
                voice_style=styles["inner_thought"],
                sfx=SfxCue.POP,
                effects=[
                    VisualEffect(
                        type=EffectType.CALLOUT_ARROW,
                        target_x=0.52,
                        target_y=0.38,
                        label="자신감 풀충전ㅋㅋ",
                        color="#FFE600",
                    )
                ],
            ),
            Beat(
                index=3,
                phase=BeatPhase.BUILDUP,
                role=SpeakerRole.NARRATOR,
                source_start=t2,
                source_end=t3,
                speed=1.05,
                narration_text="주변 사람들은 눈치도 못 챘는데요, 딱 삼 초만 지켜보세요.",
                subtitle_text="딱 3초만 지켜보면...",
                voice_style=styles["narrator"],
                keep_source_audio=True,
                effects=[
                    VisualEffect(
                        type=EffectType.CALLOUT_CIRCLE,
                        target_x=0.55,
                        target_y=0.52,
                        radius_px=115,
                        label="여길 주목!",
                        color="#FF4D4D",
                    )
                ],
            ),
            Beat(
                index=4,
                phase=BeatPhase.CLIMAX,
                role=SpeakerRole.PUNCHLINE,
                source_start=t3,
                source_end=t4,
                speed=0.85,
                narration_text="잠깐 스톱! 바로 이 순간, 예상과 정반대로 터져버립니다!",
                subtitle_text="잠깐 스톱! 예상 적중 0%!",
                voice_style=styles["punchline"],
                sfx=SfxCue.FREEZE_STOP,
                effects=[
                    VisualEffect(
                        type=EffectType.FREEZE_FRAME,
                        target_x=0.5,
                        target_y=0.46,
                        freeze_hold_sec=1.8,
                        label="레전드 타이밍",
                        color="#5CF2FF",
                    ),
                    VisualEffect(
                        type=EffectType.THOUGHT_BUBBLE,
                        target_x=0.55,
                        target_y=0.32,
                        label="어... 이게 아닌데;;",
                        color="#FFFFFF",
                    ),
                ],
            ),
            Beat(
                index=5,
                phase=BeatPhase.REACTION,
                role=SpeakerRole.DIALOGUE,
                source_start=t4,
                source_end=t5,
                speed=1.0,
                narration_text="본인도 어이가 없어서 그대로 얼어붙었네요. 한국이었으면 바로 짤 생성 각입니다.",
                subtitle_text="그대로 멘탈 붕괴 엔딩ㅋㅋ",
                voice_style=styles["dialogue"],
                keep_source_audio=True,
                sfx=SfxCue.PUNCHLINE_HIT,
                effects=[
                    VisualEffect(
                        type=EffectType.REACTION_BADGE,
                        target_x=0.82,
                        target_y=0.14,
                        label="멘탈 붕괴",
                        color="#FF4D4D",
                    ),
                    VisualEffect(
                        type=EffectType.ZOOM_IN,
                        target_x=0.5,
                        target_y=0.45,
                        zoom_factor=1.30,
                    ),
                ],
            ),
            Beat(
                index=6,
                phase=BeatPhase.TAKEAWAY,
                role=SpeakerRole.CTA,
                source_start=t5,
                source_end=t6,
                speed=0.95,
                narration_text="여러분이라면 저 상황에서 어떻게 반응했을지 댓글로 남겨주세요!",
                subtitle_text="여러분이라면 어떻게 대처할까요?",
                voice_style=styles["cta"],
                sfx=SfxCue.POP,
                effects=[],
            ),
        ]

        yt = YouTubeMetadata(
            title="평범하게 시작했는데 결말이 상상 초월인 해외 레전드 상황",
            description=_append_attribution_footer(
                f"해외 r/{candidate.subreddit}에서 폭발적인 반응을 얻은 영상({candidate.title})에 "
                f"한국어 찰진 속마음 드립과 프리즈 프레임 해설을 더해 재구성했습니다.",
                credit,
                self.cfg,
            ),
            hashtags=["#쇼츠", "#유머", "#반전", "#해외유머", "#레전드", "#Shorts"],
            pinned_comment=self.cfg.channel.closing_cta_default,
        )

        return EpisodePlan(
            episode_id=candidate.id,
            source_video_path=candidate.local_video_path or "",
            source_duration_sec=duration_sec,
            candidate=candidate,
            concept_summary=f"해외 r/{candidate.subreddit} 화제 클립을 한국식 속마음 해설 + 프리즈 프레임 연출로 재구성",
            original_angle=(
                "단순 번역이 아닌 한국 커뮤니티 감성 속마음 드립, 반전 순간 프리즈 프레임 정지 해설, "
                "화살표/원형 강조 연출 및 시청자 상황극 질문 엔딩 추가"
            ),
            top_banner=top_banner,
            blur_zones=[],
            beats=beats,
            credit=credit,
            youtube=yt,
            use_audio_ducking=True,
        )

    @staticmethod
    def _normalize_plan_timestamps(plan: EpisodePlan, source_duration: float) -> None:
        """Clamp beat timestamps strictly inside [0, source_duration] with valid positive spans."""
        max_dur = max(0.5, source_duration)
        for beat in plan.beats:
            beat.source_start = round(max(0.0, min(beat.source_start, max_dur - 0.2)), 3)
            beat.source_end = round(max(beat.source_start + 0.2, min(beat.source_end, max_dur)), 3)
