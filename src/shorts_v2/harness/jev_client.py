"""Official TypeSafe System One (Jev) HTTP client + explicit offline heuristic dry-run evaluator."""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

TYPESAFE_ENDPOINT = "https://api.typesafe.ai/v1/systemone"


class TypeSafeApiError(RuntimeError):
    """Raised when the live TypeSafe Jev API returns an error or is misconfigured."""


def encode_image_asset(image_path: str | Path, max_side: int = 1440) -> dict[str, str]:
    """Encode a local PNG or JPEG file into a TypeSafe `assets` image payload (safely bounded within API limits)."""
    import io

    p = Path(image_path).resolve()
    if not p.exists():
        raise FileNotFoundError(f"Image asset not found: {p}")
    ext = p.suffix.lower().lstrip(".")
    fmt = "png" if ext == "png" else "jpeg"
    with Image.open(p) as im:
        if max(im.width, im.height) > max_side:
            scale = max_side / float(max(im.width, im.height))
            nw = max(1, int(round(im.width * scale)))
            nh = max(1, int(round(im.height * scale)))
            resized = im.convert("RGB").resize((nw, nh), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            if fmt == "png":
                resized.save(buf, format="PNG", optimize=True)
            else:
                resized.save(buf, format="JPEG", quality=90)
            raw_bytes = buf.getvalue()
        else:
            raw_bytes = p.read_bytes()
    b64 = base64.b64encode(raw_bytes).decode("ascii")
    return {"type": "image", "format": fmt, "data_base64": b64}


class TypeSafeJevClient:
    """Thin, transparent HTTP client for `POST https://api.typesafe.ai/v1/systemone`.

    Follows TypeSafe craft rules:
    - Never masks a failed HTTP call as a passing answer.
    - Sends `TypeSafe-Danger-Zone-Images: true` automatically whenever image `assets` are attached.
    - Exposes exact payload summaries and usage token counts for audit logs.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        endpoint: str = TYPESAFE_ENDPOINT,
        timeout_sec: float = 45.0,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.getenv("TYPESAFE_API_KEY", "")).strip()
        self.model = model or os.getenv("TYPESAFE_MODEL", "jev-latest")
        self.endpoint = endpoint
        self.timeout_sec = timeout_sec

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key)

    def system_one(
        self,
        state: Any,
        questions: dict[str, dict[str, Any]],
        assets: dict[str, dict[str, str]] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise TypeSafeApiError(
                "TYPESAFE_API_KEY is not set. Set `TYPESAFE_API_KEY` in `.env` for live Jev 95+ gating, "
                "or explicitly pass `--offline-eval` for dry-run structural testing."
            )

        body: dict[str, Any] = {
            "model": model or self.model,
            "state": state,
            "questions": questions,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if assets:
            body["assets"] = assets
            headers["TypeSafe-Danger-Zone-Images"] = "true"

        try:
            resp = httpx.post(
                self.endpoint,
                json=body,
                headers=headers,
                timeout=self.timeout_sec,
            )
        except httpx.HTTPError as exc:
            raise TypeSafeApiError(f"TypeSafe Jev network error: {exc}") from exc

        if resp.status_code >= 400:
            raise TypeSafeApiError(
                f"TypeSafe Jev API error HTTP {resp.status_code}: {resp.text[:500]}"
            )

        data = resp.json()
        if "answers" not in data:
            raise TypeSafeApiError(f"Unexpected TypeSafe Jev response without `answers`: {data}")
        return data


# ---------------------------------------------------------------------------
# Explicit Offline Heuristic Dry-Run Evaluator (NEVER disguised as live Jev!)
# ---------------------------------------------------------------------------

CLICHE_OPENERS = (
    "안녕하세요",
    "구독과 좋아요",
    "오늘은",
    "이번 영상에서는",
    "여러분 안녕하세요",
)

JAPANESE_CLICHE_OPENERS = (
    "こんにちは",
    "こんばんは",
    "チャンネル登録",
    "高評価お願い",
    "本日の動画",
    "この動画は",
)

DRY_TRANSLATION_PATTERNS = (
    "한 남성이",
    "한 여성이",
    "이 영상은",
    "사람이 걸어갑니다",
    "그냥 웃긴",
)

KOREAN_DRIP_MARKERS = (
    "ㅋㅋ",
    ";;",
    "(",
    "레전드",
    "반전",
    "미쳤",
    "멘탈",
    "실화",
    "스톱",
    "표정",
    "이유",
    "결말",
    "역관광",
    "고인물",
    "일머리",
    "갑자기",
    "상상",
    "예상",
    "댓글",
)

JAPANESE_DRIP_MARKERS = (
    "w",
    "草",
    "ツッコミ",
    "ガチ",
    "まさか",
    "確定",
    "絶望",
    "界隈",
    "爆笑",
    "！？",
    "（",
    "「",
    "有給",
    "秒で",
    "強制",
    "洗車",
    "オチ",
    "コメント",
    "風呂",
    "ヤバ",
    "最強",
    "瞬間",
    "悲劇",
    "神回",
    "トイレ",
)


def _score_answer(val_0_to_1: float, criteria: list[Any]) -> dict[str, Any]:
    import math

    top_level = max(1, len(criteria) - 1)
    clamped = max(0.0, min(1.0, val_0_to_1))
    pos = round(clamped * top_level, 3)
    weights = [math.exp(-2.8 * (i - pos) ** 2) for i in range(top_level + 1)]
    total_w = sum(weights) or 1.0
    probs = {str(i): round(w / total_w, 4) for i, w in enumerate(weights)}
    return {
        "type": "score",
        "score": pos,
        "confidence": 0.78,
        "probabilities": probs,
    }


def _noul_answer(prob: float) -> dict[str, Any]:
    return {"type": "noul", "noul": round(max(0.0, min(1.0, prob)), 4)}


def _text_quality_features(
    text: str,
    banner_line1: str = "",
    banner_line2: str = "",
    expected_chars: float = 145.0,
    language: str = "ko",
) -> dict[str, float]:
    from shorts_v2.harness.korean_lint import detect_text_language, lint_text_localization

    combined = f"{banner_line1} {banner_line2} {text}".strip()
    lang = detect_text_language(combined, default_language=language)
    effective_chars = len(re.sub(r"\s+", "", text))
    lint_rep = lint_text_localization(combined, language=lang)

    if lang == "ja":
        has_cliche = any(c in combined for c in JAPANESE_CLICHE_OPENERS) or any(
            it.category == "cliche" for it in lint_rep.issues
        )
        has_dry = False
        drip_hits = sum(1 for m in JAPANESE_DRIP_MARKERS if m in combined)
    else:
        has_cliche = any(c in combined for c in CLICHE_OPENERS) or any(
            it.category == "cliche" for it in lint_rep.issues
        )
        has_dry = any(d in combined for d in DRY_TRANSLATION_PATTERNS)
        drip_hits = sum(1 for m in KOREAN_DRIP_MARKERS if m in combined)

    has_calque = lint_rep.calque_count > 0
    has_question_or_exclaim = any(ch in combined for ch in ("?", "!", "？", "！"))
    has_inner_thought = (
        ("(" in text and ")" in text)
        or ("（" in text and "）" in text)
        or ("「" in text and "」" in text)
    )

    banner_ok = (
        4 <= len(banner_line1.strip()) <= 16
        and 4 <= len(banner_line2.strip()) <= 16
    ) if (banner_line1 or banner_line2) else False

    hook_strength = 0.42
    if banner_ok:
        hook_strength += 0.24
    if has_question_or_exclaim:
        hook_strength += 0.12
    hook_strength += min(0.20, drip_hits * 0.05)
    if has_cliche:
        hook_strength -= 0.42
    if has_dry or has_calque:
        hook_strength -= 0.38

    comedy_strength = 0.42 + min(0.42, drip_hits * 0.09)
    if has_inner_thought:
        comedy_strength += 0.12
    if has_question_or_exclaim:
        comedy_strength += 0.08
    if has_dry or has_cliche or has_calque:
        comedy_strength -= 0.45

    cultural_strength = 0.46 + min(0.42, drip_hits * 0.08)
    if has_inner_thought:
        cultural_strength += 0.08
    if has_dry or has_cliche or has_calque:
        cultural_strength -= 0.46

    richness = min(1.0, effective_chars / max(10.0, expected_chars))
    return {
        "hook": max(0.05, min(0.98, hook_strength)),
        "comedy": max(0.05, min(0.98, comedy_strength)),
        "cultural": max(0.05, min(0.98, cultural_strength)),
        "richness": max(0.05, min(0.98, richness)),
        "clean_no_cliche": 0.12 if (has_cliche or has_dry or has_calque) else 0.93,
        "native_intuition": 0.14 if (has_calque or has_dry) else 0.94,
        "has_inner_thought": 0.94 if has_inner_thought else 0.58,
    }


class OfflineHeuristicEvaluator:
    """Explicitly labeled local dry-run stand-in for TypeSafeJevClient during CI / offline testing."""

    model = "heuristic_dry_run"

    def system_one(
        self,
        state: Any,
        questions: dict[str, dict[str, Any]],
        assets: dict[str, dict[str, str]] | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        answers: dict[str, Any] = {}
        st = state if isinstance(state, dict) else {"text": str(state)}
        lang = str(st.get("target_language", "ko"))

        # Extract candidate text & metadata cleanly
        line1 = str(st.get("top_banner", {}).get("line1", "")) if isinstance(st.get("top_banner"), dict) else ""
        line2 = str(st.get("top_banner", {}).get("line2", "")) if isinstance(st.get("top_banner"), dict) else ""
        is_hook_eval = ("opening_hook" in st) and ("full_script" not in st)
        main_text = str(
            st.get("opening_hook")
            or st.get("full_script")
            or st.get("text")
            or ""
        )
        beats_raw = st.get("beats") or []
        beat_subtitles = " ".join(
            str(b.get("subtitle", "")) for b in beats_raw if isinstance(b, dict)
        )
        has_inner_role = any(
            isinstance(b, dict) and b.get("role") in ("inner_thought", "dialogue", "punchline")
            for b in beats_raw
        )
        feat = _text_quality_features(
            f"{main_text} {beat_subtitles}".strip(),
            line1,
            line2,
            expected_chars=30.0 if is_hook_eval else 120.0,
            language=lang,
        )
        if has_inner_role:
            feat["has_inner_thought"] = max(feat["has_inner_thought"], 0.94)
        fx_count = int(st.get("visual_fx_count", 0))
        beat_count = int(st.get("beat_count", 0))
        has_freeze = bool(st.get("has_freeze_frame", False))
        has_credit = bool(st.get("has_credit", True))

        # Gate 0 — Source keyframe sheet + metadata
        src_meta = st.get("source_metadata") if isinstance(st.get("source_metadata"), dict) else {}
        src_img_path = st.get("_local_keyframes_sheet_path")
        src_sheet_ok = True
        if src_img_path and Path(src_img_path).exists():
            with Image.open(src_img_path) as im:
                src_sheet_ok = im.width >= 320 and im.height >= 320
        elif src_img_path:
            src_sheet_ok = False
        src_risk_ok = bool(src_meta.get("risk_approved", True)) and str(src_meta.get("risk_level", "low")) != "high"
        src_dur = float(src_meta.get("duration_sec", 15.0))
        src_dur_ok = 3.5 <= src_dur <= 65.0

        # Gate 1C — Voice delivery metadata
        vm = st.get("voice_manifest") if isinstance(st.get("voice_manifest"), dict) else {}
        v_backend = str(vm.get("backend", "unknown"))
        v_is_real = v_backend in ("voxcpm2_local", "voxcpm2_http", "pre_recorded")
        v_segs = vm.get("segments") if isinstance(vm.get("segments"), list) else []
        v_total = float(vm.get("total_narration_sec", 0.0))
        v_max_beat = float(vm.get("max_beat_dur", 0.0))
        v_min_cps = float(vm.get("min_chars_per_sec", 5.0))
        v_has_artifacts = bool(vm.get("has_tts_artifacts", False))
        v_pacing_ok = (len(v_segs) >= 3) and (12.0 <= v_total <= 52.0) and (v_max_beat <= 6.8)
        v_no_drag = (v_max_beat <= 7.0) and (v_min_cps >= 2.0)

        # Gate 2 — Multimodal video parity + motion telemetry
        qa_img_path = st.get("_local_qa_image_path")
        img_ok = True
        if qa_img_path and Path(qa_img_path).exists():
            with Image.open(qa_img_path) as im:
                img_ok = im.width >= 900 and im.height >= 900
        elif qa_img_path:
            img_ok = False
        live_motion_pct = float(st.get("live_motion_pct", 98.0))
        max_static_streak_sec = float(st.get("max_static_streak_sec", 0.1))
        motion_ok = live_motion_pct >= 85.0 and max_static_streak_sec <= 1.6

        # Dedicated Japanese Native Proofreader Gate (`jp-qa`, 3 isolated surfaces)
        from shorts_v2.harness.korean_lint import lint_japanese_text

        jp_lines_map = st.get("lines") if isinstance(st.get("lines"), dict) else {}
        jp_narr_list = st.get("narration_lines") if isinstance(st.get("narration_lines"), list) else []
        jp_narr_texts = [str(item.get("spoken_line", "")) for item in jp_narr_list if isinstance(item, dict)]
        jp_narr_tts_issues = [
            it
            for txt in jp_narr_texts
            for it in lint_japanese_text(txt, location="narr", check_tts_artifacts=True).issues
        ]
        jp_narr_has_symbol = any(it.category in ("tts_artifact", "tts_counter_trap") for it in jp_narr_tts_issues)
        jp_narr_clean = len(jp_narr_tts_issues) == 0
        jp_all_lines_clean = all(
            lint_japanese_text(str(txt), location=k, check_tts_artifacts=k.endswith("_narr")).passed
            for k, txt in jp_lines_map.items()
        )
        jp_screen_ok = img_ok and bool(st.get("deterministic_lint_passed", True))

        for qid, q in questions.items():
            qtype = q["type"]
            if qtype == "choice":
                # Deterministic comparison between first_candidate and second_candidate
                c1 = st.get("first_candidate", {})
                c2 = st.get("second_candidate", {})
                t1 = str(c1.get("text", ""))
                t2 = str(c2.get("text", ""))
                f1 = _text_quality_features(
                    t1,
                    str(c1.get("line1", "")),
                    str(c1.get("line2", "")),
                    expected_chars=260.0,
                    language=lang,
                )
                f2 = _text_quality_features(
                    t2,
                    str(c2.get("line1", "")),
                    str(c2.get("line2", "")),
                    expected_chars=260.0,
                    language=lang,
                )
                # Structured Shorts script with explicit subtitle/tsukkomi direction carries richer craft in H2H
                dir1 = 0.08 if ("[자막/속마음:" in t1 or "[字幕・ツッコミ:" in t1) else 0.0
                dir2 = 0.08 if ("[자막/속마음:" in t2 or "[字幕・ツッコミ:" in t2) else 0.0
                s1 = (
                    0.35 * f1["hook"]
                    + 0.30 * f1["comedy"]
                    + 0.15 * f1["cultural"]
                    + 0.20 * f1["clean_no_cliche"]
                    + 0.08 * f1["richness"]
                    + dir1
                )
                s2 = (
                    0.35 * f2["hook"]
                    + 0.30 * f2["comedy"]
                    + 0.15 * f2["cultural"]
                    + 0.20 * f2["clean_no_cliche"]
                    + 0.08 * f2["richness"]
                    + dir2
                )
                diff = max(-0.46, min(0.46, (s1 - s2) * 2.5))
                p1 = round(0.5 + diff, 4)
                p2 = round(1.0 - p1, 4)
                winner = "first_candidate" if p1 >= p2 else "second_candidate"
                answers[qid] = {
                    "type": "choice",
                    "choice": winner,
                    "confidence": round(abs(p1 - p2), 4),
                    "probabilities": {"first_candidate": p1, "second_candidate": p2},
                }
            elif qtype == "noul":
                if qid == "src_zero_agency_or_ip_risk":
                    answers[qid] = _noul_answer(0.95 if src_risk_ok else 0.14)
                elif qid == "src_blur_feasibility":
                    answers[qid] = _noul_answer(0.93 if (src_sheet_ok and src_risk_ok) else 0.25)
                elif qid == "src_want_to_watch_noul":
                    answers[qid] = _noul_answer(0.91 if (src_sheet_ok and src_risk_ok and src_dur_ok) else 0.28)
                elif qid == "vc_real_voice_authenticity":
                    answers[qid] = _noul_answer(0.96 if v_is_real else 0.12)
                elif qid == "vc_zero_dead_air_drag":
                    answers[qid] = _noul_answer(0.94 if v_no_drag else 0.22)
                elif qid == "vc_clean_spoken_orthography":
                    answers[qid] = _noul_answer(0.95 if not v_has_artifacts else 0.18)
                elif qid == "vc_want_to_keep_listening_noul":
                    answers[qid] = _noul_answer(
                        0.93 if (v_is_real and v_pacing_ok and v_no_drag and not v_has_artifacts) else 0.24
                    )
                elif qid == "jpq_has_tts_symbol_leak":
                    answers[qid] = _noul_answer(0.92 if jp_narr_has_symbol else 0.08)
                elif qid == "jpq_screen_has_hangul_or_tofu_or_clip":
                    answers[qid] = _noul_answer(0.08 if jp_screen_ok else 0.94)
                elif qid == "vq_would_replay_or_comment_noul":
                    answers[qid] = _noul_answer(0.91 if (img_ok and motion_ok and fx_count >= 2) else 0.35)
                elif "native_intuition" in qid:
                    answers[qid] = _noul_answer(feat["native_intuition"])
                elif "cliche" in qid or "dry" in qid or "boring" in qid:
                    answers[qid] = _noul_answer(feat["clean_no_cliche"])
                elif "foreign_text" in qid or "glitch" in qid:
                    answers[qid] = _noul_answer(0.95 if img_ok else 0.25)
                elif "transformative" in qid:
                    val = 0.92 if (fx_count >= 2 and feat["richness"] >= 0.7 and feat["clean_no_cliche"] > 0.5) else 0.22
                    answers[qid] = _noul_answer(val)
                elif "want_to_watch" in qid:
                    if qa_img_path:
                        base = 0.91 if (img_ok and motion_ok and fx_count >= 2 and has_freeze) else 0.34
                    else:
                        base = 0.45 * feat["hook"] + 0.35 * feat["comedy"] + 0.20 * min(feat["clean_no_cliche"], feat["native_intuition"])
                    answers[qid] = _noul_answer(base)
                else:
                    answers[qid] = _noul_answer(0.85 if has_credit else 0.35)
            elif qtype == "score":
                criteria = q.get("criteria", ["low", "mid", "high"])
                if qid.startswith("src_"):
                    if qid == "src_blur_feasibility":
                        v = 0.93 if (src_sheet_ok and src_risk_ok) else 0.35
                    else:
                        v = 0.92 if (src_sheet_ok and src_risk_ok and src_dur_ok) else 0.38
                    answers[qid] = _score_answer(v, criteria)
                elif qid.startswith("vc_"):
                    if qid == "vc_comedic_persona_fit":
                        v = 0.93 if (v_is_real and not v_has_artifacts) else 0.26
                    elif qid == "vc_beat_duration_pacing":
                        v = 0.93 if (v_pacing_ok and v_no_drag) else 0.34
                    else:
                        v = 0.91 if (v_is_real and v_pacing_ok) else 0.30
                    answers[qid] = _score_answer(v, criteria)
                elif qid.startswith("jpq_line_"):
                    lkey = qid[len("jpq_line_") :]
                    ltxt = str(jp_lines_map.get(lkey, ""))
                    lrep = lint_japanese_text(ltxt, location=lkey, check_tts_artifacts=lkey.endswith("_narr"))
                    v = 0.86 if lrep.passed else 0.18
                    answers[qid] = _score_answer(v, criteria)
                elif qid.startswith("jpq_"):
                    if qid in ("jpq_screen_japanese_accuracy", "jpq_screen_scene_alignment"):
                        v = 0.88 if jp_screen_ok else 0.20
                    elif qid == "jpq_spoken_naturalness":
                        v = 0.90 if jp_narr_clean else 0.22
                    elif qid == "jpq_slang_and_tone_fit":
                        v = 0.88 if jp_all_lines_clean else 0.24
                    elif qid == "jpq_calque_and_particle_strict":
                        v = 0.90 if jp_all_lines_clean else 0.18
                    elif qid.startswith("jpq_asr_b"):
                        import difflib

                        bkey = qid[len("jpq_asr_") :]
                        beats_map = st.get("beats") if isinstance(st.get("beats"), dict) else {}
                        entry = beats_map.get(bkey) if isinstance(beats_map.get(bkey), dict) else {}
                        if entry:
                            sim_b = difflib.SequenceMatcher(
                                None,
                                str(entry.get("intended", "")),
                                str(entry.get("asr", "")),
                            ).ratio()
                            v = 0.90 if sim_b >= 0.80 else 0.22
                        else:
                            v = 0.88 if jp_narr_clean else 0.22
                    elif qid == "jpq_asr_semantic_fidelity":
                        import difflib

                        asr_pairs = st.get("asr_pairs") if isinstance(st.get("asr_pairs"), list) else []
                        if asr_pairs:
                            sims = [
                                difflib.SequenceMatcher(
                                    None,
                                    str(p.get("intended_japanese", "")),
                                    str(p.get("whisper_asr_transcript", "")),
                                ).ratio()
                                for p in asr_pairs
                                if isinstance(p, dict)
                            ]
                            avg_s = sum(sims) / max(1, len(sims))
                            min_s = min(sims) if sims else 1.0
                            v = 0.90 if (avg_s >= 0.84 and min_s >= 0.78) else 0.22
                        else:
                            v = 0.88 if jp_narr_clean else 0.22
                    else:
                        v = 0.88 if jp_all_lines_clean else 0.22
                    answers[qid] = _score_answer(v, criteria)
                elif qid.startswith("vq_"):
                    if "banner" in qid:
                        v = 0.93 if (img_ok and feat["hook"] > 0.65) else 0.48
                    elif "subtitle" in qid:
                        v = 0.92 if (img_ok and beat_count >= 4) else 0.50
                    elif "transformative" in qid:
                        v = 0.95 if (fx_count >= 4 and has_freeze) else (0.72 if fx_count >= 2 else 0.25)
                    elif "ypp_distinct" in qid:
                        v = 0.94 if (img_ok and fx_count >= 2 and has_credit) else 0.42
                    elif "continuous_motion" in qid:
                        v = 0.96 if (img_ok and motion_ok) else 0.24
                    elif "glitch" in qid:
                        v = 0.94 if img_ok else 0.30
                    else:
                        v = 0.92 if (img_ok and motion_ok and fx_count >= 2 and has_freeze) else 0.38
                    answers[qid] = _score_answer(v, criteria)
                elif qid == "sc_cultural_trend_resonance":
                    answers[qid] = _score_answer(feat["cultural"], criteria)
                elif "hook" in qid or "banner" in qid:
                    answers[qid] = _score_answer(feat["hook"], criteria)
                elif "inner_thought" in qid:
                    answers[qid] = _score_answer(feat["has_inner_thought"], criteria)
                elif "transformative" in qid or "originality" in qid:
                    v = 0.93 if (fx_count >= 2 and feat["richness"] >= 0.75 and feat["clean_no_cliche"] > 0.5) else 0.30
                    answers[qid] = _score_answer(v, criteria)
                elif "comment" in qid:
                    v = 0.90 if any(tok in main_text for tok in ("댓글", "コメント", "?", "？")) else 0.55
                    answers[qid] = _score_answer(v, criteria)
                else:
                    v = 0.55 * feat["comedy"] + 0.30 * feat["richness"] + 0.15 * feat["clean_no_cliche"]
                    answers[qid] = _score_answer(v, criteria)

        return {
            "model": self.model,
            "answers": answers,
            "usage": {"input_tokens": 0, "output_tokens": 0},
        }

