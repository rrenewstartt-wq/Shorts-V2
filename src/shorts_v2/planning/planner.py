"""Episode planner supporting multimodal OpenAI-compatible Vision LLMs and offline template planning."""

from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any

import httpx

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
from shorts_v2.planning.prompts import DIRECTOR_SYSTEM_PROMPT, build_director_user_prompt
from shorts_v2.utils.media import extract_keyframes, probe_media


def _encode_image_data_url(path: str | Path) -> str:
    raw = Path(path).read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def _format_credit(candidate: RedditCandidate) -> CreditInfo:
    author = (candidate.author or "original_creator").lstrip("u/")
    platform = candidate.platform or "Reddit"
    if platform.lower() == "reddit":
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
    if "[출처 / Credit]" in description:
        return description
    return description.strip() + footer


class EpisodePlanner:
    """Transforms a sourced clip into a YPP-safe, @해치웠나-style structured EpisodePlan."""

    def __init__(self, cfg: AppConfig, timeout_sec: float = 90.0) -> None:
        self.cfg = cfg
        self.timeout_sec = timeout_sec

    def create_plan(
        self,
        candidate: RedditCandidate,
        episode_dir: Path,
        mode: str = "auto",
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

        api_key = os.getenv("LLM_API_KEY", "").strip()
        use_llm = mode == "llm" or (mode == "auto" and bool(api_key))

        if use_llm:
            if not api_key:
                raise RuntimeError("LLM planning requested (`mode=llm`) but LLM_API_KEY is not set.")
            plan = self._plan_with_llm(candidate, probe.duration_sec, keyframes, api_key)
        else:
            plan = self._plan_offline_template(candidate, probe.duration_sec)

        self._normalize_plan_timestamps(plan, probe.duration_sec)
        (episode_dir / "episode.json").write_text(
            plan.model_dump_json(indent=2), encoding="utf-8"
        )
        return plan

    def _plan_with_llm(
        self,
        candidate: RedditCandidate,
        duration_sec: float,
        keyframes: list[KeyframeInfo],
        api_key: str,
    ) -> EpisodePlan:
        user_prompt = build_director_user_prompt(candidate, duration_sec, keyframes, self.cfg)
        content: list[dict[str, Any]] = [{"type": "text", "text": user_prompt}]
        for kf in keyframes:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": _encode_image_data_url(kf.image_path),
                        "detail": "low",
                    },
                }
            )

        endpoint = self.cfg.planning.base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": self.cfg.planning.model,
            "temperature": 0.75,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": DIRECTOR_SYSTEM_PROMPT},
                {"role": "user", "content": content},
            ],
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        resp = httpx.post(endpoint, json=payload, headers=headers, timeout=self.timeout_sec)
        resp.raise_for_status()
        raw_text = resp.json()["choices"][0]["message"]["content"]
        data = _extract_json_block(raw_text)

        credit = _format_credit(candidate)
        top_raw = data.get("top_banner", {})
        top_banner = TopBanner(
            line1=str(top_raw.get("line1", "끝까지 보면 절대 못 참는")).strip(),
            line2=str(top_raw.get("line2", "해외 레전드 반전 상황")).strip(),
            line1_color=self.cfg.render.top_line1_color,
            line2_color=self.cfg.render.top_line2_color,
        )

        blur_zones = [BlurZone.model_validate(z) for z in data.get("blur_zones", [])]
        beats: list[Beat] = []
        for idx, raw_beat in enumerate(data.get("beats", []), start=1):
            raw_beat = dict(raw_beat)
            raw_beat["index"] = idx
            role_val = raw_beat.get("role", "narrator")
            if not raw_beat.get("voice_style"):
                raw_beat["voice_style"] = self.cfg.voice.role_style_prompts.get(
                    role_val,
                    self.cfg.voice.role_style_prompts["narrator"],
                )
            beats.append(Beat.model_validate(raw_beat))

        yt_raw = data.get("youtube", {})
        yt = YouTubeMetadata(
            title=str(yt_raw.get("title", f"{top_banner.line1} {top_banner.line2}")).strip(),
            description=_append_attribution_footer(
                str(yt_raw.get("description", data.get("concept_summary", ""))),
                credit,
                self.cfg,
            ),
            hashtags=list(yt_raw.get("hashtags", ["#쇼츠", "#유머", "#반전", "#해외유머"])),
            pinned_comment=str(
                yt_raw.get("pinned_comment", self.cfg.channel.closing_cta_default)
            ).strip(),
        )

        return EpisodePlan(
            episode_id=candidate.id,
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
