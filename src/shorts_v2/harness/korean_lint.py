"""Deterministic Korean native localization, anti-calque, and TTS readability linter.

Catches defects BEFORE voice cloning or video rendering:
1. Literal English-meme calques / unnatural Korean expressions (e.g. '가로 물', '세로 물', '수평 물', '수직 물').
2. Stiff translationese pronouns & documentary phrasing ('당신은', '그것은', '한 남성이', '이 영상은').
3. Untranslated multi-word English phrases accidentally left inside Korean narration or subtitles.
4. Cliché channel greetings / begging ('안녕하세요', '구독과 좋아요').
5. Unspeakable artifacts in TTS narration (raw URLs, stage brackets `[...]`).
"""

from __future__ import annotations

import re
from pydantic import BaseModel, Field

from shorts_v2.models import EpisodePlan


class KoreanLintIssue(BaseModel):
    location: str
    category: str  # "english_calque" | "translationese" | "untranslated_english" | "cliche" | "tts_artifact"
    matched_text: str
    remediation: str


class KoreanLocalizationLintReport(BaseModel):
    passed: bool
    calque_count: int = 0
    issues: list[KoreanLintIssue] = Field(default_factory=list)


# 1) Literal English-meme spatial/idiom calques Koreans would ask "이게 무슨 말이야?" about
ENGLISH_MEME_CALQUE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(가로\s*물|세로\s*물|수평\s*물|수직\s*물|수평의\s*물|수직의\s*물)"),
        "영어 'horizontal/vertical water'의 어색한 직역입니다. '흙탕물/강물 vs 샤워기 물'처럼 한국 시청자가 즉시 이해하는 상황 표현으로 초월번역하세요.",
    ),
    (
        re.compile(r"(?<![가-힣A-Za-z0-9])(그것은|그것이|그녀는|그는|그들은|당신은|당신의)(?=\s)"),
        "영어 대명사 직역투('그는/그녀는/그것은/당신은')입니다. 한국어 구어체 주어('주인공이', '이 강아지가', '여러분은')나 주어 생략으로 고치세요.",
    ),
    (
        re.compile(r"(?<![가-힣A-Za-z0-9])(한\s*남성이|한\s*여성이|이\s*영상은|이\s*비디오는|말\s*그대로\s+\S|하는\s*것처럼\s*보|인\s*것처럼\s*보)"),
        "건조한 번역투/중계투 표현입니다. 한국 유튜브 쇼츠 특유의 찰진 구어체 해설로 고치세요.",
    ),
    (
        re.compile(r"(무료\s*후진\s*세차|거꾸로\s*세차|반대\s*세차)"),
        "영문 밈 직역입니다. 한국 시청자가 직관적으로 웃을 수 있는 표현으로 의역하세요.",
    ),
    (
        re.compile(
            r"(두\s*번째\s*생각|즉각적인\s*후회|카르마를\s*얻|업보를\s*받았다"
            r"|내\s*맥주\s*잡아|내\s*맥주를\s*들고|요리하게\s*놔둬"
            r"|단일\s*뇌세포|한\s*개의\s*뇌세포|내\s*눈을\s*믿을\s*수\s*없)"
        ),
        "영문 관용구/밈('second thoughts', 'instant regret', 'hold my beer', 'let him cook', 'one brain cell') 직역입니다. 한국 시청자가 바로 웃는 구어체로 초월번역하세요.",
    ),
]

CLICHE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(?<![가-힣A-Za-z0-9])(안녕하세요|구독과\s*좋아요|이번\s*영상에서는|오늘은\s+\S)"),
        "상투적 인사/구독 구걸 표현을 삭제하고 0.5초 만에 본론 반전으로 시작하세요.",
    ),
]

# Allowed short English abbreviations/brands naturally used in Korean Shorts
_ALLOWED_SHORT_ENGLISH = {
    "vs", "ok", "ai", "off", "on", "cctv", "suv", "ufo", "dna", "bgm", "sns",
    "vip", "dm", "mbti", "iq", "kfc", "mcd", "bmw", "fps", "hd", "4k", "tv",
    "pc", "cf", "mv", "pd", "mc", "mvp", "ko", "ng", "as", "ceo", "la", "ny",
    "usa", "uk", "top", "best", "pro", "max", "mini", "vs.", "shorts",
}

# Detect 2+ consecutive English words (including short words like 'My', 'in', 'to') left untranslated
_UNTRANSLATED_ENGLISH_RE = re.compile(r"\b([A-Za-z]{2,}(?:\s+[A-Za-z]{2,})+)\b")

_TTS_ARTIFACT_RE = re.compile(r"(https?://\S+|\[[^\]]+\]|ㅋ{2,}|ㅎ{2,}|ㅠ{2,}|ㅜ{2,}|ㄷ{2,}|;{2,})")


def lint_korean_text(
    text: str,
    location: str = "text",
    check_tts_artifacts: bool = False,
) -> KoreanLocalizationLintReport:
    """Lint a single Korean text snippet (banner, hook, narration, or subtitle) for calques & translationese."""
    issues: list[KoreanLintIssue] = []
    s = (text or "").strip()
    if not s:
        return KoreanLocalizationLintReport(passed=True)

    for pat, advice in ENGLISH_MEME_CALQUE_PATTERNS:
        for m in pat.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="english_calque",
                    matched_text=m.group(0).strip(),
                    remediation=advice,
                )
            )

    for pat, advice in CLICHE_PATTERNS:
        for m in pat.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="cliche",
                    matched_text=m.group(0).strip(),
                    remediation=advice,
                )
            )

    for m in _UNTRANSLATED_ENGLISH_RE.finditer(s):
        phrase = m.group(1).strip()
        words = [w.lower().strip(".,!?") for w in phrase.split()]
        if any(len(w) >= 3 and w not in _ALLOWED_SHORT_ENGLISH for w in words):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="untranslated_english",
                    matched_text=phrase,
                    remediation=(
                        f"한국어 대사/자막 안에 번역되지 않은 영문 구절('{phrase}')이 남아 있습니다. "
                        "자연스러운 한국어 구어체로 완전히 의역하세요."
                    ),
                )
            )

    if check_tts_artifacts:
        for m in _TTS_ARTIFACT_RE.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="tts_artifact",
                    matched_text=m.group(0).strip(),
                    remediation=(
                        "TTS 음성 대사(`narration_text`) 안에 읽을 수 없는 기호/채팅체(`ㅋㅋ`, `;;`, URL, `[지문]`)가 포함되어 있습니다. "
                        "자막(`subtitle_text`)에만 넣고, 음성 대사는 자연스럽게 말로 읽는 문장으로만 쓰세요."
                    ),
                )
            )

    calque_count = sum(
        1 for it in issues if it.category in ("english_calque", "translationese", "untranslated_english")
    )
    return KoreanLocalizationLintReport(
        passed=(len(issues) == 0),
        calque_count=calque_count,
        issues=issues,
    )


def lint_korean_script(plan: EpisodePlan) -> KoreanLocalizationLintReport:
    """Lint the entire EpisodePlan (banner, beats' narration/subtitles/effects, and YouTube copy)."""
    all_issues: list[KoreanLintIssue] = []

    banner_rep = lint_korean_text(
        f"{plan.top_banner.line1} {plan.top_banner.line2}",
        location="top_banner",
    )
    all_issues.extend(banner_rep.issues)

    for beat in plan.beats:
        narr_rep = lint_korean_text(
            beat.narration_text,
            location=f"beat_{beat.index:02d}.narration",
            check_tts_artifacts=True,
        )
        all_issues.extend(narr_rep.issues)

        sub_rep = lint_korean_text(
            beat.subtitle_text,
            location=f"beat_{beat.index:02d}.subtitle",
        )
        all_issues.extend(sub_rep.issues)

        for fx_idx, fx in enumerate(beat.effects, start=1):
            if fx.label.strip():
                fx_rep = lint_korean_text(
                    fx.label,
                    location=f"beat_{beat.index:02d}.fx_{fx_idx}",
                )
                all_issues.extend(fx_rep.issues)

    if plan.youtube.title.strip():
        all_issues.extend(lint_korean_text(plan.youtube.title, location="youtube.title").issues)
    if plan.youtube.pinned_comment.strip():
        all_issues.extend(
            lint_korean_text(plan.youtube.pinned_comment, location="youtube.pinned_comment").issues
        )

    calque_count = sum(
        1 for it in all_issues if it.category in ("english_calque", "translationese", "untranslated_english")
    )
    return KoreanLocalizationLintReport(
        passed=(len(all_issues) == 0),
        calque_count=calque_count,
        issues=all_issues,
    )


# ---------------------------------------------------------------------------
# Bilingual Localization Lint Support (ko + ja)
# ---------------------------------------------------------------------------

_JAPANESE_KANA_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")

JAPANESE_CLICHE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(こんにちは|こんばんは|チャンネル登録|高評価お願い|本日の動画|この動画は)"),
        "日本のショート動画では挨拶・登録お願い・説明口調を省き、0.5秒でオチやツッコミから入ってください。",
    ),
]

_JA_TTS_ARTIFACT_RE = re.compile(r"(https?://\S+|\[[^\]]+\]|w{2,}|ㅋ{2,}|ㅎ{2,}|;{2,})")


def detect_text_language(text: str, default_language: str = "ko") -> str:
    """Detect whether a Short's copy is Japanese ('ja') or Korean ('ko')."""
    if default_language == "ja":
        return "ja"
    if _JAPANESE_KANA_RE.search(text or ""):
        return "ja"
    return "ko"


def detect_plan_language(plan: EpisodePlan, default_language: str = "ko") -> str:
    """Detect whether an EpisodePlan is written in Japanese ('ja') or Korean ('ko')."""
    if default_language == "ja":
        return "ja"
    sample = " ".join(
        [
            plan.top_banner.line1,
            plan.top_banner.line2,
            *(b.narration_text for b in plan.beats[:3]),
            *(b.subtitle_text for b in plan.beats[:3]),
        ]
    )
    return detect_text_language(sample, default_language=default_language)


def lint_japanese_text(
    text: str,
    location: str = "text",
    check_tts_artifacts: bool = False,
) -> KoreanLocalizationLintReport:
    """Lint Japanese Shorts copy for cliché openings, untranslated multi-word English, and TTS artifacts."""
    issues: list[KoreanLintIssue] = []
    s = (text or "").strip()
    if not s:
        return KoreanLocalizationLintReport(passed=True)

    for pat, advice in JAPANESE_CLICHE_PATTERNS:
        for m in pat.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="cliche",
                    matched_text=m.group(0).strip(),
                    remediation=advice,
                )
            )

    for m in _UNTRANSLATED_ENGLISH_RE.finditer(s):
        phrase = m.group(1).strip()
        words = [w.lower().strip(".,!?") for w in phrase.split()]
        if any(len(w) >= 3 and w not in _ALLOWED_SHORT_ENGLISH for w in words):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="untranslated_english",
                    matched_text=phrase,
                    remediation=(
                        f"日本語テキスト内に未翻訳の英語フレーズ('{phrase}')が残っています。"
                        "自然な日本語のツッコミ表現にローカライズしてください。"
                    ),
                )
            )

    if check_tts_artifacts:
        for m in _JA_TTS_ARTIFACT_RE.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="tts_artifact",
                    matched_text=m.group(0).strip(),
                    remediation=(
                        "TTS音声台本(`narration_text`)に読めない記号(`www`, URL, `[ト書き]`)が含まれています。"
                        "字幕のみに残し、音声台本は自然に発音できる日本語で書いてください。"
                    ),
                )
            )

    calque_count = sum(1 for it in issues if it.category in ("english_calque", "untranslated_english"))
    return KoreanLocalizationLintReport(
        passed=(len(issues) == 0),
        calque_count=calque_count,
        issues=issues,
    )


def lint_text_localization(
    text: str,
    location: str = "text",
    check_tts_artifacts: bool = False,
    language: str = "ko",
) -> KoreanLocalizationLintReport:
    lang = detect_text_language(text, default_language=language)
    if lang == "ja":
        return lint_japanese_text(text, location=location, check_tts_artifacts=check_tts_artifacts)
    return lint_korean_text(text, location=location, check_tts_artifacts=check_tts_artifacts)


def lint_script_localization(
    plan: EpisodePlan,
    language: str = "ko",
) -> KoreanLocalizationLintReport:
    """Language-aware localization lint across the full EpisodePlan (supports `ko` and `ja`)."""
    lang = detect_plan_language(plan, default_language=language)
    if lang != "ja":
        return lint_korean_script(plan)

    all_issues: list[KoreanLintIssue] = []
    all_issues.extend(
        lint_japanese_text(f"{plan.top_banner.line1} {plan.top_banner.line2}", location="top_banner").issues
    )
    for beat in plan.beats:
        all_issues.extend(
            lint_japanese_text(
                beat.narration_text,
                location=f"beat_{beat.index:02d}.narration",
                check_tts_artifacts=True,
            ).issues
        )
        all_issues.extend(
            lint_japanese_text(beat.subtitle_text, location=f"beat_{beat.index:02d}.subtitle").issues
        )
        for fx_idx, fx in enumerate(beat.effects, start=1):
            if fx.label.strip():
                all_issues.extend(
                    lint_japanese_text(fx.label, location=f"beat_{beat.index:02d}.fx_{fx_idx}").issues
                )
    if plan.youtube.title.strip():
        all_issues.extend(lint_japanese_text(plan.youtube.title, location="youtube.title").issues)
    if plan.youtube.pinned_comment.strip():
        all_issues.extend(lint_japanese_text(plan.youtube.pinned_comment, location="youtube.pinned_comment").issues)

    calque_count = sum(1 for it in all_issues if it.category in ("english_calque", "untranslated_english"))
    return KoreanLocalizationLintReport(
        passed=(len(all_issues) == 0),
        calque_count=calque_count,
        issues=all_issues,
    )

