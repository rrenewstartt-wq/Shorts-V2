"""Typed YAML + environment configuration loader for Shorts-V2."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


def _load_dotenv(env_path: Path) -> None:
    """Minimal .env parser (no external python-dotenv dependency required)."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class ChannelConfig(BaseModel):
    name: str = "허니잼유머"
    handle: str = "@mychannel"
    takedown_email: str = "contact@example.com"
    persona: str = "유쾌하고 센스 있는 한국어 유머 해설자"
    closing_cta_default: str = "여러분이라면 어떻게 하실 건가요? 댓글로 남겨주세요!"
    drive_root_folder_name: str = "허니잼유머"
    drive_root_folder_id: str = ""


class SourcingConfig(BaseModel):
    subreddits: list[str] = Field(
        default_factory=lambda: [
            "Unexpected",
            "ContagiousLaughter",
            "funny",
            "WatchPeopleDieInside",
            "instant_regret",
            "Whatcouldgowrong",
            "CasualUK",
            "BakaNewsJP",
            "eu_nvr",
            "memesmexico",
            "australia",
        ]
    )
    sort: Literal["hot", "top", "rising", "new"] = "top"
    time_filter: Literal["hour", "day", "week", "month", "year", "all"] = "week"
    limit_per_subreddit: int = 15
    min_upvotes: int = 1500
    min_upvote_ratio: float = 0.85
    min_duration_sec: float = 7.0
    max_duration_sec: float = 55.0
    require_audio: bool = False
    allow_nsfw: bool = False
    global_communities_enabled: bool = True
    max_creator_followers: int = 100_000
    max_platform_share: float = 0.35
    max_region_share: float = 0.45
    max_consecutive_same_platform: int = 2
    agency_blocklist: list[str] = Field(
        default_factory=lambda: [
            "viralhog",
            "jukin",
            "jukinmedia",
            "newsflare",
            "storyful",
            "collab",
            "collabdrm",
            "ladbible",
            "unilad",
            "failarmy",
            "caters",
            "swns",
            "rumble",
            "afv",
            "bviral",
            "wooglobe",
            "jellysmack",
        ]
    )
    mega_creator_blocklist: list[str] = Field(default_factory=list)
    broadcast_blocklist: list[str] = Field(default_factory=list)


class PlanningConfig(BaseModel):
    provider: str = "openai_compatible"
    model: str = "gpt-4o-mini"
    base_url: str = "https://api.openai.com/v1"
    keyframes_count: int = 8
    target_min_duration_sec: float = 13.0
    target_max_duration_sec: float = 45.0
    default_language: str = "ko"


class YppConfig(BaseModel):
    min_pass_score: int = 80
    min_narration_coverage_ratio: float = 0.65
    min_narration_chars: int = 95
    max_unbroken_raw_clip_sec: float = 5.5
    min_visual_fx_count: int = 2
    min_beat_count: int = 4
    max_top_banner_chars_per_line: int = 16
    max_subtitle_chars_per_line: int = 18
    require_credit: bool = True
    require_audio_ducking: bool = True


class VoiceConfig(BaseModel):
    backend: Literal["voxcpm2_local", "voxcpm2_http", "pre_recorded", "dry_run"] = (
        "voxcpm2_local"
    )
    profile_name: str = "default"
    model_id: str = "openbmb/VoxCPM2"
    cloning_mode: Literal["reference_style", "hifi_combined"] = "reference_style"
    device: str = "auto"
    cfg_value: float = 2.0
    inference_timesteps: int = 10
    denoise: bool = True
    optimize: bool = False
    retry_badcase: bool = True
    sample_rate: int = 48000
    server_url: str = "http://127.0.0.1:8765"
    api_token: str = ""
    target_lufs: float = -14.0
    role_style_prompts: dict[str, str] = Field(
        default_factory=lambda: {
            "narrator": "Speaking clearly in Korean with an energetic, witty storytelling tone",
            "inner_thought": "Speaking dryly in Korean with deadpan comedic sarcasm",
            "dialogue": "Speaking expressively in Korean with lively humorous emphasis",
            "punchline": "Speaking in Korean with sudden comedic surprise and punchy timing",
            "cta": "Speaking warmly in Korean with a playful friendly tone",
        }
    )


class RenderConfig(BaseModel):
    width: int = 1080
    height: int = 1920
    fps: int = 30
    video_codec: str = "libx264"
    crf: int = 19
    preset: str = "medium"
    audio_bitrate: str = "192k"
    top_bar_height: int = 360
    bottom_bar_height: int = 240
    subtitle_y: int = 1390
    top_line1_color: str = "#FFE600"
    top_line2_color: str = "#FFFFFF"
    role_colors: dict[str, str] = Field(
        default_factory=lambda: {
            "narrator": "#FFFFFF",
            "dialogue": "#FFE600",
            "inner_thought": "#FF4D4D",
            "punchline": "#5CF2FF",
            "cta": "#FFE600",
        }
    )
    source_audio_duck_db: float = -18.0
    source_audio_normal_db: float = -6.0
    bgm_volume_db: float = -22.0
    sfx_volume_db: float = -9.0
    enable_procedural_sfx: bool = True
    bgm_path: str | None = None
    custom_font_path: str | None = None
    bar_bg_color: str = "#000000"
    stage_accent_color: str = ""
    video_eq_filter: str = ""
    act2_zoom_factor: float = 1.24
    cold_open_climax_sec: float = 0.0
    enable_dynamic_subtitles: bool = True
    bgm_sidechain_ducking: bool = True


class YouTubeUploadConfig(BaseModel):
    default_privacy: Literal["private", "unlisted", "public"] = "private"
    default_publish_time: str = "07:30,19:00"
    default_timezone: str = "Asia/Seoul"
    category_id: str = "23"
    made_for_kids: bool = False
    post_comment_default: bool = True
    kr_channel_id: str = ""
    jp_channel_id: str = ""
    refresh_token_env_kr: str = "YOUTUBE_KR_REFRESH_TOKEN"
    refresh_token_env_jp: str = "YOUTUBE_JP_REFRESH_TOKEN"
    kr_drive_root_folder_id: str = "1HgK5g0Qylm37Zoqeve09dgKQwZYMWDJe"
    jp_drive_root_folder_id: str = "1hOUNwnLzAZjdQ2ucXp15ruBKWPCHSFeQ"


class AppConfig(BaseModel):
    project_root: Path = Field(default_factory=lambda: Path.cwd())
    workspace_dir: Path = Field(default_factory=lambda: Path.cwd() / "workspace")
    voices_dir: Path = Field(default_factory=lambda: Path.cwd() / "voices")
    assets_dir: Path = Field(default_factory=lambda: Path.cwd() / "assets")
    channel: ChannelConfig = Field(default_factory=ChannelConfig)
    sourcing: SourcingConfig = Field(default_factory=SourcingConfig)
    planning: PlanningConfig = Field(default_factory=PlanningConfig)
    ypp: YppConfig = Field(default_factory=YppConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    render: RenderConfig = Field(default_factory=RenderConfig)
    youtube: YouTubeUploadConfig = Field(default_factory=YouTubeUploadConfig)


def find_project_root(start: Path | None = None) -> Path:
    """Locate Shorts-V2 repository root containing pyproject.toml or config/default.yaml."""
    cur = (start or Path.cwd()).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / "config" / "default.yaml").exists() or (
            candidate / "pyproject.toml"
        ).exists():
            return candidate
    return cur


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load default YAML config and apply .env / OS environment overrides."""
    root = find_project_root()
    _load_dotenv(root / ".env")

    cfg_file = Path(config_path) if config_path else root / "config" / "default.yaml"
    raw_data: dict = {}
    if cfg_file.exists():
        raw_data = yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}

    raw_data["project_root"] = root
    raw_data.setdefault("workspace_dir", root / "workspace")
    raw_data.setdefault("voices_dir", root / "voices")
    raw_data.setdefault("assets_dir", root / "assets")

    cfg = AppConfig.model_validate(raw_data)

    # Apply environment overrides
    if os.getenv("CHANNEL_NAME"):
        cfg.channel.name = os.environ["CHANNEL_NAME"]
    if os.getenv("CHANNEL_HANDLE"):
        cfg.channel.handle = os.environ["CHANNEL_HANDLE"]
    if os.getenv("TAKEDOWN_CONTACT_EMAIL"):
        cfg.channel.takedown_email = os.environ["TAKEDOWN_CONTACT_EMAIL"]
    if os.getenv("GDRIVE_ROOT_FOLDER_ID"):
        cfg.channel.drive_root_folder_id = os.environ["GDRIVE_ROOT_FOLDER_ID"]

    if os.getenv("LLM_BASE_URL"):
        cfg.planning.base_url = os.environ["LLM_BASE_URL"]
    if os.getenv("LLM_MODEL"):
        cfg.planning.model = os.environ["LLM_MODEL"]

    if os.getenv("VOXCPM2_BACKEND"):
        backend = os.environ["VOXCPM2_BACKEND"]
        if backend in ("voxcpm2_local", "voxcpm2_http", "pre_recorded", "dry_run"):
            cfg.voice.backend = backend  # type: ignore[assignment]
    if os.getenv("VOXCPM2_MODEL_ID"):
        cfg.voice.model_id = os.environ["VOXCPM2_MODEL_ID"]
    if os.getenv("VOXCPM2_DEVICE"):
        cfg.voice.device = os.environ["VOXCPM2_DEVICE"]
    if os.getenv("VOXCPM2_SERVER_URL"):
        cfg.voice.server_url = os.environ["VOXCPM2_SERVER_URL"]
    if os.getenv("VOXCPM2_API_TOKEN"):
        cfg.voice.api_token = os.environ["VOXCPM2_API_TOKEN"]

    if os.getenv("YOUTUBE_KR_CHANNEL_ID"):
        cfg.youtube.kr_channel_id = os.environ["YOUTUBE_KR_CHANNEL_ID"]
    if os.getenv("YOUTUBE_JP_CHANNEL_ID"):
        cfg.youtube.jp_channel_id = os.environ["YOUTUBE_JP_CHANNEL_ID"]

    return cfg
