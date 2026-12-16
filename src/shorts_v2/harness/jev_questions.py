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
# Gate 0 — Sourcing & Visual Comedy Premise (`01_sourcing_radar` / `02_beat_forensics`)
# 4 Diverse Scorers evaluating raw keyframe sheet + metadata BEFORE scripting
# ===========================================================================

SOURCE_THRESHOLDS = {
    "min_parity_score": 95.0,
    "min_raw_grand_score": 72.0,
    "min_want_to_watch_prob": 0.72,
    "min_rights_safety_prob": 0.80,
    "min_scorer_parity": 90.0,
}

SOURCE_SCORER_GROUPS: dict[str, dict[str, Any]] = {
    "visual_twist_scorer": {
        "weight": 0.35,
        "questions": ("src_visual_punchline_clarity", "src_surprise_contrast"),
    },
    "scroll_stop_visual_scorer": {
        "weight": 0.25,
        "questions": ("src_first_frame_hook",),
    },
    "rights_safety_scorer": {
        "weight": 0.20,
        "questions": ("src_zero_agency_or_ip_risk", "src_blur_feasibility"),
    },
    "premise_watch_verdict_scorer": {
        "weight": 0.20,
        "questions": ("src_want_to_watch_noul",),
    },
}

SOURCE_QUESTIONS: dict[str, dict[str, Any]] = {
    "src_visual_punchline_clarity": {
        "type": "score",
        "instructions": (
            "Inspect the raw clip keyframes in `keyframes_sheet_image` and clip metadata (`title`, `duration_sec`). "
            "Can a viewer understand the comedic twist or disaster purely visually within 1 second without long exposition?"
        ),
        "criteria": [
            "Confusing, blurry, or visually opaque; viewer cannot tell what happened",
            "Action is visible, but comedic payoff is weak or requires heavy explanation",
            "Clear visual setup and funny payoff that reads smoothly across keyframes",
            "Instant, unmistakable visual comedy punchline that makes viewers laugh on sight",
        ],
    },
    "src_surprise_contrast": {
        "type": "score",
        "instructions": (
            "Rate the before-vs-after surprise contrast across `keyframes_sheet_image` (normal setup turning into absurd twist or instant regret)."
        ),
        "criteria": [
            "Flat and predictable from start to finish with no twist",
            "Minor amusing moment without a sharp before/after reversal",
            "Strong setup-to-twist contrast with a clear comedic climax moment",
            "Peak viral reversal where expectation collides hilariously with reality",
        ],
    },
    "src_first_frame_hook": {
        "type": "score",
        "instructions": (
            "Looking at `keyframes_sheet_image` and `title`, how strong is the visual curiosity pull when the Short opens "
            "(either on frame 1 or using a 1-second cold-open climax teaser from the clip)?"
        ),
        "criteria": [
            "Empty, dark, shaky, or boring visuals that cause instant swipe-away",
            "Clear framing, but visually ordinary with low intrigue",
            "Eye-catching subject or suspicious setup that makes mobile viewers pause",
            "Magnetic visual moment that immediately sparks 'wait, what just happened?!'",
        ],
    },
    "src_zero_agency_or_ip_risk": {
        "type": "noul",
        "instructions": (
            "Inspect `keyframes_sheet_image` and `source_metadata`. Is this clip free of licensing agency watermarks "
            "(ViralHog, Jukin, LADBible, Newsflare, FailArmy), movie/TV/anime copyrighted footage, and unsafe/modesty-risk content?"
        ),
        "criteria": {
            "true": "Clean user-shot/CCTV viral clip with zero agency watermarks, zero movie/TV IP, and family-friendly YPP-safe visuals.",
            "false": "Contains a licensing agency logo, movie/TV/cartoon clip, or unsafe/modesty-risk footage.",
        },
    },
    "src_blur_feasibility": {
        "type": "noul",
        "instructions": (
            "Check `keyframes_sheet_image` for embedded foreign captions or logos. Can this raw clip be cleanly localized "
            "(either completely clean footage OR any static caption strip sits in a predictable horizontal band that blurs/masks cleanly without blocking the main action)?"
        ),
        "criteria": {
            "true": "Raw footage has zero foreign text OR any foreign caption sits in a clean, predictable static strip that can be masked/covered cleanly.",
            "false": "Large moving foreign text or agency watermarks cover the main subjects across the screen and cannot be cleaned.",
        },
    },
    "src_want_to_watch_noul": {
        "type": "noul",
        "instructions": (
            "Based on `keyframes_sheet_image` and `title`, does this raw clip have strong enough viral comedy potential "
            "that a viewer would say '보고 싶다' (want to watch a comedic Short built from this clip)?"
        ),
        "criteria": {
            "true": "Genuinely hilarious, relatable, or shocking visual twist worth turning into a high-craft Short.",
            "false": "Dull, unclear, overly long/static, or low-comedy clip that should be rejected at sourcing.",
        },
    },
}


# ===========================================================================
# Gate 1A — Hook Team (`03_hook_lab`) Questions & Truth-Table Thresholds
# ===========================================================================

HOOK_THRESHOLDS = {
    "min_parity_score": 95.0,
    "min_winner_raw_score": 72.0,
    "min_want_to_watch_prob": 0.74,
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

HOOK_SCORER_GROUPS: dict[str, dict[str, Any]] = {
    "scroll_stop_scorer": {"weight": 0.35, "questions": ("ht_scroll_stop_hook",)},
    "curiosity_gap_scorer": {"weight": 0.30, "questions": ("ht_curiosity_gap",)},
    "native_wit_scorer": {"weight": 0.20, "questions": ("ht_comedy_punch", "ht_zero_cliche_or_dry_translation")},
    "hook_watch_verdict_scorer": {"weight": 0.15, "questions": ("ht_want_to_watch",)},
}

HOOK_QUESTIONS: dict[str, dict[str, Any]] = {
    "ht_scroll_stop_hook": {
        "type": "score",
        "instructions": (
            "Evaluate how strongly the 2-line top banner (`top_banner.line1` + `top_banner.line2`) "
            "and 3-second opening hook (`opening_hook`) in `target_language` stop a mobile YouTube Shorts viewer from swiping away within 0.5 seconds."
        ),
        "criteria": [
            "Generic, boring, or greeting-style opening that a viewer swipes past immediately",
            "Clear topic description, but predictable with weak emotional tension or contrast",
            "Punchy, readable native hook with an intriguing twist setup that makes viewers pause",
            "Irresistible viral-grade 0.5-second scroll-stopper with razor-sharp contrast, irony, or absurd premise",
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
            "Rate the natural local humor, wit, and internet-native conversational charm of `top_banner` and `opening_hook` in `target_language`."
        ),
        "criteria": [
            "Stiff, robotic, or literal translation tone",
            "Grammatically natural, but plain and lacking comedic voice",
            "Witty local phrasing with relatable humor or lively commentary personality",
            "Sharp, effortless native comedy cadence that immediately feels fun and charismatic",
        ],
    },
    "ht_want_to_watch": {
        "type": "noul",
        "instructions": (
            "As an ordinary YouTube Shorts viewer in `target_language` scrolling for fun, would you genuinely think "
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
            "Are `top_banner` and `opening_hook` completely free of greetings ('안녕하세요'/'こんにちは'), "
            "cliche begging ('구독과 좋아요'/'チャンネル登録'), stiff literal translation, and awkward English-meme calques "
            "(phrases that only make sense if you know the English pun, like '가로 물/세로 물')?"
        ),
        "criteria": {
            "true": "Starts straight in the middle of the fun/irony in 100% intuitive native phrasing with zero greetings, dry translation, or calques.",
            "false": "Contains greetings, subscription begging, stiff literal translation, or awkward calques a native viewer would find confusing.",
        },
    },
}

HOOK_H2H_QUESTIONS: dict[str, dict[str, Any]] = {
    "h2h_prefer_click": {
        "type": "choice",
        "instructions": (
            "Compare `first_candidate` and `second_candidate` as competing comedy YouTube Shorts openings "
            "(2-line top banner + first 3 seconds). Which one makes an ordinary viewer more eager to stop scrolling and watch?"
        ),
        "criteria": {
            "first_candidate": "The first candidate has stronger 0.5-second scroll-stop pull, sharper curiosity, and funnier native phrasing.",
            "second_candidate": "The second candidate has stronger 0.5-second scroll-stop pull, sharper curiosity, and funnier native phrasing.",
        },
    }
}


# ===========================================================================
# Gate 1B — Script Team (`04_comedy_script`) 6-Scorer Questions & Thresholds
# ===========================================================================

SCRIPT_THRESHOLDS = {
    "min_parity_score": 95.0,
    "min_raw_grand_score": 74.0,
    "min_want_to_watch_prob": 0.72,
    "min_zero_dry_prob": 0.75,
    "min_native_intuition_prob": 0.78,
    "min_transformative_prob": 0.75,
    "min_h2h_win_pct": 75.0,
    "min_scorer_parity": 90.0,
}

SCRIPT_SCORER_GROUPS: dict[str, dict[str, Any]] = {
    "hook_banner_scorer": {
        "weight": 0.18,
        "questions": ("sc_hook_stop", "sc_banner_clarity"),
    },
    "humor_curiosity_scorer": {
        "weight": 0.22,
        "questions": ("sc_humor_punch", "sc_curiosity_payoff", "sc_korean_drip_flavor"),
    },
    "spoken_rhythm_scorer": {
        "weight": 0.18,
        "questions": ("sc_spoken_korean_rhythm", "sc_inner_thought_craft", "sc_korean_native_intuition"),
    },
    "cultural_trend_resonance_scorer": {
        "weight": 0.12,
        "questions": ("sc_cultural_trend_resonance",),
    },
    "ypp_originality_scorer": {
        "weight": 0.15,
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
        "instructions": "How effectively do `top_banner` and Beat 1 hook a mobile Shorts viewer in `target_language` in the first 3 seconds?",
        "criteria": [
            "Slow or generic start with no reason to stay",
            "Readable intro, but lacks urgency or comedic contrast",
            "Strong immediate hook that sets up a fun twist clearly",
            "Instant scroll-stopping hook with crisp irony and zero wasted words",
        ],
    },
    "sc_banner_clarity": {
        "type": "score",
        "instructions": "Is `top_banner` concise (2 short lines in `target_language`) and instantly legible on a mobile screen at a glance?",
        "criteria": [
            "Too wordy, cluttered, or vague to read in half a second",
            "Understandable, but slightly verbose or awkward line split",
            "Clean 2-line setup and payoff tease that reads smoothly",
            "Razor-sharp 2-line viral-grade banner with effortless 0.5-second punch",
        ],
    },
    "sc_humor_punch": {
        "type": "score",
        "instructions": "How genuinely funny, entertaining, and replay-worthy is the comedy commentary script (`full_script` + `beats`) in `target_language`?",
        "criteria": [
            "Flat or unfunny narration that merely describes actions",
            "Mildly amusing in one spot, mostly plain narration",
            "Consistently entertaining with sharp punchlines and well-timed reactions",
            "Laugh-out-loud commentary in `target_language` that makes the clip noticeably funnier than watching raw footage",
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
        "instructions": "Does the script use vivid, natural local internet-comedy phrasing in `target_language` (relatable analogies, tsukkomi/drip wit, crisp punchy reactions) without feeling cringy or forced?",
        "criteria": [
            "Reads like a stiff machine translation or formal news anchor",
            "Grammatically natural in `target_language`, but safe and generic without personality",
            "Lively native commentary flavor with relatable analogies and punchy wording",
            "Effortlessly witty native Shorts creator voice in `target_language` that feels charismatic and hilarious",
        ],
    },
    "sc_spoken_korean_rhythm": {
        "type": "score",
        "instructions": "How well does `full_script` flow when spoken aloud by a cloned narrator voice (VoxCPM2) in `target_language` at brisk Shorts tempo?",
        "criteria": [
            "Clunky written-style sentences that are awkward to speak aloud",
            "Speakable, though some lines run long or lose rhythmic momentum",
            "Crisp, conversational spoken sentences suited to fast Shorts pacing",
            "Snappy, musical spoken cadence in `target_language` where every beat flows effortlessly into the next",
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
            "Inspect ONLY the viewer-facing copy (`top_banner`, `full_script`, and `beats[].subtitle`). "
            "Would an ordinary native viewer of `target_language` immediately understand every phrase without needing to know any English pun? "
            "(Everyday local abbreviations/slang like `vs`, `CCTV`, `w`, `草`, `ㅋㅋ` are completely natural and allowed; "
            "reject ONLY awkward literal translations of English puns like Korean '가로 물/세로 물' or Japanese '無料の逆洗車', or untranslated multi-word English sentences.)"
        ),
        "criteria": {
            "true": "100% intuitive native expressions in `target_language` with zero awkward English-meme calques or untranslated English sentences.",
            "false": "Contains an awkward literal translation of a foreign pun/idiom (calque) or an untranslated foreign sentence that confuses local viewers.",
        },
    },
    "sc_transformative_originality": {
        "type": "score",
        "instructions": (
            "From a YouTube YPP Reused Content perspective, how clearly does this script + visual direction "
            "(`original_angle`, `beats`, `visual_fx_count`, `has_freeze_frame`) transform the clip into an original commentary work in `target_language`?"
        ),
        "criteria": [
            "Thin captioning or raw repost that risks YPP Reused Content rejection",
            "Light commentary, still mostly passive clip playback",
            "Clear original commentary narrative in `target_language` plus active freeze/zoom/callout editing",
            "Unmistakably transformative storytelling, bespoke comedic angle, rich narration, and multi-beat visual direction",
        ],
    },
    "sc_not_dry_translation": {
        "type": "noul",
        "instructions": (
            "Is this script genuinely original comedic storytelling in `target_language` rather than a literal translation "
            "or dry play-by-play description of the foreign clip?"
        ),
        "criteria": {
            "true": "Adds original local perspective, humor, analogies, inner thoughts, and commentary angle in `target_language`.",
            "false": "Mostly literal translation, monotonous action description, or generic filler.",
        },
    },
    "watch_want_to_watch": {
        "type": "noul",
        "instructions": (
            "Judging the whole Short script as an everyday YouTube Shorts viewer in `target_language`, "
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
    "sc_cultural_trend_resonance": {
        "type": "score",
        "instructions": (
            "Rate how authentically `top_banner`, `full_script`, and `beats` reflect local culture, everyday relatability, "
            "and current humor/slang of `target_language` (e.g., Korean community drip for `ko`, Japanese tsukkomi/variety memes like '有給確定'/'草'/'風呂キャンセル界隈' for `ja`), "
            "feeling genuinely locally crafted rather than a translated port."
        ),
        "criteria": [
            "Feels like a generic foreign translation with zero local cultural flavor",
            "Correct target language, but bland and missing local relatable humor",
            "Clearly tailored to local audience culture with relatable humor and vivid phrasing",
            "Peak native-creator sensibility packed with spot-on local references, sharp comedic timing, and zero foreignness",
        ],
    },
    "watch_comment_trigger": {
        "type": "score",
        "instructions": "How strongly does the ending beat spark viewers to leave a comment or debate in the Shorts comment section?",
        "criteria": [
            "Abrupt ending with zero engagement prompt",
            "Generic 'subscribe/like' signoff",
            "Relatable concluding question that invites quick viewer opinions",
            "Clever situational question or punchline takeaway that naturally triggers lively viewer comments",
        ],
    },
}

SCRIPT_H2H_QUESTIONS: dict[str, dict[str, Any]] = {
    "h2h_prefer_watch": {
        "type": "choice",
        "instructions": (
            "Compare `first_candidate` and `second_candidate` as full comedy YouTube Shorts scripts. "
            "Which one is more entertaining, funnier, better paced, and more likely to be watched to completion?"
        ),
        "criteria": {
            "first_candidate": "The first script is funnier, tighter, more engaging, and more watchable end-to-end.",
            "second_candidate": "The second script is funnier, tighter, more engaging, and more watchable end-to-end.",
        },
    }
}


# ===========================================================================
# Gate 1C — Voice & Audio Delivery (`06_voxcpm2_voice`) 4-Scorer Panel
# ===========================================================================

VOICE_THRESHOLDS = {
    "min_parity_score": 95.0,
    "min_raw_grand_score": 80.0,
    "min_want_to_listen_prob": 0.76,
    "min_real_voice_prob": 0.85,
    "min_scorer_parity": 90.0,
}

VOICE_SCORER_GROUPS: dict[str, dict[str, Any]] = {
    "comedic_tone_fit_scorer": {
        "weight": 0.30,
        "questions": ("vc_comedic_persona_fit", "vc_real_voice_authenticity"),
    },
    "shorts_audio_pacing_scorer": {
        "weight": 0.30,
        "questions": ("vc_beat_duration_pacing", "vc_zero_dead_air_drag"),
    },
    "pronunciation_clarity_scorer": {
        "weight": 0.20,
        "questions": ("vc_clean_spoken_orthography",),
    },
    "audio_watch_verdict_scorer": {
        "weight": 0.20,
        "questions": ("vc_want_to_keep_listening_noul",),
    },
}

VOICE_QUESTIONS: dict[str, dict[str, Any]] = {
    "vc_comedic_persona_fit": {
        "type": "score",
        "instructions": (
            "Inspect `voice_manifest` (`backend`, `profile_name`, `cloning_mode`, `mastering_style`, `segments`) for `target_language`. "
            "How well do the narration styles and spoken lines fit an energetic, witty, slightly comical and crisp YouTube Shorts narrator?"
        ),
        "criteria": [
            "Placeholder dry-run beep audio or flat monotone documentary delivery",
            "Natural voice, but lacks comedic energy or role contrast across beats",
            "Lively, crisp cloned voice delivery with clear beat-to-beat comedic energy",
            "Charismatic, bright, snappy comedic narrator voice tailored to target-language Shorts pacing",
        ],
    },
    "vc_real_voice_authenticity": {
        "type": "noul",
        "instructions": (
            "Was every narration segment synthesized with a real voice-cloning or human recording backend "
            "(`voxcpm2_local`, `voxcpm2_http`, `pre_recorded`) at 48kHz rather than `dry_run` placeholder tones?"
        ),
        "criteria": {
            "true": "All beats use real 48kHz VoxCPM2 voice cloning or human voice recordings with valid non-zero durations.",
            "false": "Uses `dry_run` placeholder audio, missing segments, or broken durations.",
        },
    },
    "vc_beat_duration_pacing": {
        "type": "score",
        "instructions": (
            "Inspect `segments` durations (`duration_sec`) and `total_narration_sec`. "
            "Are individual beats brisk and punchy (roughly 2.5s–6.0s each, natural total 12s–38s matching the clip without dragging) without any slow 7s+ dragging beat?"
        ),
        "criteria": [
            "Several beats drag over 7 seconds or total runtime is brokenly short (<10s) or bloated (>45s)",
            "Mostly reasonable durations, but 1-2 beats feel noticeably slow or cramped",
            "Well-paced 2.8-5.5s beats maintaining brisk Shorts momentum",
            "Razor-sharp YouTube Shorts rhythmic pacing with crisp ~2.8-5.3s beats and tight ~12.5-30s natural zero-repeat narration",
        ],
    },
    "vc_zero_dead_air_drag": {
        "type": "noul",
        "instructions": (
            "Inspect `segments` speech density (`chars_per_sec` and `duration_sec`). "
            "Is the narration free of excessive dead air, abnormally slow pauses, or runaway TTS generations?"
        ),
        "criteria": {
            "true": "Consistent brisk speech density across every beat with zero bloated silence gaps.",
            "false": "One or more beats show abnormally low chars/sec or bloated duration indicating dead air or TTS stutter.",
        },
    },
    "vc_clean_spoken_orthography": {
        "type": "noul",
        "instructions": (
            "Inspect every spoken `text` in `segments`. Is the spoken TTS text completely free of raw chat glyphs "
            "(`ㅋㅋ`, `;;`, `w`, URLs, `[stage notes]`) and tricky ambiguous kanji likely to be mispronounced?"
        ),
        "criteria": {
            "true": "Every spoken TTS line is clean, speakable, unambiguous prose tailored for flawless TTS pronunciation.",
            "false": "Contains raw chat symbols, stage brackets, URLs, or unsafe spoken spelling artifacts.",
        },
    },
    "vc_want_to_keep_listening_noul": {
        "type": "noul",
        "instructions": (
            "Based strictly on the observable `voice_manifest` telemetry (`backend`, `sample_rate`, `mastering_style`, "
            "per-beat `duration_sec`, `chars_per_sec`, `style_prompt`, and spoken `text`), is this voice delivery package "
            "broadcast-ready with real 48kHz cloned voice, tight Shorts rhythm, and fun spoken lines so viewers gladly keep listening ('보고 싶다')?"
        ),
        "criteria": {
            "true": "Real 48kHz cloned voice with bright comedic mastering, brisk 2.5–6.0s beat pacing, crisp speech density, and fun speakable copy.",
            "false": "Uses dry_run placeholder tones, dragging 7s+ beats, dead air, TTS symbol leaks, or dull monotone copy.",
        },
    },
}


# ===========================================================================
# Gate 2 — Multimodal Video Parity (`08_independent_qa`) 5-Scorer Panel
# ===========================================================================

VIDEO_THRESHOLDS = {
    "min_parity_score": 95.0,
    "min_raw_grand_score": 74.0,
    "min_watch_desire_score": 70.0,
    "min_zero_glitches_score": 65.0,
    "min_transformative_fx_score": 70.0,
    "min_zero_foreign_text_prob": 0.78,
    "min_want_to_watch_prob": 0.68,
    "min_axis_parity": 75.0,
    "min_scorer_parity": 90.0,
}

VIDEO_SCORER_GROUPS: dict[str, dict[str, Any]] = {
    "visual_hook_packaging_scorer": {
        "weight": 0.22,
        "questions": ("vq_banner_impact", "vq_watch_desire"),
    },
    "telop_legibility_zero_defect_scorer": {
        "weight": 0.26,
        "questions": ("vq_mobile_subtitle_legibility", "vq_zero_visual_glitches", "vq_zero_foreign_text_leak"),
    },
    "transformative_ypp_craft_scorer": {
        "weight": 0.22,
        "questions": ("vq_transformative_fx_craft", "vq_ypp_distinct_edition_craft"),
    },
    "motion_audio_polish_scorer": {
        "weight": 0.15,
        "questions": ("vq_continuous_motion_and_sync",),
    },
    "final_viewer_verdict_scorer": {
        "weight": 0.15,
        "questions": ("vq_want_to_watch_noul", "vq_would_replay_or_comment_noul"),
    },
}

VIDEO_WEIGHTS = {
    "vq_banner_impact": 0.16,
    "vq_mobile_subtitle_legibility": 0.20,
    "vq_transformative_fx_craft": 0.18,
    "vq_zero_visual_glitches": 0.14,
    "vq_ypp_distinct_edition_craft": 0.10,
    "vq_continuous_motion_and_sync": 0.10,
    "vq_watch_desire": 0.12,
}

VIDEO_PARITY_QUESTIONS: dict[str, dict[str, Any]] = {
    "vq_banner_impact": {
        "type": "score",
        "instructions": (
            "Inspect the 2-line top hook banner in `hero_frame_image` and across `qa_sheet_image` (`target_language`). "
            "Rate its visual punch, centering, amber/yellow vs white contrast hierarchy, and 0.5-second mobile readability."
        ),
        "criteria": [
            "Banner is missing, clipped, cramped, or illegible",
            "Banner is readable, but weak contrast, awkward sizing, or unbalanced margins",
            "Clean, bold 2-line top banner that reads clearly on mobile",
            "Crisp viral-grade broadcast top hook banner with sharp color hierarchy, balanced margins, and immediate 0.5-second punch",
        ],
    },
    "vq_mobile_subtitle_legibility": {
        "type": "score",
        "instructions": (
            "Rate the mobile readability, contrast, and balanced margins of the `target_language` subtitles inside the dark rounded pill "
            "in `hero_frame_image` and across `qa_sheet_image`."
        ),
        "criteria": [
            "Subtitles are unreadable, unstroked, or clipped off-screen",
            "Subtitles are cramped, low contrast, or hard to read on mobile",
            "Bold, readable color-coded captions positioned cleanly in the lower safe zone",
            "Ultra-crisp broadcast Shorts telop captions inside a clean dark rounded pill with high contrast and balanced margins",
        ],
    },
    "vq_transformative_fx_craft": {
        "type": "score",
        "instructions": (
            "Inspect `qa_sheet_image` and `hero_frame_image` for transformative editing overlays (callout arrows, highlight circles, "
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
    "vq_ypp_distinct_edition_craft": {
        "type": "score",
        "instructions": (
            "Inspect `qa_sheet_image`, `hero_frame_image`, and `edition_metadata` (`target_language`, `has_cold_open`, `bar_bg_color`, `act2_zoom_factor`). "
            "Does this rendered Short look like a bespoke, YPP-safe original edition tailored to its local market rather than mass-produced template spam?"
        ),
        "criteria": [
            "Generic raw template repost with high YPP repetitive-content risk",
            "Basic localized text swap without bespoke visual styling or editorial pacing",
            "Clearly customized local typography, overlays, credit bar, and pacing",
            "Unmistakably bespoke regional broadcast package with custom palette, localized visual comedy, and unique edit rhythm",
        ],
    },
    "vq_continuous_motion_and_sync": {
        "type": "score",
        "instructions": (
            "Using measured video telemetry (`live_motion_pct`, `max_static_streak_sec`, `voice_backend`, `duration_sec`) "
            "and visual progression across all 6 timestamped frames of `qa_sheet_image`, rate playback fluidity and action-to-caption sync."
        ),
        "criteria": [
            "Severe mid-video freezing (`live_motion_pct < 70%` or `max_static_streak_sec > 2.5s`) or mismatched scene/caption",
            "Playable, but noticeable static stalls or slight scene-to-caption drift",
            "Smooth continuous 30fps motion (`>= 85%`) with accurate scene progression",
            "100% buttery 30fps live motion (`max_freeze <= 0.5s`), real cloned voice, and frame-accurate scene-to-subtitle alignment",
        ],
    },
    "vq_zero_visual_glitches": {
        "type": "score",
        "instructions": (
            "Rate the technical visual cleanliness of our rendered overlay & layout in `hero_frame_image` and `qa_sheet_image` "
            "(checking for tofu boxes □, colliding/overlapping text, misaligned callouts, or garbled rendering). "
            "Natural camera motion blur from fast handheld UGC action (flips, sports, falls) is NOT a rendering glitch."
        ),
        "criteria": [
            "Severe visual defects such as tofu boxes, colliding text, or broken layout",
            "Noticeable text overlap, misaligned callout, or visible rendering defect",
            "Clean rendered frames with at most minor polish opportunities",
            "Spotless broadcast composition with crisp native glyphs, cleanly aligned callouts, and zero rendering defects",
        ],
    },
    "vq_zero_foreign_text_leak": {
        "type": "noul",
        "instructions": (
            "Inspect ONLY the center video footage inside `hero_frame_image` and `qa_sheet_image`: "
            "is the center video footage free of leftover unblurred English Snapchat/TikTok caption bars "
            "and licensing agency watermarks (ViralHog, Jukin, LADBible, Newsflare)? "
            "(The intentional `target_language` commentary overlays and bottom source attribution pill outside the footage are NOT leaks.)"
        ),
        "criteria": {
            "true": "No readable leftover English caption bars or licensing agency watermarks appear inside the center video footage.",
            "false": "One or more frames show readable leftover unblurred English caption text or a licensing agency watermark inside the center video footage.",
        },
    },
    "vq_watch_desire": {
        "type": "score",
        "instructions": (
            "Looking at `hero_frame_image` and `qa_sheet_image` as an ordinary YouTube Shorts viewer scrolling a mobile feed in `target_language`, "
            "how strongly do the visuals + hook + comedy overlays make you stop and watch the whole Short?"
        ),
        "criteria": [
            "Looks low-effort or visually broken; viewer swipes away immediately",
            "Passable quality, but visually plain compared to top viral Shorts channels",
            "Engaging, clean visual package comparable to popular humor Shorts channels",
            "High-craft viral-parity visual packaging with sharp variety telops and clear comedic action that grabs attention immediately",
        ],
    },
    "vq_want_to_watch_noul": {
        "type": "noul",
        "instructions": (
            "Looking at `hero_frame_image` and `qa_sheet_image` as an ordinary viewer scrolling a mobile YouTube Shorts feed "
            "in `target_language`, would you stop scrolling and watch this Short to the end?"
        ),
        "criteria": {
            "true": "The hook banner, visual action, and comedy overlays grab attention cleanly enough that a scrolling viewer stops and watches.",
            "false": "The video looks boring, visually broken, blurry, or unappealing so a viewer immediately swipes away.",
        },
    },
    "vq_would_replay_or_comment_noul": {
        "type": "noul",
        "instructions": (
            "Judging `qa_sheet_image` (especially the payoff + closing CTA frame), is this Short entertaining and relatable enough "
            "that viewers are likely to replay the punchline or leave a comment?"
        ),
        "criteria": {
            "true": "Strong visual payoff and relatable closing question/punchline that encourages replays or comments.",
            "false": "Weak ending or forgettable payoff that viewers scroll past without reacting.",
        },
    },
}


# ===========================================================================
# Dedicated Japanese Native Proofreader Gate (`jp-qa`, 3 Isolated Surfaces)
# Follows TypeSafe craft: separate clean state per surface (zero cross-contamination),
# per-line parallel questions for pinpoint error detection, and truth-table ship
# decisions computed in code rather than a vague overarching approval question.
# ===========================================================================

JP_QA_THRESHOLDS = {
    "min_parity_score": 95.0,
    "min_scorer_parity": 90.0,
    "min_line_score": 62.0,
    "min_calque_strict_score": 58.0,
    "max_line_bad_prob": 0.42,
    "min_tts_orthography_clean_prob": 0.80,
    "min_screen_zero_defect_prob": 0.80,
    "min_screen_japanese_accuracy": 50.0,
    "min_asr_similarity": 0.80,
    "min_avg_asr_similarity": 0.86,
}

JP_QA_SCORER_GROUPS: dict[str, dict[str, Any]] = {
    "jp_script_audit_scorer": {
        "weight": 0.40,
        "ref_baseline": 72.0,
    },
    "jp_narration_audit_scorer": {
        "weight": 0.30,
        "ref_baseline": 82.0,
    },
    "jp_screen_audit_scorer": {
        "weight": 0.30,
        "ref_baseline": 68.0,
    },
}


def build_jp_script_line_questions(lines: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Build neutral, non-leading parallel per-line Japanese linguistic quality questions + particle/naturalness check."""
    qs: dict[str, dict[str, Any]] = {}
    for key, text in lines.items():
        is_short_telop = key.endswith("_fx") or key.endswith("_sub") or key == "banner"
        style_ctx = (
            "a punchy Japanese variety-show on-screen telop/subtitle (compact phrasing is normal)"
            if is_short_telop
            else "a casual Japanese comedy YouTube Shorts line"
        )
        qs[f"jpq_line_{key}"] = {
            "type": "score",
            "instructions": (
                f'Evaluate ONLY the Japanese linguistic naturalness and grammar of `{key}` in `lines` as {style_ctx}: "{text}". '
                "Check particles (てにをは), word choice, collocations, and phrasing naturalness for everyday Japanese viewers. "
                "Penalize real grammar/particle errors, awkward literal translationese, redundant double '〜すぎて〜すぎ', or unnatural coinages."
            ),
            "criteria": [
                "Broken Japanese grammar, particle error (てにをは), foreign script leak, or clearly unnatural translationese",
                "Understandable, but noticeably stiff, awkward, or unidiomatic phrasing a native editor would rewrite",
                "Natural everyday Japanese appropriate for casual YouTube Shorts commentary",
                "Effortless, idiomatic native Japanese phrasing with zero awkwardness",
            ],
        }
    qs["jpq_slang_and_tone_fit"] = {
        "type": "score",
        "instructions": (
            "Looking across all Japanese copy in `lines`, rate how naturally and accurately "
            "Japanese variety-show comedy tone, tsukkomi reactions, and casual slang are used."
        ),
        "criteria": [
            "Slang or comedic expressions are misused, cringy, overly repetitive, or mismatched",
            "Grammatically safe, but slightly stiff or lacking natural Japanese comedy rhythm",
            "Natural, relatable Japanese tsukkomi tone and accurate slang usage",
            "Effortless native Japanese Shorts creator voice with fresh phrasing, accurate slang, and lively rhythm",
        ],
    }
    qs["jpq_calque_and_particle_strict"] = {
        "type": "score",
        "instructions": (
            "Review the Japanese narration sentences and copy in `lines` (noting that short `_fx`/`_sub` variety-show telops naturally use compact headline phrasing) "
            "for grammatical accuracy, natural particle usage (てにをは), idiomatic collocations, and absence of awkward literal translationese."
        ),
        "criteria": [
            "Contains clear literal translationese, broken particles (てにをは), or unnatural word collocations",
            "Mostly readable, but contains noticeably translated, stiff, or awkward wording in the narration",
            "Reads smoothly as locally written casual Japanese with natural particles and idiomatic phrasing",
            "Reads effortlessly like a native Japanese YouTube Shorts writer with crisp, natural phrasing throughout",
        ],
    }
    return qs


JP_NARRATION_QA_QUESTIONS: dict[str, dict[str, Any]] = {
    "jpq_spoken_naturalness": {
        "type": "score",
        "instructions": (
            "Read every `spoken_line` in `narration_lines` aloud in Japanese. "
            "How natural, conversational, and effortless does the spoken cadence sound for a comedic Japanese Shorts narrator? "
            "Check sentence-ending variety, natural pauses, and absence of tongue-twisting kanji compounds."
        ),
        "criteria": [
            "Sounds like stiff written prose, textbook Japanese, or awkward machine translation when spoken aloud",
            "Speakable, though one or more lines sound clunky, monotonous, or unnatural aloud",
            "Natural conversational spoken Japanese well suited to brisk Shorts narration",
            "Effortless, punchy spoken Japanese cadence that sounds like a charismatic native Japanese narrator",
        ],
    },
    "jpq_has_tts_symbol_leak": {
        "type": "noul",
        "instructions": (
            "Does any `spoken_line` in `narration_lines` contain unspeakable raw symbols such as "
            "`w`, `www`, URLs, hashtags `#`, or stage brackets `[...]`?"
        ),
        "criteria": {
            "true": "At least one spoken_line contains raw chat glyphs (`w`, `www`), URLs, hashtags, or stage brackets.",
            "false": "Every spoken_line consists purely of speakable Japanese words and standard punctuation.",
        },
    },
}

def build_jp_asr_beat_questions(asr_beats: dict[str, dict[str, str]]) -> dict[str, dict[str, Any]]:
    """Build atomic parallel per-beat TypeSafe Jev pronunciation checks comparing intended JP vs Whisper ASR."""
    qs: dict[str, dict[str, Any]] = {}
    for key in asr_beats:
        qs[f"jpq_asr_{key}"] = {
            "type": "score",
            "instructions": (
                f"Compare beat `{key}` intended Japanese (`intended`, phonetic reading `intended_kana`) "
                "vs Whisper speech recognition (`asr`, phonetic reading `asr_kana`) in `beats`. "
                "If `phonetic_exact_match` is true (`intended_kana == asr_kana` character-for-character, or `single_dakuten_asr_quirk` is true where a single ば/ぱ diacritic differs on an otherwise 98%+ identical beat such as slang バズる vs Whisper パズル), the spoken pronunciation is accurate and any kanji/katakana variation (e.g. 満面 vs 万面, 親バカ vs 親馬鹿/親馬化, 大惨事 vs 第3次, 5体 vs 五体) is strictly a harmless Whisper spelling choice. "
                "Penalize ONLY real pronunciation errors, dropped words, or wrong syllables that change what a native listener hears "
                "(e.g. 娘さん -> なんやさん, 下校 -> 下降, 怖くても -> 500点も, 両手バンザイ -> 両手犯罪, 真下 -> マッシュ, スロー -> フロー, 最後は -> チャイホは, 証拠隠滅 -> 証拠中滅)."
            ),
            "criteria": [
                "Major pronunciation garble, dropped clause, or wrong word audible to a native Japanese listener",
                "One noticeable misread word or slurred syllable that sounds noticeably off",
                "Clear accurate Japanese speech with only harmless kanji/kana homophone ASR differences",
                "Exact match in spoken Japanese pronunciation with zero misreads",
            ],
        }
    return qs


JP_ASR_SEMANTIC_QUESTIONS: dict[str, dict[str, Any]] = {
    "jpq_asr_semantic_fidelity": {
        "type": "score",
        "instructions": (
            "Compare each beat's `intended_japanese` script against its actual spoken audio `whisper_asr_transcript` in `asr_pairs`. "
            "Ignore harmless kanji-vs-kana homophone differences (e.g. 5つ vs 五つ, 眉毛 vs まゆげ), "
            "and strictly penalize real pronunciation errors, garbled syllables, dropped words, or meaning-changing misreads."
        ),
        "criteria": [
            "Severe pronunciation garbling, dropped clauses, or meaning-changing kanji misreads audible in the narration",
            "Generally understandable, but 1-2 words sound slurred, misread, or noticeably garbled to a native listener",
            "Clear, accurate Japanese pronunciation across all beats with only trivial homophone ASR variance",
            "Crystal-clear studio-grade native Japanese articulation where every word matches the intended meaning",
        ],
    },
}


JP_SCREEN_QA_QUESTIONS: dict[str, dict[str, Any]] = {
    "jpq_screen_has_hangul_or_tofu_or_clip": {
        "type": "noul",
        "instructions": (
            "Inspect the rendered text pixels in `hero_frame_image` and `qa_sheet_image`. "
            "Do you see ANY Korean Hangul characters, broken tofu boxes (□), garbled mojibake, or text cut off at the frame edge?"
        ),
        "criteria": {
            "true": "At least one visible text area shows Korean Hangul characters, tofu boxes (□), garbled characters, or clipped text.",
            "false": "Every visible text area on screen renders crisp, complete, unclipped Japanese characters with zero Hangul or tofu boxes.",
        },
    },
    "jpq_screen_japanese_accuracy": {
        "type": "score",
        "instructions": (
            "Inspect all visible rendered Japanese text in `hero_frame_image` and `qa_sheet_image` "
            "(top 2-line banner, channel badge, lower subtitle pill, reaction badges, thought bubbles, bottom credit bar). "
            "Rate how accurate, legible, and typo-free the rendered on-screen Japanese looks to a native Japanese viewer."
        ),
        "criteria": [
            "Visible typos, broken Japanese, Korean Hangul leak, or tofu boxes on screen",
            "Readable Japanese, but contains awkward phrasing, unnatural line breaks, or minor spelling defects",
            "Clean, natural, accurate Japanese telops with good mobile readability",
            "Spotless broadcast-grade native Japanese variety telops with natural phrase line breaks and zero errors",
        ],
    },
    "jpq_screen_scene_alignment": {
        "type": "score",
        "instructions": (
            "Inspect all 6 timestamped frames in `qa_sheet_image`. "
            "How accurately do the on-screen Japanese subtitles, reaction badges, and thought bubbles match the visual comedy shown in each frame?"
        ),
        "criteria": [
            "On-screen Japanese captions or badges contradict or fail to match the video frames",
            "Loosely matches the scene, but overlays feel generic or poorly timed",
            "Accurate frame-to-caption alignment with relatable Japanese comedy reactions",
            "Spot-on Japanese variety-show visual comedy where every subtitle, badge, and thought bubble nails its frame",
        ],
    },
}

JP_QA_QUESTIONS: dict[str, dict[str, Any]] = {
    **JP_NARRATION_QA_QUESTIONS,
    **JP_SCREEN_QA_QUESTIONS,
}


