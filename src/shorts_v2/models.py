"""Core Pydantic schemas shared across sourcing, planning, YPP auditing, voice, and rendering."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class SpeakerRole(str, Enum):
    NARRATOR = "narrator"
    DIALOGUE = "dialogue"
    INNER_THOUGHT = "inner_thought"
    PUNCHLINE = "punchline"
    CTA = "cta"


class BeatPhase(str, Enum):
    HOOK = "hook"
    BUILDUP = "buildup"
    CLIMAX = "climax"
    REACTION = "reaction"
    TAKEAWAY = "takeaway"


class EffectType(str, Enum):
    ZOOM_IN = "zoom_in"
    FREEZE_FRAME = "freeze_frame"
    CALLOUT_ARROW = "callout_arrow"
    CALLOUT_CIRCLE = "callout_circle"
    THOUGHT_BUBBLE = "thought_bubble"
    REACTION_BADGE = "reaction_badge"


class SfxCue(str, Enum):
    NONE = "none"
    POP = "pop"
    WHOOSH = "whoosh"
    FREEZE_STOP = "freeze_stop"
    PUNCHLINE_HIT = "punchline_hit"


class RiskAssessment(BaseModel):
    level: Literal["low", "medium", "high"] = "low"
    approved: bool = True
    reasons: list[str] = Field(default_factory=list)
    matched_agencies: list[str] = Field(default_factory=list)
    matched_mega_creators: list[str] = Field(default_factory=list)
    matched_broadcasters: list[str] = Field(default_factory=list)
    rights_category: Literal[
        "ordinary_ugc",
        "unverified_external",
        "mega_creator",
        "licensing_agency",
        "broadcast_sports_news",
        "nsfw_or_unsafe",
    ] = "ordinary_ugc"
    permission_message_en: str = ""


class MediaProbe(BaseModel):
    path: str
    duration_sec: float
    width: int
    height: int
    fps: float = 30.0
    has_audio: bool = True
    video_codec: str = ""
    audio_codec: str = ""


class RedditCandidate(BaseModel):
    id: str
    subreddit: str
    title: str
    author: str
    permalink: str
    url: str
    video_url: str | None = None
    audio_url: str | None = None
    thumbnail_url: str | None = None
    score: int = 0
    upvote_ratio: float = 0.0
    num_comments: int = 0
    created_utc: float = 0.0
    duration_sec: float = 0.0
    over_18: bool = False
    has_audio: bool = True
    domain: str = ""
    viral_score: float = 0.0
    risk: RiskAssessment = Field(default_factory=RiskAssessment)
    local_video_path: str | None = None
    platform: str = "Reddit"
    source_region: str = "global"
    source_community: str = ""
    creator_tier: Literal[
        "ordinary_ugc",
        "micro_creator",
        "mega_influencer",
        "celebrity",
        "mcn_studio",
        "broadcast",
        "unknown",
    ] = "unknown"
    creator_followers: int | None = None
    fetched_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class KeyframeInfo(BaseModel):
    index: int
    timestamp_sec: float
    image_path: str


class TopBanner(BaseModel):
    line1: str = Field(..., description="Top yellow headline (8-14 Korean chars ideal)")
    line2: str = Field(..., description="Second white headline (8-14 Korean chars ideal)")
    line1_color: str = "#FFE600"
    line2_color: str = "#FFFFFF"


class BlurZone(BaseModel):
    """Normalized rectangle [0..1] inside the cropped/fitted source video box to blur/inpaint foreign text/watermarks."""

    x: float = Field(..., ge=0.0, le=1.0)
    y: float = Field(..., ge=0.0, le=1.0)
    w: float = Field(..., gt=0.0, le=1.0)
    h: float = Field(..., gt=0.0, le=1.0)
    sigma: int = Field(default=18, ge=4, le=60)
    reason: str = "foreign_subtitle_or_watermark"
    start_sec: float | None = Field(default=None, ge=0.0)
    end_sec: float | None = Field(default=None, gt=0.0)
    feather_px: int = Field(default=28, ge=0, le=80)
    use_delogo: bool = True


class VisualEffect(BaseModel):
    type: EffectType
    # Normalized coordinates (0..1) inside the video display area
    target_x: float = Field(default=0.5, ge=0.05, le=0.95)
    target_y: float = Field(default=0.5, ge=0.05, le=0.95)
    zoom_factor: float = Field(default=1.28, ge=1.0, le=2.2)
    freeze_hold_sec: float = Field(default=1.6, ge=0.3, le=6.0)
    radius_px: int = Field(default=110, ge=40, le=320)
    label: str = ""
    color: str = "#FFE600"


class Beat(BaseModel):
    index: int
    phase: BeatPhase = BeatPhase.BUILDUP
    role: SpeakerRole = SpeakerRole.NARRATOR
    source_start: float = Field(..., ge=0.0)
    source_end: float = Field(..., gt=0.0)
    speed: float = Field(default=1.0, ge=0.4, le=2.5)
    narration_text: str = ""
    tts_reading_override: str | None = Field(
        default=None,
        description="Optional phonetic reading sent strictly to TTS (e.g. kana hints for VoxCPM2) while keeping natural kanji in narration_text.",
    )
    subtitle_text: str = ""
    subtitle_chunks: list[str] = Field(default_factory=list)
    voice_style: str = ""
    keep_source_audio: bool = False
    sfx: SfxCue = SfxCue.NONE
    effects: list[VisualEffect] = Field(default_factory=list)
    # Populated after VoxCPM2 synthesis
    audio_path: str | None = None
    audio_duration_sec: float | None = None
    rendered_duration_sec: float | None = None


class CreditInfo(BaseModel):
    platform: str = "Reddit"
    creator_handle: str = ""
    source_url: str = ""
    display_text: str = ""


class YouTubeMetadata(BaseModel):
    title: str
    description: str
    hashtags: list[str] = Field(default_factory=list)
    pinned_comment: str = ""


class EpisodePlan(BaseModel):
    episode_id: str
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    source_video_path: str
    source_duration_sec: float
    candidate: RedditCandidate | None = None
    concept_summary: str = ""
    original_angle: str = ""
    top_banner: TopBanner
    blur_zones: list[BlurZone] = Field(default_factory=list)
    beats: list[Beat] = Field(default_factory=list)
    credit: CreditInfo = Field(default_factory=CreditInfo)
    youtube: YouTubeMetadata
    use_audio_ducking: bool = True
    video_filter_override: str = ""
    base_zoom: float = Field(default=1.0, ge=1.0, le=2.2)
    base_anchor_x: float = Field(default=0.5, ge=0.0, le=1.0)
    base_anchor_y: float = Field(default=0.5, ge=0.0, le=1.0)


class YppCheckResult(BaseModel):
    name: str
    passed: bool
    weight: int
    score: int
    detail: str
    remediation: str = ""


class YppAuditReport(BaseModel):
    episode_id: str
    passed: bool
    total_score: int
    min_pass_score: int
    estimated_total_duration_sec: float
    narration_coverage_ratio: float
    total_narration_chars: int
    visual_fx_count: int
    max_unbroken_raw_sec: float
    checks: list[YppCheckResult] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class VoiceProfile(BaseModel):
    name: str
    reference_wav_path: str
    cloning_mode: Literal["reference_style", "hifi_combined"] = "reference_style"
    prompt_wav_path: str | None = None
    prompt_text: str | None = None
    lora_weights_path: str | None = None
    sample_rate: int = 48000
    reference_duration_sec: float = 0.0
    notes: str = ""


class VoiceManifest(BaseModel):
    episode_id: str
    backend: str
    profile_name: str
    cloning_mode: str
    sample_rate: int
    total_narration_sec: float
    segments: list[dict[str, object]] = Field(default_factory=list)


class RenderArtifacts(BaseModel):
    episode_id: str
    output_mp4: str
    srt_path: str
    upload_pack_md: str
    qa_frames_png: str
    duration_sec: float
    width: int
    height: int
    fps: float
    file_size_bytes: int
