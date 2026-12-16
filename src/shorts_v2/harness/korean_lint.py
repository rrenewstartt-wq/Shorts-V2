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

        for ck_idx, chunk in enumerate(beat.subtitle_chunks, start=1):
            if chunk.strip():
                all_issues.extend(
                    lint_korean_text(
                        chunk,
                        location=f"beat_{beat.index:02d}.subtitle_chunk_{ck_idx}",
                    ).issues
                )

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
_HANGUL_LEAK_RE = re.compile(r"[\uAC00-\uD7A3\u3131-\u3163\u1100-\u11FF]+")
_BROKEN_GLYPH_RE = re.compile(r"[\uFFFD\u25A1\u25A0]")
_NON_BMP_EMOJI_RE = re.compile(r"[\U00010000-\U0010FFFF]")

JAPANESE_CLICHE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(こんにちは|こんばんは|チャンネル登録|高評価お願い|本日の動画|この動画は|本日は.*ご紹介)"),
        "일본 쇼츠에서는 인사·구독 유도·설명투 도입을 제거하고 0.5초 만에 상황 반전과 츳코미로 바로 들어가세요.",
    ),
]

JAPANESE_CALQUE_AND_TRANSLATIONESE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"(強制年次|年次角|退社角|魂が家出|国を失った目|横の水|縦の水)"),
        "한국어·영어 표현의 부자연스러운 직역입니다. 일본 네이티브 표현(`強制有給`, `退職確定`, `魂が抜けた`, `絶望の目` 등)으로 고쳐 쓰세요.",
    ),
    (
        re.compile(r"(一人の男が|ある男性が|ある女性が|あなたは知っていますか|することができます|することになります)"),
        "딱딱한 번역투/교과서체 일본어입니다. 자연스러운 일본 구어체·예능 츳코미 말투로 바꾸세요.",
    ),
    (
        re.compile(r"(?:彼女|彼|先生|上司|会議室|みんな|会場|スタジオ)(?:まで|も|が|じゅうが)?(?:大?爆笑に?)?崩壊"),
        "한국어 '붕괴/초토화'의 부자연스러운 직역입니다. 일본어에서 웃음이 터질 때는 `腹筋崩壊`(복근 붕괴) 또는 `大爆笑`/`吹き出す`/`爆笑の渦`를 쓰세요.",
    ),
    (
        re.compile(r"(神表情|神分離|神コント|神ダイブ)"),
        "한국어 '갓-' 식의 과도한 직역 조어(`神〇〇`)입니다. `絶妙な表情`, `完璧なコント`, `スーパーセーブ` 등 자연스러운 일본어로 바꾸세요.",
    ),
    (
        re.compile(r"勤務中で(?![きくけこ])"),
        "일본어 조사(`てにをは`) 오류입니다. `勤務中で` 대신 `勤務中に` 또는 `勤務中なのに`로 고치세요.",
    ),
    (
        re.compile(r"目玉だけ"),
        "`目玉`(눈알)은 귀여운·코믹한 상황에서 기괴한 어감을 줍니다. `目だけ` 또는 `視線だけ`로 고치세요.",
    ),
    (
        re.compile(r"定住され"),
        "`定住`(정주/이주)는 벌레·나비가 앉는 상황에 어색합니다. `居座られ` 또는 `そのまま止まられ`로 고치세요.",
    ),
    (
        re.compile(r"露骨に病む"),
        "`病む`는 우울증/멘탈 붕괴 뉘앙스라 목욕을 싫어하는 강아지에게 어색합니다. `わかりやすく落ち込む` 또는 `露骨にへこむ`로 고치세요.",
    ),
    (
        re.compile(r"(?:すぎ|過ぎ)て[^。！？!?]{0,50}(?:すぎ|過ぎ)"),
        "한 문장 안에 `〜すぎて〜すぎ`가 이중 중복된 비문/어색한 표현입니다. 앞이나 뒤 중 하나를 다른 강조 표현(`マジで`, `完全に`, `とんでもなく`)으로 바꾸세요.",
    ),
    (
        re.compile(r"(?:笑いました|笑える|笑えます|笑っちゃいます|爆笑|草)[wｗ]+"),
        "`笑いましたw` / `爆笑w`처럼 '웃다'와 `w`가 의미 중복된 부자연스러운 표기입니다. 뒤의 `w`를 제거하고 `！` 등으로 깔끔하게 마무리하세요.",
    ),
]

# Spoken TTS artifacts inside Japanese narration_text (catches BOTH single 'w'/'ｗ' and multi 'www')
_JA_TTS_ARTIFACT_RE = re.compile(
    r"(https?://\S+|\[[^\]]+\]|【[^】]+】|#[A-Za-z0-9_\u3040-\u30FF\u4E00-\u9FFF]+|"
    r"(?<![A-Za-z0-9])[wｗ]+(?![A-Za-z0-9])|笑笑|ㅋ{2,}|ㅎ{2,}|;{2,}|\^{2,}|→|※)"
)

# Irregular Japanese digit + counter traps where TTS engines often misread kun'yomi vs on'yomi (e.g. 5皿 -> ごくさら)
_JA_TTS_COUNTER_TRAP_RE = re.compile(r"[0-9０-９]+(皿|人|日|つ|往復|本足|匹|羽|軒)")

# Rare/ambiguous kanji compounds that cross-lingual VoxCPM2 tends to misread unless `tts_reading_override` handles them
_JA_TTS_MISREAD_KANJI_RE = re.compile(r"(貸切|別犬|豹変|一匹[、,\s]*二匹|二匹[、,\s]*三匹)")

# Raw hiragana TTS workarounds accidentally left in viewer-facing `narration_text` instead of `tts_reading_override`
_JA_TTS_KANA_WORKAROUND_LEAK_RE = re.compile(r"(まふゆ|みずあび|まっぷたつ|いっぴき|はっぴき|すこしととのえる)")

_JA_BAD_LINE_START_RE = re.compile(r"^[。、！？!?,.)）\]】ーっッゃゅょャュョ]|^(は|が|を|に|で|と|の|も|へ)$")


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
    check_line_breaks: bool = False,
    check_rendered_emoji: bool = False,
    max_line_chars: int = 20,
) -> KoreanLocalizationLintReport:
    """Strict Japanese QA linter: Hangul leaks, broken glyphs, KR/EN translationese, clichés, TTS hazards, line wraps."""
    issues: list[KoreanLintIssue] = []
    s = (text or "").strip()
    if not s:
        return KoreanLocalizationLintReport(passed=True)

    # 1) Korean Hangul leak check (critical for non-Japanese-speaking producers!)
    for m in _HANGUL_LEAK_RE.finditer(s):
        issues.append(
            KoreanLintIssue(
                location=location,
                category="hangul_leak",
                matched_text=m.group(0),
                remediation=(
                    f"일본어판 텍스트에 한글('{m.group(0)}')이 혼입되었습니다. "
                    "100% 자연스러운 일본어로 전면 교체하세요."
                ),
            )
        )

    # 2) Mojibake / broken tofu glyph check (+ non-BMP emoji guard on rendered surfaces)
    for m in _BROKEN_GLYPH_RE.finditer(s):
        issues.append(
            KoreanLintIssue(
                location=location,
                category="broken_glyph",
                matched_text=m.group(0),
                remediation="깨진 문자/두부 기호(□)가 포함되어 있습니다. 정상 일본어 문자로 수정하세요.",
            )
        )
    if check_rendered_emoji:
        for m in _NON_BMP_EMOJI_RE.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="broken_glyph",
                    matched_text=m.group(0),
                    remediation=(
                        f"화면 렌더링 폰트(NotoSansCJK)에서 두부(☒)로 깨질 수 있는 이모지('{m.group(0)}')가 "
                        "화면 텍스트에 포함되어 있습니다. 삭제하세요."
                    ),
                )
            )

    # 3) Japanese cliché openings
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

    # 4) Korean-to-Japanese literal calques & stiff translationese
    for pat, advice in JAPANESE_CALQUE_AND_TRANSLATIONESE_PATTERNS:
        for m in pat.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="translationese",
                    matched_text=m.group(0).strip(),
                    remediation=advice,
                )
            )

    # 5) Untranslated multi-word English phrases (exempting standard credit lines like 'Source: Imgur')
    if not location.startswith("credit") and not location.startswith("youtube.description"):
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
                            f"일본어 텍스트 안에 미번역 영문 구절('{phrase}')이 남아 있습니다. "
                            "자연스러운 일본어 츳코미 표현으로 완전히 로컬라이징하세요."
                        ),
                    )
                )

    # 6) Spoken TTS pronunciation & symbol hazards
    if check_tts_artifacts:
        for m in _JA_TTS_ARTIFACT_RE.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="tts_artifact",
                    matched_text=m.group(0).strip(),
                    remediation=(
                        f"일본어 음성 대본(`narration_text`)에 TTS가 어색하게 읽는 기호('{m.group(0).strip()}')가 있습니다. "
                        "화면 자막에만 남기고 음성 대본은 자연스럽게 발음 가능한 일본어 문장으로 작성하세요."
                    ),
                )
            )
        for m in _JA_TTS_COUNTER_TRAP_RE.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="tts_counter_trap",
                    matched_text=m.group(0),
                    remediation=(
                        f"일본어 TTS 오독 위험 숫자+조수사('{m.group(0)}')가 감지되었습니다. "
                        "한자/히라가나 표기(예: `五つ`, `ひとり`, `二往復`, `四本足`)로 바꿔 정확한 일본어 발음을 보장하세요."
                    ),
                )
            )
        for m in _JA_TTS_MISREAD_KANJI_RE.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="tts_counter_trap",
                    matched_text=m.group(0),
                    remediation=(
                        f"일본어 VoxCPM2 오독 위험 한자어('{m.group(0)}')가 감지되었습니다. "
                        "자연스러운 구어체로 바꾸거나 `beat.tts_reading_override`로 발음 전용 히라가나를 분리하세요."
                    ),
                )
            )
        for m in _JA_TTS_KANA_WORKAROUND_LEAK_RE.finditer(s):
            issues.append(
                KoreanLintIssue(
                    location=location,
                    category="tts_kana_workaround_leak",
                    matched_text=m.group(0),
                    remediation=(
                        f"대본 원문(`narration_text`)에 TTS 우회용 히라가나('{m.group(0)}')가 노출되어 있습니다. "
                        "시청자/검수용 `narration_text`에는 자연스러운 한자(`真冬`, `水浴び`, `真っ二つ`, `一匹`, `八匹`, `少し整える`)를 쓰고 "
                        "발음 보정은 `beat.tts_reading_override` 또는 엔진 자동 사전(`JAPANESE_TTS_READING_OVERRIDES`)에 맡기세요."
                    ),
                )
            )

    # 7) On-screen mobile Japanese line-wrap hygiene
    if check_line_breaks:
        lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
        for idx, ln in enumerate(lines, start=1):
            if idx >= 2 and _JA_BAD_LINE_START_RE.search(ln):
                issues.append(
                    KoreanLintIssue(
                        location=f"{location}.line{idx}",
                        category="awkward_line_wrap",
                        matched_text=ln,
                        remediation=(
                            f"화면 자막 {idx}번째 줄이 문장부호 또는 단독 조사('{ln[:2]}')로 시작해 어색합니다. "
                            "의미 단위(문절) 기준으로 줄바꿈을 재조정하세요."
                        ),
                    )
                )
            if len(ln) > max_line_chars:
                issues.append(
                    KoreanLintIssue(
                        location=f"{location}.line{idx}",
                        category="line_too_long",
                        matched_text=ln,
                        remediation=(
                            f"화면 텍스트 한 줄 길이({len(ln)}자)가 모바일 권장 상한({max_line_chars}자)을 초과했습니다. "
                            "더 간결하게 줄이거나 2줄로 균형 있게 나누세요."
                        ),
                    )
                )

    calque_count = sum(
        1
        for it in issues
        if it.category in ("english_calque", "translationese", "untranslated_english", "hangul_leak")
    )
    return KoreanLocalizationLintReport(
        passed=(len(issues) == 0),
        calque_count=calque_count,
        issues=issues,
    )


_JA_KAMI_CLICHE_RE = re.compile(r"神(?:回|レベル|対応|業|展開|ドッキリ|ワザ|技|反応|表情|分離|コント|ダイブ|タイミング)")
_JA_COURSE_CLICHE_RE = re.compile(r"[\u4E00-\u9FFF\u3040-\u30FF]{1,6}コース")
_JA_KAIWAI_CLICHE_RE = re.compile(r"[\u4E00-\u9FFF\u3040-\u30FF]{1,8}界隈")
_JA_REPEATED_ENDING_RE = re.compile(r"(ですよね|ですね|んです|すぎます|確定です|コースです)[。！？!?]*$")


def _lint_japanese_episode_cliches(plan: EpisodePlan) -> list[KoreanLintIssue]:
    """Catch episode-wide AI cliché fatigue across distinct slots (banner + each beat) and monotonous endings."""
    issues: list[KoreanLintIssue] = []
    # Build per-slot blobs so echoing the exact same word in narration + synced subtitle of 1 beat counts once
    slot_blobs: list[str] = [f"{plan.top_banner.line1}\n{plan.top_banner.line2}"]
    for b in plan.beats:
        slot_blobs.append(
            "\n".join(
                [
                    b.narration_text,
                    b.subtitle_text,
                    *b.subtitle_chunks,
                    *(fx.label for fx in b.effects if fx.label.strip()),
                ]
            )
        )

    kami_slots = [m.group(0) for blob in slot_blobs if (m := _JA_KAMI_CLICHE_RE.search(blob))]
    if len(kami_slots) >= 3:
        issues.append(
            KoreanLintIssue(
                location="episode.cliche_density",
                category="cliche",
                matched_text=", ".join(kami_slots[:4]),
                remediation=(
                    f"한 편 안의 서로 다른 {len(kami_slots)}개 구간(배너/비트)에서 `神〇〇` 유행어가 중복되었습니다({', '.join(kami_slots[:4])}). "
                    "AI 번역·양산 채널 인상을 주므로 편당 1~2구간 이하로 줄이고 장면별 생생한 일본어 표현으로 다양화하세요."
                ),
            )
        )

    course_slots = [m.group(0) for blob in slot_blobs if (m := _JA_COURSE_CLICHE_RE.search(blob))]
    if len(course_slots) >= 2:
        issues.append(
            KoreanLintIssue(
                location="episode.cliche_density",
                category="cliche",
                matched_text=", ".join(course_slots[:3]),
                remediation=(
                    f"한 편 안의 서로 다른 {len(course_slots)}개 구간에서 `〇〇コース` 패턴이 중복되었습니다({', '.join(course_slots[:3])}). "
                    "편당 최대 1회만 허용하며, 다른 구간은 직관적인 리액션으로 변주하세요."
                ),
            )
        )

    kaiwai_slots = [m.group(0) for blob in slot_blobs if (m := _JA_KAIWAI_CLICHE_RE.search(blob))]
    if len(kaiwai_slots) >= 2:
        issues.append(
            KoreanLintIssue(
                location="episode.cliche_density",
                category="cliche",
                matched_text=", ".join(kaiwai_slots[:3]),
                remediation=(
                    f"한 편 안의 서로 다른 {len(kaiwai_slots)}개 구간에서 `〇〇界隈` 밈이 중복되었습니다({', '.join(kaiwai_slots[:3])}). "
                    "유행어 남발을 피해 편당 최대 1회만 사용하세요."
                ),
            )
        )

    if len(plan.beats) >= 5:
        ending_counts: dict[str, int] = {}
        for b in plan.beats:
            m = _JA_REPEATED_ENDING_RE.search(b.narration_text.strip())
            if m:
                tag = m.group(1)
                ending_counts[tag] = ending_counts.get(tag, 0) + 1
        for tag, cnt in ending_counts.items():
            if cnt >= 4:
                issues.append(
                    KoreanLintIssue(
                        location="episode.ending_monotony",
                        category="cliche",
                        matched_text=f"〜{tag} × {cnt}beats",
                        remediation=(
                            f"내레이션 {len(plan.beats)}개 비트 중 {cnt}개가 동일한 어미(`〜{tag}`)로 끝나 단조롭습니다. "
                            "체언 종결, 감탄형, 질문형, 반말 속마음 등을 섞어 일본 예능 특유의 템포를 살리세요."
                        ),
                    )
                )

    return issues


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
        lint_japanese_text(
            f"{plan.top_banner.line1}\n{plan.top_banner.line2}",
            location="top_banner",
            check_line_breaks=True,
            check_rendered_emoji=True,
            max_line_chars=17,
        ).issues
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
            lint_japanese_text(
                beat.subtitle_text,
                location=f"beat_{beat.index:02d}.subtitle",
                check_line_breaks=True,
                check_rendered_emoji=True,
                max_line_chars=20,
            ).issues
        )
        for ck_idx, chunk in enumerate(beat.subtitle_chunks, start=1):
            if chunk.strip():
                all_issues.extend(
                    lint_japanese_text(
                        chunk,
                        location=f"beat_{beat.index:02d}.subtitle_chunk_{ck_idx}",
                        check_line_breaks=True,
                        check_rendered_emoji=True,
                        max_line_chars=17,
                    ).issues
                )
        for fx_idx, fx in enumerate(beat.effects, start=1):
            if fx.label.strip():
                all_issues.extend(
                    lint_japanese_text(
                        fx.label,
                        location=f"beat_{beat.index:02d}.fx_{fx_idx}",
                        check_line_breaks=True,
                        check_rendered_emoji=True,
                        max_line_chars=16,
                    ).issues
                )
    if plan.credit.display_text.strip():
        all_issues.extend(
            lint_japanese_text(
                plan.credit.display_text,
                location="credit.display_text",
                check_rendered_emoji=True,
            ).issues
        )
    if plan.youtube.title.strip():
        all_issues.extend(lint_japanese_text(plan.youtube.title, location="youtube.title").issues)
    if plan.youtube.description.strip():
        all_issues.extend(lint_japanese_text(plan.youtube.description, location="youtube.description").issues)
    if plan.youtube.pinned_comment.strip():
        all_issues.extend(lint_japanese_text(plan.youtube.pinned_comment, location="youtube.pinned_comment").issues)

    all_issues.extend(_lint_japanese_episode_cliches(plan))

    calque_count = sum(
        1
        for it in all_issues
        if it.category in ("english_calque", "translationese", "untranslated_english", "hangul_leak")
    )
    return KoreanLocalizationLintReport(
        passed=(len(all_issues) == 0),
        calque_count=calque_count,
        issues=all_issues,
    )


