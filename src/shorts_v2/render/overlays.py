"""Pillow RGBA overlay renderer for @해치웠나 hook banners, color-coded captions, and transformative FX."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

from shorts_v2.models import Beat, CreditInfo, EffectType, TopBanner, VisualEffect
from shorts_v2.render.theme import ShortsTheme, parse_hex_rgba
from shorts_v2.utils.text import wrap_korean_lines


def _sanitize_overlay_text(text: str) -> str:
    """Strip non-BMP emoji glyphs (U+10000+) that NotoSansCJK renders as missing-glyph tofu boxes (☒)."""
    return "".join(ch for ch in text if ord(ch) < 0x10000 and ch != "\ufe0f")


def _measure_text(draw: ImageDraw.ImageDraw, text: str, font, stroke_width: int = 0) -> tuple[int, int]:
    clean = _sanitize_overlay_text(text)
    bbox = draw.textbbox((0, 0), clean, font=font, stroke_width=stroke_width)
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
    text = _sanitize_overlay_text(text)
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
        draw.rectangle([0, theme.top_bar_height - 7, theme.width, theme.top_bar_height], fill=acc_rgba)
        # Localized broadcast top channel micro-badge (JP deep-navy/crimson vs KR obsidian/gold)
        is_jp_palette = (theme.bar_bg_color or "").upper() == "#0D1120"
        tag_text = "ハニージャム爆笑" if is_jp_palette else "허니잼유머"
        tag_fg = (255, 255, 255, 255) if is_jp_palette else (14, 14, 18, 255)
        t_font = theme.load_font(26)
        t_bb = draw.textbbox((0, 0), tag_text, font=t_font)
        tw, th = t_bb[2] - t_bb[0], t_bb[3] - t_bb[1]
        pw, ph = tw + 38, th + 14
        px = (theme.width - pw) // 2
        py = 20
        draw.rounded_rectangle([px, py, px + pw, py + ph], radius=17, fill=acc_rgba)
        draw.text((px + 19 - t_bb[0], py + 7 - t_bb[1]), tag_text, font=t_font, fill=tag_fg)

    max_w = theme.width - 56
    font1 = _fit_font(draw, banner.line1, theme, max_width=max_w, start_size=84, min_size=48, stroke_width=6)
    font2 = _fit_font(draw, banner.line2, theme, max_width=max_w, start_size=84, min_size=48, stroke_width=6)

    bb1 = draw.textbbox((0, 0), banner.line1, font=font1, stroke_width=6)
    bb2 = draw.textbbox((0, 0), banner.line2, font=font2, stroke_width=6)
    w1, h1 = bb1[2] - bb1[0], bb1[3] - bb1[1]
    w2, h2 = bb2[2] - bb2[0], bb2[3] - bb2[1]
    line_gap = 22
    total_h = h1 + line_gap + h2
    top_floor = 82 if theme.stage_accent_color else 68
    avail_top = top_floor
    avail_bottom = theme.top_bar_height - 14
    start_y = max(avail_top, avail_top + (avail_bottom - avail_top - total_h) // 2)

    x1 = (theme.width - w1) // 2 - bb1[0]
    y1 = start_y - bb1[1]
    x2 = (theme.width - w2) // 2 - bb2[0]
    y2 = start_y + h1 + line_gap - bb2[1]
    _draw_stroked_text_with_shadow(
        canvas,
        (x1, y1),
        banner.line1,
        font1,
        fill_rgba=parse_hex_rgba(banner.line1_color),
        stroke_width=6,
        stroke_rgba=(0, 0, 0, 255),
        shadow_offset=(0, 6),
        shadow_blur=7,
    )
    _draw_stroked_text_with_shadow(
        canvas,
        (x2, y2),
        banner.line2,
        font2,
        fill_rgba=parse_hex_rgba(banner.line2_color),
        stroke_width=6,
        stroke_rgba=(0, 0, 0, 255),
        shadow_offset=(0, 6),
        shadow_blur=7,
    )


def _draw_bottom_credit_bar(canvas: Image.Image, credit: CreditInfo, theme: ShortsTheme) -> None:
    draw = ImageDraw.Draw(canvas)
    bar_y = theme.height - theme.bottom_bar_height
    bg_rgba = parse_hex_rgba(theme.bar_bg_color or "#000000")
    draw.rectangle([0, bar_y, theme.width, theme.height], fill=bg_rgba)
    if theme.stage_accent_color:
        acc_rgb = parse_hex_rgba(theme.stage_accent_color)[:3]
        draw.rectangle([0, bar_y, theme.width, bar_y + 5], fill=(*acc_rgb, 185))

    label = credit.display_text.strip() or (
        f"Source: {credit.platform} {credit.creator_handle}".strip()
    )
    if not label:
        return

    font = _fit_font(draw, label, theme, max_width=theme.width - 140, start_size=30, min_size=22)
    bb = draw.textbbox((0, 0), label, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pad_x, pad_y = 26, 11
    pill_h = th + pad_y * 2
    tx = (theme.width - tw) // 2
    if theme.bottom_bar_height <= 180:
        # Cleanly center credit pill inside compact bottom bar with zero dead space
        pill_y0 = bar_y + max(14, (theme.bottom_bar_height - pill_h) // 2)
    else:
        pill_y0 = bar_y + 26
    ty = pill_y0 + pad_y
    draw.rounded_rectangle(
        [tx - pad_x, pill_y0, tx + tw + pad_x, pill_y0 + pill_h],
        radius=22,
        fill=(24, 28, 44, 235),
        outline=(118, 126, 152, 200),
        width=2,
    )
    draw.text((tx - bb[0], ty - bb[1]), label, font=font, fill=(232, 236, 246, 245))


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
    bb = draw.textbbox((0, 0), badge_text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    bx, by = 44, theme.stage_y + 34
    icon_w = 28
    pad_y = 14
    pill_w = icon_w + 16 + tw + 40
    pill_h = th + pad_y * 2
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
    draw.text((bx + 20 + icon_w + 14 - bb[0], by + pad_y - bb[1]), badge_text, font=font, fill=accent)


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
    # Pull tip slightly short of target center so the subject stays clearly visible
    tip_pullback = 20
    tx = int(tx - tip_pullback * math.cos(angle))
    ty = int(ty - tip_pullback * math.sin(angle))
    head_len = 44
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
        font = theme.load_font(40)
        bb = draw.textbbox((0, 0), fx.label, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        pad_x, pad_y = 24, 14
        pill_w, pill_h = tw + pad_x * 2, th + pad_y * 2
        lx = max(36, min(theme.width - pill_w - 36, sx - pill_w // 2))
        if dy > 0:
            # Arrow points upward from (sx, sy); place label cleanly BELOW tail so shaft is never covered
            ly = min(theme.stage_y + theme.stage_height - pill_h - 320, sy + 16)
        else:
            # Arrow points downward from (sx, sy); place label cleanly ABOVE tail
            ly = max(theme.stage_y + 24, sy - pill_h - 16)
        draw.rounded_rectangle(
            [lx, ly, lx + pill_w, ly + pill_h],
            radius=18,
            fill=(12, 12, 18, 238),
            outline=color,
            width=4,
        )
        draw.text((lx + pad_x - bb[0], ly + pad_y - bb[1]), fx.label, font=font, fill=color)


def _draw_thought_bubble(canvas: Image.Image, fx: VisualEffect, theme: ShortsTheme) -> None:
    if not fx.label:
        return
    draw = ImageDraw.Draw(canvas)
    anchor_x, anchor_y = _stage_point(theme, fx.target_x, fx.target_y)
    font = _fit_font(draw, fx.label, theme, max_width=460, start_size=40, min_size=28)
    bb = draw.textbbox((0, 0), fx.label, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]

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
    draw.text((bx + pad_x - bb[0], by + pad_y - bb[1]), fx.label, font=font, fill=(18, 18, 24, 255))


def _draw_reaction_badge(canvas: Image.Image, fx: VisualEffect, theme: ShortsTheme) -> None:
    if not fx.label:
        return
    badge_color = parse_hex_rgba(fx.color)
    tmp = Image.new("RGBA", (540, 200), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)
    font = theme.load_font(44)
    bb = td.textbbox((0, 0), fx.label, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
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
    td.text((x0 + pad_x - bb[0], y0 + pad_y - bb[1]), fx.label, font=font, fill=badge_color)

    rotated = tmp.rotate(-9, resample=Image.Resampling.BICUBIC, expand=True)
    cx, cy = _stage_point(theme, fx.target_x, fx.target_y)
    px = max(24, min(theme.width - rotated.width - 24, cx - rotated.width // 2))
    py = max(theme.stage_y + 18, min(theme.stage_y + 320, cy - rotated.height // 2))
    canvas.alpha_composite(rotated, (px, py))


def _draw_subtitle(
    canvas: Image.Image,
    beat: Beat,
    theme: ShortsTheme,
    subtitle_override: str | None = None,
) -> None:
    text = (subtitle_override if subtitle_override is not None else beat.subtitle_text or "").strip()
    if not text:
        return

    lines = wrap_korean_lines(text, max_chars_per_line=15, max_lines=2)
    if not lines:
        return

    bg_rgb = parse_hex_rgba(theme.bar_bg_color or "#0A0C16")[:3]
    # 1) Smooth studio lower-third cinema veil seamlessly anchoring subtitles onto a spotless dark backdrop
    veil_frac = 0.635
    veil_top = theme.stage_y + int(theme.stage_height * veil_frac)
    veil_bottom = theme.stage_y + theme.stage_height
    veil_h = max(1, veil_bottom - veil_top)
    veil = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    vd = ImageDraw.Draw(veil)
    for dy_px in range(veil_h):
        frac = dy_px / veil_h
        # Smooth ease-out curve reaching full studio opacity by 24% of the lower band
        t = min(1.0, frac / 0.24)
        alpha = int(round(255 * (t * t * (3.0 - 2.0 * t))))
        vd.line([(0, veil_top + dy_px), (theme.width, veil_top + dy_px)], fill=(*bg_rgb, alpha))
    canvas.alpha_composite(veil)

    draw = ImageDraw.Draw(canvas)
    fill_rgba = parse_hex_rgba(theme.color_for_role(beat.role))
    # Keep generous symmetrical safe margins clear of YouTube Shorts right-side action buttons
    safe_max_w = theme.width - 200
    font_size = 76 if len(lines) == 1 else 70
    stroke_w = 10
    fonts = [
        _fit_font(draw, ln, theme, max_width=safe_max_w, start_size=font_size, min_size=44, stroke_width=stroke_w)
        for ln in lines
    ]

    bboxes = [draw.textbbox((0, 0), ln, font=f, stroke_width=stroke_w) for ln, f in zip(lines, fonts)]
    sizes = [(bb[2] - bb[0], bb[3] - bb[1]) for bb in bboxes]
    gap = 20
    total_h = sum(h for _, h in sizes) + gap * (len(lines) - 1)
    y_top = theme.subtitle_y - total_h // 2

    # Always symmetrically dead-center on canvas (with safe_max_w guaranteeing right-edge UI clearance)
    center_x = theme.width // 2

    # Compute exact ink positions & exact combined ink bounding box for symmetrical pill centering
    placements: list[tuple[str, Any, int, int]] = []
    ink_x0, ink_y0 = theme.width, theme.height
    ink_x1, ink_y1 = 0, 0
    y_cursor = y_top
    for ln, f, bb, (w, h) in zip(lines, fonts, bboxes, sizes):
        px = (center_x - w // 2) - bb[0]
        py = y_cursor - bb[1]
        placements.append((ln, f, px, py))
        actual_bb = draw.textbbox((px, py), ln, font=f, stroke_width=stroke_w)
        ink_x0 = min(ink_x0, actual_bb[0])
        ink_y0 = min(ink_y0, actual_bb[1])
        ink_x1 = max(ink_x1, actual_bb[2])
        ink_y1 = max(ink_y1, actual_bb[3])
        y_cursor += h + gap

    # Clean dark rounded broadcast telop pill symmetrically fitted around exact glyph ink
    pad_x, pad_y = 42, 22
    half_w = max(center_x - ink_x0, ink_x1 - center_x) + pad_x
    half_w = min(half_w, (theme.width // 2) - 56)
    box_x0 = center_x - half_w
    box_x1 = center_x + half_w
    box_y0 = ink_y0 - pad_y
    box_y1 = ink_y1 + pad_y
    plate = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    pd = ImageDraw.Draw(plate)
    pd.rounded_rectangle(
        [box_x0 + 4, box_y0 + 7, box_x1 + 4, box_y1 + 7],
        radius=28,
        fill=(0, 0, 0, 150),
    )
    pd.rounded_rectangle(
        [box_x0, box_y0, box_x1, box_y1],
        radius=28,
        fill=(10, 14, 26, 236),
        outline=(228, 236, 252, 145),
        width=3,
    )
    canvas.alpha_composite(plate)

    for ln, f, px, py in placements:
        _draw_stroked_text_with_shadow(
            canvas,
            (px, py),
            ln,
            f,
            fill_rgba=fill_rgba,
            stroke_width=stroke_w,
            stroke_rgba=(0, 0, 0, 255),
            shadow_offset=(0, 6),
            shadow_blur=8,
        )


def render_beat_overlay_png(
    output_path: str | Path,
    banner: TopBanner,
    credit: CreditInfo,
    beat: Beat,
    theme: ShortsTheme,
    include_freeze_fx: bool = False,
    subtitle_override: str | None = None,
    include_effects: bool = True,
) -> Path:
    """Render a full 1080x1920 RGBA overlay PNG for a beat or timed subtitle chunk."""
    canvas = Image.new("RGBA", (theme.width, theme.height), (0, 0, 0, 0))

    # 1) Visual effects inside the video stage (drawn underneath banners & captions)
    if include_effects:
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

    # 3) Speaker-colored lower-middle caption (supports per-chunk dynamic rapid-fire text)
    _draw_subtitle(canvas, beat, theme, subtitle_override=subtitle_override)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, format="PNG")
    return out
