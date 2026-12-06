"""Pillow RGBA overlay renderer for @해치웠나 hook banners, color-coded captions, and transformative FX."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from shorts_v2.models import Beat, CreditInfo, EffectType, TopBanner, VisualEffect
from shorts_v2.render.theme import ShortsTheme, parse_hex_rgba
from shorts_v2.utils.text import wrap_korean_lines


def _measure_text(draw: ImageDraw.ImageDraw, text: str, font, stroke_width: int = 0) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
    return (bbox[2] - bbox[0], bbox[3] - bbox[1])


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    theme: ShortsTheme,
    max_width: int,
    start_size: int,
    min_size: int = 34,
    stroke_width: int = 0,
):
    size = start_size
    while size >= min_size:
        font = theme.load_font(size)
        w, _ = _measure_text(draw, text, font, stroke_width=stroke_width)
        if w <= max_width:
            return font
        size -= 3
    return theme.load_font(min_size)


def _draw_stroked_text_with_shadow(
    canvas: Image.Image,
    xy: tuple[int, int],
    text: str,
    font,
    fill_rgba: tuple[int, int, int, int],
    stroke_width: int = 10,
    stroke_rgba: tuple[int, int, int, int] = (0, 0, 0, 255),
    shadow_offset: tuple[int, int] = (0, 6),
    shadow_blur: int = 8,
) -> None:
    """Render high-contrast broadcast Korean text with crisp outline and soft drop shadow."""
    shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow_layer)
    sx = xy[0] + shadow_offset[0]
    sy = xy[1] + shadow_offset[1]
    s_draw.text(
        (sx, sy),
        text,
        font=font,
        fill=(0, 0, 0, 210),
        stroke_width=stroke_width + 2,
        stroke_fill=(0, 0, 0, 210),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=shadow_blur))
    canvas.alpha_composite(shadow_layer)

    draw = ImageDraw.Draw(canvas)
    draw.text(
        xy,
        text,
        font=font,
        fill=fill_rgba,
        stroke_width=stroke_width,
        stroke_fill=stroke_rgba,
    )


def _stage_point(theme: ShortsTheme, nx: float, ny: float) -> tuple[int, int]:
    px = int(round(nx * theme.width))
    py = int(round(theme.stage_y + ny * theme.stage_height))
    return px, py


def _draw_top_hook_banner(canvas: Image.Image, banner: TopBanner, theme: ShortsTheme) -> None:
    draw = ImageDraw.Draw(canvas)
    bg_rgba = parse_hex_rgba(theme.bar_bg_color or "#000000")
    draw.rectangle([0, 0, theme.width, theme.top_bar_height], fill=bg_rgba)
    if theme.stage_accent_color:
        acc_rgba = parse_hex_rgba(theme.stage_accent_color)
        draw.rectangle([0, theme.top_bar_height - 8, theme.width, theme.top_bar_height], fill=acc_rgba)

    max_w = theme.width - 110
    font1 = _fit_font(draw, banner.line1, theme, max_width=max_w, start_size=76, min_size=44, stroke_width=3)
    font2 = _fit_font(draw, banner.line2, theme, max_width=max_w, start_size=76, min_size=44, stroke_width=3)

    w1, h1 = _measure_text(draw, banner.line1, font1, stroke_width=3)
    w2, h2 = _measure_text(draw, banner.line2, font2, stroke_width=3)
    line_gap = 20
    total_h = h1 + line_gap + h2
    # Slightly favor lower half of top bar so mobile notch/status bar stays clear
    start_y = max(72, (theme.top_bar_height - total_h) // 2 + 18)

    x1 = (theme.width - w1) // 2
    x2 = (theme.width - w2) // 2
    _draw_stroked_text_with_shadow(
        canvas,
        (x1, start_y),
        banner.line1,
        font1,
        fill_rgba=parse_hex_rgba(banner.line1_color),
        stroke_width=3,
        stroke_rgba=(0, 0, 0, 255),
        shadow_offset=(0, 4),
        shadow_blur=5,
    )
    _draw_stroked_text_with_shadow(
        canvas,
        (x2, start_y + h1 + line_gap),
        banner.line2,
        font2,
        fill_rgba=parse_hex_rgba(banner.line2_color),
        stroke_width=3,
        stroke_rgba=(0, 0, 0, 255),
        shadow_offset=(0, 4),
        shadow_blur=5,
    )


def _draw_bottom_credit_bar(canvas: Image.Image, credit: CreditInfo, theme: ShortsTheme) -> None:
    draw = ImageDraw.Draw(canvas)
    bar_y = theme.height - theme.bottom_bar_height
    bg_rgba = parse_hex_rgba(theme.bar_bg_color or "#000000")
    draw.rectangle([0, bar_y, theme.width, theme.height], fill=bg_rgba)
    if theme.stage_accent_color:
        acc_rgba = parse_hex_rgba(theme.stage_accent_color)
        draw.rectangle([0, bar_y, theme.width, bar_y + 6], fill=acc_rgba)

    label = credit.display_text.strip() or (
        f"Source: {credit.platform} {credit.creator_handle}".strip()
    )
    if not label:
        return

    font = _fit_font(draw, label, theme, max_width=theme.width - 140, start_size=30, min_size=22)
    tw, th = _measure_text(draw, label, font)
    # Place near upper area of bottom bar so YouTube Shorts bottom channel title never covers it
    tx = (theme.width - tw) // 2
    ty = bar_y + 28
    # Subtle pill badge behind attribution
    pad_x, pad_y = 22, 10
    draw.rounded_rectangle(
        [tx - pad_x, ty - pad_y, tx + tw + pad_x, ty + th + pad_y],
        radius=20,
        fill=(28, 28, 34, 220),
        outline=(80, 80, 92, 180),
        width=2,
    )
    draw.text((tx, ty), label, font=font, fill=(220, 225, 232, 235))


def _draw_freeze_vignette(canvas: Image.Image, fx: VisualEffect, theme: ShortsTheme) -> None:
    """Add dramatic freeze-frame edge vignette and top-left commentary cue pill."""
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    # Slight tint over video stage only
    od.rectangle(
        [0, theme.stage_y, theme.width, theme.stage_y + theme.stage_height],
        fill=(8, 12, 22, 62),
    )
    # Bright focus spotlight window around target
    cx, cy = _stage_point(theme, fx.target_x, fx.target_y)
    r = max(135, fx.radius_px + 30)
    od.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(0, 0, 0, 0))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=24))
    canvas.alpha_composite(overlay)

    # Crisp vector spotlight/replay indicator + status badge in upper-left of stage
    draw = ImageDraw.Draw(canvas)
    badge_text = fx.label.strip() if fx.label.strip() else "핵심 순간 포착"
    accent = parse_hex_rgba(fx.color)
    font = theme.load_font(34)
    tw, th = _measure_text(draw, badge_text, font)
    bx, by = 44, theme.stage_y + 34
    icon_w = 28
    pill_w = icon_w + 16 + tw + 40
    pill_h = th + 24
    draw.rounded_rectangle(
        [bx, by, bx + pill_w, by + pill_h],
        radius=18,
        fill=(15, 18, 28, 232),
        outline=accent,
        width=4,
    )
    # Concentric live-focus / replay indicator dot (matches continuous 30fps motion)
    icx = bx + 32
    icy = by + pill_h // 2
    draw.ellipse([icx - 11, icy - 11, icx + 11, icy + 11], outline=accent, width=3)
    draw.ellipse([icx - 5, icy - 5, icx + 5, icy + 5], fill=accent)
    draw.text((bx + 20 + icon_w + 14, by + 10), badge_text, font=font, fill=accent)


def _draw_callout_circle(canvas: Image.Image, fx: VisualEffect, theme: ShortsTheme) -> None:
    cx, cy = _stage_point(theme, fx.target_x, fx.target_y)
    r = fx.radius_px
    color = parse_hex_rgba(fx.color)

    glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=14)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=9))
    canvas.alpha_composite(glow)

    draw = ImageDraw.Draw(canvas)
    draw.ellipse([cx - r - 2, cy - r - 2, cx + r + 2, cy + r + 2], outline=(0, 0, 0, 230), width=14)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=8)

    if fx.label:
        font = theme.load_font(36)
        tw, th = _measure_text(draw, fx.label, font)
        lx = max(36, min(theme.width - tw - 76, cx - tw // 2 - 20))
        ly = max(theme.stage_y + 24, cy - r - th - 34)
        draw.rounded_rectangle(
            [lx, ly, lx + tw + 40, ly + th + 20],
            radius=16,
            fill=(0, 0, 0, 220),
            outline=color,
            width=4,
        )
        draw.text((lx + 20, ly + 8), fx.label, font=font, fill=color)


def _draw_callout_arrow(canvas: Image.Image, fx: VisualEffect, theme: ShortsTheme) -> None:
    tx, ty = _stage_point(theme, fx.target_x, fx.target_y)
    color = parse_hex_rgba(fx.color)

    # Start arrow from upper-left or upper-right depending on target position
    dx = -175 if fx.target_x >= 0.45 else 175
    dy = -165 if fx.target_y >= 0.35 else 165
    sx = max(70, min(theme.width - 70, tx + dx))
    sy = max(theme.stage_y + 90, min(theme.stage_y + theme.stage_height - 120, ty + dy))

    angle = math.atan2(ty - sy, tx - sx)
    head_len = 46
    head_angle = math.radians(28)
    p1 = (
        int(tx - head_len * math.cos(angle - head_angle)),
        int(ty - head_len * math.sin(angle - head_angle)),
    )
    p2 = (
        int(tx - head_len * math.cos(angle + head_angle)),
        int(ty - head_len * math.sin(angle + head_angle)),
    )

    draw = ImageDraw.Draw(canvas)
    # Thick black outline first for maximum contrast
    draw.line([(sx, sy), (tx, ty)], fill=(0, 0, 0, 245), width=20)
    draw.polygon([(tx, ty), p1, p2], fill=(0, 0, 0, 245))
    # Bright inner arrow
    draw.line([(sx, sy), (tx, ty)], fill=color, width=10)
    draw.polygon([(tx, ty), p1, p2], fill=color)

    if fx.label:
        font = theme.load_font(38)
        tw, th = _measure_text(draw, fx.label, font)
        lx = max(36, min(theme.width - tw - 76, sx - tw // 2 - 20))
        ly = max(theme.stage_y + 24, sy - th - 28)
        draw.rounded_rectangle(
            [lx, ly, lx + tw + 40, ly + th + 22],
            radius=18,
            fill=(12, 12, 16, 232),
            outline=color,
            width=4,
        )
        draw.text((lx + 20, ly + 9), fx.label, font=font, fill=color)


def _draw_thought_bubble(canvas: Image.Image, fx: VisualEffect, theme: ShortsTheme) -> None:
    if not fx.label:
        return
    draw = ImageDraw.Draw(canvas)
    anchor_x, anchor_y = _stage_point(theme, fx.target_x, fx.target_y)
    font = _fit_font(draw, fx.label, theme, max_width=460, start_size=40, min_size=28)
    tw, th = _measure_text(draw, fx.label, font)

    pad_x, pad_y = 34, 22
    bw, bh = tw + pad_x * 2, th + pad_y * 2
    bx = max(44, min(theme.width - bw - 44, anchor_x - bw // 2))
    by = max(theme.stage_y + 40, anchor_y - bh - 56)

    # Comic thought dots leading down to subject
    dot1 = (anchor_x, by + bh + 18)
    dot2 = (int(anchor_x + (bx + bw // 2 - anchor_x) * 0.3), by + bh + 44)
    for (dx, dy), rad in ((dot1, 12), (dot2, 7)):
        draw.ellipse(
            [dx - rad, dy - rad, dx + rad, dy + rad],
            fill=(255, 255, 255, 245),
            outline=(18, 18, 22, 255),
            width=4,
        )

    # Main comic bubble with soft shadow
    draw.rounded_rectangle(
        [bx + 5, by + 7, bx + bw + 5, by + bh + 7],
        radius=36,
        fill=(0, 0, 0, 120),
    )
    draw.rounded_rectangle(
        [bx, by, bx + bw, by + bh],
        radius=36,
        fill=(255, 255, 255, 248),
        outline=(18, 18, 22, 255),
        width=6,
    )
    draw.text((bx + pad_x, by + pad_y - 2), fx.label, font=font, fill=(18, 18, 24, 255))


def _draw_reaction_badge(canvas: Image.Image, fx: VisualEffect, theme: ShortsTheme) -> None:
    if not fx.label:
        return
    badge_color = parse_hex_rgba(fx.color)
    tmp = Image.new("RGBA", (540, 200), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)
    font = theme.load_font(44)
    tw, th = _measure_text(td, fx.label, font)
    pad_x, pad_y = 32, 18
    x0 = (540 - (tw + pad_x * 2)) // 2
    y0 = (200 - (th + pad_y * 2)) // 2
    x1 = x0 + tw + pad_x * 2
    y1 = y0 + th + pad_y * 2

    td.rounded_rectangle([x0 + 5, y0 + 6, x1 + 5, y1 + 6], radius=22, fill=(0, 0, 0, 150))
    td.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=22,
        fill=(18, 14, 22, 232),
        outline=badge_color,
        width=6,
    )
    td.rounded_rectangle(
        [x0 + 8, y0 + 8, x1 - 8, y1 - 8],
        radius=15,
        outline=badge_color,
        width=2,
    )
    td.text((x0 + pad_x, y0 + pad_y - 2), fx.label, font=font, fill=badge_color)

    rotated = tmp.rotate(-9, resample=Image.Resampling.BICUBIC, expand=True)
    cx, cy = _stage_point(theme, fx.target_x, fx.target_y)
    px = max(24, min(theme.width - rotated.width - 24, cx - rotated.width // 2))
    py = max(theme.stage_y + 18, min(theme.stage_y + 320, cy - rotated.height // 2))
    canvas.alpha_composite(rotated, (px, py))


def _draw_subtitle(canvas: Image.Image, beat: Beat, theme: ShortsTheme) -> None:
    text = (beat.subtitle_text or "").strip()
    if not text:
        return

    lines = wrap_korean_lines(text, max_chars_per_line=16, max_lines=2)
    if not lines:
        return

    draw = ImageDraw.Draw(canvas)
    fill_rgba = parse_hex_rgba(theme.color_for_role(beat.role))
    # Keep clear of YouTube Shorts right-side action buttons (~150px margin on right)
    safe_max_w = theme.width - 210
    font_size = 64 if len(lines) == 1 else 58
    fonts = [
        _fit_font(draw, ln, theme, max_width=safe_max_w, start_size=font_size, min_size=40, stroke_width=10)
        for ln in lines
    ]

    metrics = [_measure_text(draw, ln, f, stroke_width=10) for ln, f in zip(lines, fonts)]
    gap = 16
    total_h = sum(h for _, h in metrics) + gap * (len(lines) - 1)
    y_cursor = theme.subtitle_y - total_h // 2

    # Slightly bias center-left by 24px so right-hand Shorts icons never clip long captions
    center_x = theme.width // 2 - 20
    for ln, f, (w, h) in zip(lines, fonts, metrics):
        x = max(54, center_x - w // 2)
        _draw_stroked_text_with_shadow(
            canvas,
            (x, y_cursor),
            ln,
            f,
            fill_rgba=fill_rgba,
            stroke_width=10,
            stroke_rgba=(0, 0, 0, 255),
            shadow_offset=(0, 7),
            shadow_blur=9,
        )
        y_cursor += h + gap


def render_beat_overlay_png(
    output_path: str | Path,
    banner: TopBanner,
    credit: CreditInfo,
    beat: Beat,
    theme: ShortsTheme,
    include_freeze_fx: bool = False,
) -> Path:
    """Render a full 1080x1920 RGBA overlay PNG for a beat (live or freeze-frame phase)."""
    canvas = Image.new("RGBA", (theme.width, theme.height), (0, 0, 0, 0))

    # 1) Visual effects inside the video stage (drawn underneath banners & captions)
    for fx in beat.effects:
        if fx.type == EffectType.FREEZE_FRAME and include_freeze_fx:
            _draw_freeze_vignette(canvas, fx, theme)
        elif fx.type == EffectType.CALLOUT_CIRCLE:
            _draw_callout_circle(canvas, fx, theme)
        elif fx.type == EffectType.CALLOUT_ARROW:
            _draw_callout_arrow(canvas, fx, theme)
        elif fx.type == EffectType.THOUGHT_BUBBLE:
            _draw_thought_bubble(canvas, fx, theme)
        elif fx.type == EffectType.REACTION_BADGE:
            _draw_reaction_badge(canvas, fx, theme)

    # 2) Top 2-line hook bar & bottom attribution bar
    _draw_top_hook_banner(canvas, banner, theme)
    _draw_bottom_credit_bar(canvas, credit, theme)

    # 3) Speaker-colored lower-middle Korean caption
    _draw_subtitle(canvas, beat, theme)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, format="PNG")
    return out
