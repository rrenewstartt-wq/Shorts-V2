"""Korean text formatting, wrapping, syllable duration estimation, and slug helpers."""

from __future__ import annotations

import re
import unicodedata


def slugify(text: str, max_len: int = 48) -> str:
    """Create a filesystem-safe ASCII/alphanumeric slug."""
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", normalized).strip("-").lower()
    if not slug:
        slug = "episode"
    return slug[:max_len].strip("-")


def count_effective_chars(text: str) -> int:
    """Count non-whitespace characters for Korean narration/subtitle density metrics."""
    return len(re.sub(r"\s+", "", text or ""))


def estimate_korean_speech_duration(text: str, chars_per_sec: float = 6.2) -> float:
    """Estimate brisk Korean Shorts narration duration in seconds."""
    cleaned = (text or "").strip()
    if not cleaned:
        return 0.0
    # Strip stage brackets if any remain
    spoken = re.sub(r"\[[^\]]*\]", "", cleaned).strip()
    effective = count_effective_chars(spoken)
    if effective == 0:
        return 0.0
    punctuation_pauses = (
        spoken.count(".") * 0.10
        + spoken.count("!") * 0.10
        + spoken.count("?") * 0.12
        + spoken.count(",") * 0.06
        + spoken.count("…") * 0.14
    )
    return max(0.7, round(effective / chars_per_sec + punctuation_pauses, 2))


def wrap_korean_lines(text: str, max_chars_per_line: int = 16, max_lines: int = 2) -> list[str]:
    """Wrap Korean subtitle text cleanly into visually balanced lines without orphan words."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    if "\n" in (text or ""):
        raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        return raw_lines[:max_lines]

    if len(cleaned) <= max_chars_per_line:
        return [cleaned]

    words = cleaned.split(" ")
    if max_lines == 2 and len(words) == 1:
        # Spaceless Japanese/CJK: avoid ugly 1-2 char/punctuation orphans AND mid-word katakana/digit splits ("アイロ/ン")
        if len(cleaned) <= max_chars_per_line:
            return [cleaned]

        def _char_script(ch: str) -> str:
            cp = ord(ch)
            if 0x30A0 <= cp <= 0x30FF or ch == "ー":
                return "kata"
            if 0x3040 <= cp <= 0x309F:
                return "hira"
            if 0x4E00 <= cp <= 0x9FFF:
                return "kanji"
            if ch.isascii() and ch.isalnum():
                return "alnum"
            return "punct"

        mid = len(cleaned) // 2
        best_cut = mid
        best_score = 9999.0
        lo = max(4, mid - 5)
        hi = min(len(cleaned) - 3, mid + 6)
        for cut in range(lo, hi):
            left_ch = cleaned[cut - 1]
            right_ch = cleaned[cut]
            # Never start line 2 with closing punctuation or prolonged sound mark
            if right_ch in "！？!?。、…」』）ーっッゃゅょャュョ":
                continue
            # Never leave opening quote alone at end of line 1
            if left_ch in "「『（(":
                continue
            s_left = _char_script(left_ch)
            s_right = _char_script(right_ch)
            penalty = 0.0
            # Strongly forbid splitting inside a contiguous katakana word (e.g. アイロ|ン), number, or ASCII word
            if s_left == "kata" and s_right == "kata":
                penalty += 25.0
            elif s_left == "alnum" and s_right == "alnum":
                penalty += 25.0
            elif s_left == "kanji" and s_right == "kanji":
                penalty += 4.0
            # Prefer natural Japanese clause & particle boundaries
            if left_ch in "、。！？!?…・」』":
                penalty -= 6.0
            elif left_ch in "のがにをてはでもへ" and s_right != "hira":
                penalty -= 4.0
            elif s_left == "hira" and s_right in ("kanji", "kata"):
                penalty -= 2.5
            elif s_left == "kata" and s_right == "hira":
                penalty -= 1.5
            score = abs(cut - mid) * 1.1 + penalty
            if score < best_score:
                best_score = score
                best_cut = cut
        return [cleaned[:best_cut], cleaned[best_cut:]]

    if max_lines == 2 and len(words) >= 2:
        # Pick the split point minimizing line length imbalance while staying close to max_chars_per_line
        best_split = 1
        best_cost = float("inf")
        for idx in range(1, len(words)):
            left = " ".join(words[:idx])
            right = " ".join(words[idx:])
            overflow = max(0, len(left) - max_chars_per_line) + max(0, len(right) - max_chars_per_line)
            cost = overflow * 10 + abs(len(left) - len(right))
            if cost < best_cost:
                best_cost = cost
                best_split = idx
        return [" ".join(words[:best_split]), " ".join(words[best_split:])]

    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip() if current else word
        if len(candidate) <= max_chars_per_line:
            current = candidate
        else:
            if current:
                lines.append(current)
                current = word
            else:
                lines.append(word[:max_chars_per_line])
                current = word[max_chars_per_line:]
        if len(lines) >= max_lines - 1:
            break

    consumed_words = sum(len(ln.split(" ")) for ln in lines)
    if len(lines) >= max_lines - 1 and consumed_words < len(words):
        tail = " ".join(words[consumed_words:]).strip()
        if current and not tail.startswith(current):
            tail = f"{current} {tail}".strip()
        lines.append(tail)
    elif current:
        lines.append(current)

    return lines[:max_lines]


def format_srt_timestamp(seconds: float) -> str:
    """Convert seconds to standard SRT timestamp `HH:MM:SS,mmm`."""
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"
