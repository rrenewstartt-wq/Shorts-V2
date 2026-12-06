"""Single auditable registry of all TypeSafe Jev System One questions, rubrics, weights, and gate thresholds.

Follows TypeSafe craft rules:
- One observable judgment per question.
- Score criteria describe concrete situations (never bare numbers or relative degrees).
- Noul criteria specify concrete `true` and `false` situations.
- All thresholds and truth-table logic live transparently in code.
"""

from __future__ import annotations

from typing import Any

# ===========================================================================
# Gate 1A — Hook Team (`03_hook_lab`) Questions & Truth-Table Thresholds
# ===========================================================================

HOOK_THRESHOLDS = {
    "min_parity_score": 95.0,
    "min_winner_raw_score": 82.0,
    "min_want_to_watch_prob": 0.76,
    "min_zero_cliche_prob": 0.78,
    "min_h2h_prefer_click_pct": 70.0,
    "min_competing_candidates": 5,
}

HOOK_WEIGHTS = {
    "ht_scroll_stop_hook": 0.35,
    "ht_curiosity_gap": 0.30,
    "ht_comedy_punch": 0.20,
    "ht_want_to_watch": 0.15,
}

HOOK_QUESTIONS: dict[str, dict[str, Any]] = {
    "ht_scroll_stop_hook": {
        "type": "score",
        "instructions": (
            "Evaluate how strongly the 2-line Korean top banner (`top_banner.line1` + `top_banner.line2`) "
            "and 3-second opening hook (`opening_hook`) stop a Korean YouTube Shorts viewer from swiping away within 0.5 seconds."
        ),
        "criteria": [
            "Generic, boring, or greeting-style opening that a viewer swipes past immediately",
            "Clear topic description, but predictable with weak emotional tension or contrast",
            "Punchy, readable Korean hook with an intriguing twist setup that makes viewers pause",
            "Irresistible @해치웠나-level 0.5-second scroll-stopper with razor-sharp contrast, irony, or absurd premise",
        ],
    },
    "ht_curiosity_gap": {
        "type": "score",
        "instructions": (
            "How strong is the open curiosity loop created by `top_banner` and `opening_hook` "
            "making the viewer need to stay until the ending?"
        ),
        "criteria": [
            "No curiosity gap; gives away a flat statement or dry summary",
            "Mild curiosity, but the outcome feels easy to guess right away",
            "Clear setup-vs-outcome tension that pulls the viewer to watch the twist",
            "High-tension curiosity loop where the viewer genuinely cannot leave without seeing the payoff",
        ],
    },
    "ht_comedy_punch": {
        "type": "score",
        "instructions": (
            "Rate the natural Korean humor, wit, and internet-native conversational charm of `top_banner` and `opening_hook`."
        ),
        "criteria": [
            "Stiff, robotic, or literal English-to-Korean translation tone",
            "Grammatically natural Korean, but plain and lacking comedic voice",
            "Witty Korean phrasing with relatable humor or lively commentary personality",
            "Sharp, effortless Korean comedy cadence that immediately feels fun and charismatic",
        ],
    },
    "ht_want_to_watch": {
        "type": "noul",
        "instructions": (
            "As an ordinary Korean YouTube Shorts viewer scrolling for fun, would you genuinely think "
            "'보고 싶다' (want to watch this Short right now) after seeing `top_banner` and hearing `opening_hook`?"
        ),
        "criteria": {
            "true": "The banner and opening are immediately fun, intriguing, or absurd enough that a viewer stops scrolling and watches.",
            "false": "The banner or opening feels dull, clickbaity-empty, stiffly translated, or ignorable so the viewer swipes past.",
        },
    },
    "ht_zero_cliche_or_dry_translation": {
        "type": "noul",
        "instructions": (
            "Are `top_banner` and `opening_hook` completely free of greetings ('안녕하세요'), "
            "cliche begging ('구독과 좋아요'), stiff literal translation, and awkward English-meme calques "
            "(phrases that only make sense if you know the English pun, like '가로 물/세로 물')?"
        ),
        "criteria": {
            "true": "Starts straight in the middle of the fun/irony in 100% intuitive native Korean with zero greetings, dry translation, or English-pun calques.",
            "false": "Contains greetings, subscription begging, stiff literal translation, or awkward calques a Korean viewer would find confusing.",
        },
    },
}

HOOK_H2H_QUESTIONS: dict[str, dict[str, Any]] = {
    "h2h_prefer_click": {
        "type": "choice",
        "instructions": (
            "Compare `first_candidate` and `second_candidate` as competing Korean comedy YouTube Shorts openings "
            "(2-line top banner + first 3 seconds). Which one makes an ordinary Korean viewer more eager to stop scrolling and watch?"
        ),
        "criteria": {
            "first_candidate": "The first candidate has stronger 0.5-second scroll-stop pull, sharper curiosity, and funnier Korean phrasing.",
            "second_candidate": "The second candidate has stronger 0.5-second scroll-stop pull, sharper curiosity, and funnier Korean phrasing.",
        },
    }
}


# ===========================================================================
# Gate 1B — Script Team (`04_comedy_script`) 5-Scorer Questions & Thresholds
# ===========================================================================

SCRIPT_THRESHOLDS = {
    "min_parity_score": 95.0,
    "min_raw_grand_score": 82.0,
    "min_want_to_watch_prob": 0.72,
    "min_zero_dry_prob": 0.75,
    "min_native_intuition_prob": 0.80,
    "min_transformative_prob": 0.75,
    "min_h2h_win_pct": 75.0,
    "min_scorer_parity": 90.0,
}

SCRIPT_SCORER_GROUPS: dict[str, dict[str, Any]] = {
    "hook_banner_scorer": {
        "weight": 0.20,
        "questions": ("sc_hook_stop", "sc_banner_clarity"),
    },
    "humor_curiosity_scorer": {
        "weight": 0.25,
        "questions": ("sc_humor_punch", "sc_curiosity_payoff", "sc_korean_drip_flavor"),
    },
    "spoken_rhythm_scorer": {
        "weight": 0.20,
        "questions": ("sc_spoken_korean_rhythm", "sc_inner_thought_craft", "sc_korean_native_intuition"),
    },
    "ypp_originality_scorer": {
        "weight": 0.20,
        "questions": ("sc_transformative_originality", "sc_not_dry_translation"),
    },
    "mass_watch_verdict_scorer": {
        "weight": 0.15,
        "questions": ("watch_want_to_watch", "watch_zero_boring_filler", "watch_comment_trigger"),
    },
}

SCRIPT_QUESTIONS: dict[str, dict[str, Any]] = {
    "sc_hook_stop": {
        "type": "score",
        "instructions": "How effectively do `top_banner` and Beat 1 hook a Korean Shorts viewer in the first 3 seconds?",
        "criteria": [
            "Slow or generic start with no reason to stay",
            "Readable intro, but lacks urgency or comedic contrast",
            "Strong immediate hook that sets up a fun twist clearly",
            "Instant scroll-stopping hook with crisp irony and zero wasted words",
        ],
    },
    "sc_banner_clarity": {
        "type": "score",
        "instructions": "Is `top_banner` concise (2 short Korean lines) and instantly legible on a mobile screen at a glance?",
        "criteria": [
            "Too wordy, cluttered, or vague to read in half a second",
            "Understandable, but slightly verbose or awkward line split",
            "Clean 2-line setup and payoff tease that reads smoothly",
            "Razor-sharp 2-line @해치웠나-grade banner with effortless 0.5-second punch",
        ],
    },
    "sc_humor_punch": {
        "type": "score",
        "instructions": "How genuinely funny, entertaining, and replay-worthy is the Korean commentary script (`full_script` + `beats`)?",
        "criteria": [
            "Flat or unfunny narration that merely describes actions",
            "Mildly amusing in one spot, mostly plain narration",
            "Consistently entertaining with sharp punchlines and well-timed reactions",
            "Laugh-out-loud Korean commentary that makes the clip noticeably funnier than watching raw footage",
        ],
    },
    "sc_curiosity_payoff": {
        "type": "score",
        "instructions": "Does the script build anticipation cleanly through setup -> climax freeze/twist -> satisfying punchline?",
        "criteria": [
            "Disconnected lines with no comedic buildup or climax timing",
            "Basic chronological description without tension peaks",
            "Clear buildup leading into a highlighted twist and punchy reaction",
            "Tight comedic rollercoaster with escalating tension, perfectly timed climax beat, and memorable closer",
        ],
    },
    "sc_korean_drip_flavor": {
        "type": "score",
        "instructions": "Does the script use vivid, natural Korean internet-comedy phrasing (e.g., relatable analogies, crisp punchy reactions) without feeling cringy or forced?",
        "criteria": [
            "Reads like a stiff machine translation or formal news anchor",
            "Natural Korean, but safe and generic without personality",
            "Lively Korean commentary flavor with relatable analogies and punchy wording",
            "Effortlessly witty native Korean Shorts voice that feels like a favorite charismatic creator",
        ],
    },
    "sc_spoken_korean_rhythm": {
        "type": "score",
        "instructions": "How well does `full_script` flow when spoken aloud by a cloned Korean narrator voice (VoxCPM2) at brisk Shorts tempo?",
        "criteria": [
            "Clunky written-style sentences that are awkward to speak aloud",
            "Speakable, though some lines run long or lose rhythmic momentum",
            "Crisp, conversational spoken sentences suited to fast Shorts pacing",
            "Snappy, musical spoken Korean cadence where every beat flows effortlessly into the next",
        ],
    },
    "sc_inner_thought_craft": {
        "type": "score",
        "instructions": "Do the inner-thought/dialogue subtitles and visual callout cues (`beats`) add hilarious character perspective beyond plain narration?",
        "criteria": [
            "No inner-thought voice, dialogue color, or comic character perspective",
            "One basic subtitle reaction, minimal comedic contrast",
            "Distinct narrator vs inner-thought/dialogue roles that sharpen comedic timing",
            "Hilarious inner-thought parentheticals, callouts, and reaction beats that feel genuinely transformative",
        ],
    },
    "sc_korean_native_intuition": {
        "type": "noul",
        "instructions": (
            "Would an ordinary native Korean viewer immediately understand EVERY phrase in `top_banner`, `full_script`, "
            "and `beats` subtitles within 0.5 seconds WITHOUT needing to know the original English meme/pun? "
            "Reject any awkward English-to-Korean calque (e.g. '가로 물/세로 물' for 'horizontal/vertical water'), "
            "translationese pronouns ('그것은', '당신은'), or untranslated English phrases."
        ),
        "criteria": {
            "true": "100% intuitive native Korean expressions that land instantly without knowing any foreign original wording.",
            "false": "Contains at least one awkward literal translation of an English pun/idiom, confusing calque, or untranslated foreign phrase.",
        },
    },
    "sc_transformative_originality": {
        "type": "score",
        "instructions": (
            "From a YouTube YPP Reused Content perspective, how clearly does this script + visual direction "
            "(`original_angle`, `beats`, `visual_fx_count`, `has_freeze_frame`) transform the clip into an original Korean commentary work?"
        ),
        "criteria": [
            "Thin captioning or raw repost that risks YPP Reused Content rejection",
            "Light commentary, still mostly passive clip playback",
            "Clear original Korean commentary narrative plus active freeze/zoom/callout editing",
            "Unmistakably transformative storytelling, bespoke comedic angle, rich narration, and multi-beat visual direction",
        ],
    },
    "sc_not_dry_translation": {
        "type": "noul",
        "instructions": (
            "Is this script genuinely original Korean comedic storytelling rather than a literal translation "
            "or dry play-by-play description of the foreign clip?"
        ),
        "criteria": {
            "true": "Adds original Korean perspective, humor, analogies, inner thoughts, and commentary angle.",
            "false": "Mostly literal translation, monotonous action description, or generic filler.",
        },
    },
    "watch_want_to_watch": {
        "type": "noul",
        "instructions": (
            "Judging the whole Short script as an everyday Korean YouTube Shorts viewer, "
            "would you rate it '보고 싶다' (want to watch all the way through and smile/laugh)?"
        ),
        "criteria": {
            "true": "Fun, brisk, curious, and entertaining enough to watch to the end.",
            "false": "Boring, repetitive, stiffly translated, or flat enough to swipe away mid-video.",
        },
    },
    "watch_zero_boring_filler": {
        "type": "noul",
        "instructions": "Is the script free of boring greetings, textbook explanations, and dead filler lines?",
        "criteria": {
            "true": "Every beat drives humor, curiosity, or payoff with zero greetings or filler.",
            "false": "Contains greetings, dry textbook exposition, or filler that slows pacing.",
        },
    },
    "watch_comment_trigger": {
        "type": "score",
        "instructions": "How strongly does the ending beat spark viewers to leave a comment or debate in the Shorts comment section?",
        "criteria": [
            "Abrupt ending with zero engagement prompt",
            "Generic 'subscribe/like' signoff",
            "Relatable concluding question that invites quick viewer opinions",
            "Clever situational question or punchline takeaway that naturally triggers lively Korean comments",
        ],
    },
}

SCRIPT_H2H_QUESTIONS: dict[str, dict[str, Any]] = {
    "h2h_prefer_watch": {
        "type": "choice",
        "instructions": (
            "Compare `first_candidate` and `second_candidate` as full Korean humor YouTube Shorts scripts. "
            "Which one is more entertaining, funnier, better paced, and more likely to be watched to completion?"
        ),
        "criteria": {
            "first_candidate": "The first script is funnier, tighter, more engaging, and more watchable end-to-end.",
            "second_candidate": "The second script is funnier, tighter, more engaging, and more watchable end-to-end.",
        },
    }
}


# ===========================================================================
# Gate 2 — Multimodal Video Parity (`08_independent_qa`) Questions & Thresholds
# ===========================================================================

VIDEO_THRESHOLDS = {
    "min_parity_score": 95.0,
    "min_raw_grand_score": 82.0,
    "min_watch_desire_score": 72.0,
    "min_zero_glitches_score": 70.0,
    "min_transformative_fx_score": 70.0,
    "min_zero_foreign_text_prob": 0.80,
    "min_axis_parity": 90.0,
}

VIDEO_WEIGHTS = {
    "vq_banner_impact": 0.20,
    "vq_mobile_subtitle_legibility": 0.25,
    "vq_transformative_fx_craft": 0.25,
    "vq_zero_visual_glitches": 0.15,
    "vq_watch_desire": 0.15,
}

VIDEO_PARITY_QUESTIONS: dict[str, dict[str, Any]] = {
    "vq_banner_impact": {
        "type": "score",
        "instructions": (
            "Inspect the 6-frame contact sheet `qa_sheet_image` of our rendered 9:16 Korean Short. "
            "Rate the visual punch, centering, contrast, and 0.5-second readability of the 2-line yellow/white top hook banner."
        ),
        "criteria": [
            "Banner is missing, clipped, cramped, or illegible",
            "Banner is readable, but weak contrast, awkward sizing, or unbalanced margins",
            "Clean, bold 2-line yellow/white top banner that reads clearly on mobile",
            "Crisp @해치웠나-parity broadcast top hook banner with balanced margins and immediate punch",
        ],
    },
    "vq_mobile_subtitle_legibility": {
        "type": "score",
        "instructions": (
            "Inspect the lower-middle Korean subtitles across all 6 frames of `qa_sheet_image`. "
            "Rate mobile readability, stroke/shadow contrast, speaker color coding, and avoidance of right-side Shorts button overlap."
        ),
        "criteria": [
            "Subtitles are unreadable, unstroked, clipped off-screen, or overlap UI buttons badly",
            "Subtitles are mostly readable but cramped, awkward orphan lines, or low contrast",
            "Bold, well-stroked color-coded Korean captions cleanly positioned inside mobile safe zones",
            "Ultra-crisp broadcast Korean Shorts captions with distinct role colors, balanced lines, and zero overlap",
        ],
    },
    "vq_transformative_fx_craft": {
        "type": "score",
        "instructions": (
            "Inspect `qa_sheet_image` for transformative editing overlays (callout arrows, highlight circles, "
            "spotlight replay badge, comic thought bubbles, reaction badges, bottom source credit). "
            "Does this look clearly transformed and creatively directed rather than a raw clip repost?"
        ),
        "criteria": [
            "Looks like a raw unedited repost with no meaningful visual direction",
            "Minimal overlays; looks slightly repetitive or amateurish",
            "Clear visual variety with callouts, replay highlights, and credit bar",
            "Polished, varied transformative visual direction (arrows, circle, spotlight badge, thought bubble, stamp, credit) that elevates comedy",
        ],
    },
    "vq_zero_visual_glitches": {
        "type": "score",
        "instructions": (
            "Check every frame of `qa_sheet_image` carefully for rendering defects: tofu boxes (missing Unicode glyphs like □), "
            "overlapping text elements, broken cropping, black bars cutting subtitles, or garbled characters."
        ),
        "criteria": [
            "Severe visual defects such as tofu boxes, overlapping text, or broken aspect ratio",
            "Noticeable minor overlap or awkward text alignment defect",
            "Clean frames with at most negligible spacing polish opportunities",
            "Zero visual defects: crisp Korean glyphs, clean alignment, intact icons, and spotless composition",
        ],
    },
    "vq_zero_foreign_text_leak": {
        "type": "noul",
        "instructions": (
            "Inspect EVERY frame of `qa_sheet_image` inside the center video stage (excluding the bottom Source credit pill). "
            "Is the video completely free of unblurred original English/foreign captions, Snapchat text bars, or agency watermarks?"
        ),
        "criteria": {
            "true": "Zero unblurred English/foreign subtitles or agency logos remain visible inside the video stage across all frames.",
            "false": "One or more frames still show readable unblurred original English/foreign caption text or an agency watermark.",
        },
    },
    "vq_watch_desire": {
        "type": "score",
        "instructions": (
            "Looking at `qa_sheet_image` as a Korean YouTube Shorts viewer scrolling a mobile feed, "
            "how strongly do the visuals alone make you want to stop and watch the whole Short?"
        ),
        "criteria": [
            "Looks low-effort or visually broken; viewer swipes away immediately",
            "Passable quality, but visually plain compared to top Korean Shorts channels",
            "Engaging, clean visual package comparable to popular Korean humor Shorts channels",
            "High-craft @해치웠나-parity visual packaging that grabs attention immediately",
        ],
    },
    "vq_want_to_watch_noul": {
        "type": "noul",
        "instructions": (
            "Based on `qa_sheet_image`, does this rendered Short meet visual broadcast quality that a viewer would "
            "gladly watch ('보고 싶다') without noticing amateur glitches or leaked foreign subtitles?"
        ),
        "criteria": {
            "true": "Clean typography, readable color-coded captions, crisp overlays, zero leaked foreign text, and appealing Shorts layout.",
            "false": "Contains distracting visual glitches, leaked foreign captions, illegible text, or raw low-effort framing.",
        },
    },
}
