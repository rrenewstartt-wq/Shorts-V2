"""@해치웠나 visual geometry, color tokens, and Korean bold font resolution."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import ImageColor, ImageFont

from shorts_v2.config import AppConfig
from shorts_v2.models import SpeakerRole

FONT_CANDIDATES: tuple[str, ...] = (
    # Ubuntu / Debian Nanum ExtraBold & Bold (crisp Korean Shorts headline look)
    "/usr/share/fonts/truetype/nanum/NanumSquareEB.ttf",
    "/usr/share/fonts/truetype/nanum/NanumSquareRoundEB.ttf",
    "/usr/share/fonts/truetype/nanum/NanumSquareB.ttf",
    "/usr/share/fonts/truetype/nanum/NanumSquareRoundB.ttf",
    "/usr/share/fonts/truetype/nanum/NanumBarunGothicBold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    # macOS
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "/Library/Fonts/NanumSquareEB.ttf",
    # Windows
    "C:/Windows/Fonts/malgunbd.ttf",
)


def parse_hex_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    rgb = ImageColor.getrgb(hex_color)
    return (rgb[0], rgb[1], rgb[2], alpha)


def resolve_korean_font(cfg: AppConfig) -> Path | None:
    """Locate the boldest Korean font: custom config -> assets/fonts -> system bold Korean fonts."""
    if cfg.render.custom_font_path:
        custom = Path(cfg.render.custom_font_path)
        if custom.exists():
            return custom

    assets_fonts = cfg.assets_dir / "fonts"
    if assets_fonts.exists():
        for ext in ("*.ttf", "*.otf", "*.ttc"):
            matches = sorted(assets_fonts.glob(ext))
            if matches:
                return matches[0]

    for candidate in FONT_CANDIDATES:
        p = Path(candidate)
        if p.exists():
            return p
    return None


@dataclass(frozen=True)
class ShortsTheme:
    width: int
    height: int
    top_bar_height: int
    bottom_bar_height: int
    subtitle_y: int
    top_line1_color: str
    top_line2_color: str
    role_colors: dict[str, str]
    font_path: Path | None
    bar_bg_color: str = "#000000"
    stage_accent_color: str = ""

    @property
    def stage_y(self) -> int:
        return self.top_bar_height

    @property
    def stage_height(self) -> int:
        return self.height - self.top_bar_height - self.bottom_bar_height

    def load_font(self, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        if self.font_path is not None:
            try:
                return ImageFont.truetype(str(self.font_path), size=size)
            except OSError:
                pass
        return ImageFont.load_default()

    def color_for_role(self, role: SpeakerRole) -> str:
        return self.role_colors.get(role.value, "#FFFFFF")

    @classmethod
    def from_config(cls, cfg: AppConfig) -> "ShortsTheme":
        return cls(
            width=cfg.render.width,
            height=cfg.render.height,
            top_bar_height=cfg.render.top_bar_height,
            bottom_bar_height=cfg.render.bottom_bar_height,
            subtitle_y=cfg.render.subtitle_y,
            top_line1_color=cfg.render.top_line1_color,
            top_line2_color=cfg.render.top_line2_color,
            role_colors=dict(cfg.render.role_colors),
            font_path=resolve_korean_font(cfg),
            bar_bg_color=cfg.render.bar_bg_color,
            stage_accent_color=cfg.render.stage_accent_color,
        )
