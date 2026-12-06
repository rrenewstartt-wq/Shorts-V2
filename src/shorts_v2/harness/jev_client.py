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


def encode_image_asset(image_path: str | Path) -> dict[str, str]:
    """Encode a local PNG or JPEG file into a TypeSafe `assets` image payload."""
    p = Path(image_path).resolve()
    if not p.exists():
        raise FileNotFoundError(f"Image asset not found: {p}")
    ext = p.suffix.lower().lstrip(".")
    fmt = "png" if ext == "png" else "jpeg"
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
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


def _score_answer(val_0_to_1: float, criteria: list[Any]) -> dict[str, Any]:
    top_level = max(1, len(criteria) - 1)
    clamped = max(0.0, min(1.0, val_0_to_1))
    pos = round(clamped * top_level, 3)
    return {
        "type": "score",
        "score": pos,
        "confidence": 0.78,
        "probabilities": {str(i): 0.0 for i in range(top_level + 1)},
    }


def _noul_answer(prob: float) -> dict[str, Any]:
    return {"type": "noul", "noul": round(max(0.0, min(1.0, prob)), 4)}


def _text_quality_features(
    text: str,
    banner_line1: str = "",
    banner_line2: str = "",
    expected_chars: float = 145.0,
) -> dict[str, float]:
    from shorts_v2.harness.korean_lint import lint_korean_text

    combined = f"{banner_line1} {banner_line2} {text}".strip()
    effective_chars = len(re.sub(r"\s+", "", text))
    lint_rep = lint_korean_text(combined)
    has_cliche = any(c in combined for c in CLICHE_OPENERS) or any(
        it.category == "cliche" for it in lint_rep.issues
    )
    has_dry = any(d in combined for d in DRY_TRANSLATION_PATTERNS)
    has_calque = lint_rep.calque_count > 0
    drip_hits = sum(1 for m in KOREAN_DRIP_MARKERS if m in combined)
    has_question_or_exclaim = ("?" in combined) or ("!" in combined)
    has_inner_thought = "(" in text and ")" in text

    banner_ok = (
        4 <= len(banner_line1.strip()) <= 15
        and 4 <= len(banner_line2.strip()) <= 15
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

    richness = min(1.0, effective_chars / max(10.0, expected_chars))
    return {
        "hook": max(0.05, min(0.98, hook_strength)),
        "comedy": max(0.05, min(0.98, comedy_strength)),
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
            expected_chars=32.0 if is_hook_eval else 145.0,
        )
        if has_inner_role:
            feat["has_inner_thought"] = max(feat["has_inner_thought"], 0.94)
        fx_count = int(st.get("visual_fx_count", 0))
        beat_count = int(st.get("beat_count", 0))
        has_freeze = bool(st.get("has_freeze_frame", False))
        has_credit = bool(st.get("has_credit", True))
        qa_img_path = st.get("_local_qa_image_path")
        img_ok = True
        if qa_img_path and Path(qa_img_path).exists():
            with Image.open(qa_img_path) as im:
                img_ok = im.width >= 900 and im.height >= 900

        for qid, q in questions.items():
            qtype = q["type"]
            if qtype == "choice":
                # Deterministic comparison between first_candidate and second_candidate
                c1 = st.get("first_candidate", {})
                c2 = st.get("second_candidate", {})
                f1 = _text_quality_features(
                    str(c1.get("text", "")),
                    str(c1.get("line1", "")),
                    str(c1.get("line2", "")),
                )
                f2 = _text_quality_features(
                    str(c2.get("text", "")),
                    str(c2.get("line1", "")),
                    str(c2.get("line2", "")),
                )
                s1 = 0.45 * f1["hook"] + 0.35 * f1["comedy"] + 0.20 * f1["clean_no_cliche"]
                s2 = 0.45 * f2["hook"] + 0.35 * f2["comedy"] + 0.20 * f2["clean_no_cliche"]
                # Slightly break ties in favor of richer transformative copy
                s1 += 0.04 * f1["richness"]
                s2 += 0.04 * f2["richness"]
                diff = max(-0.46, min(0.46, (s1 - s2) * 2.2))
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
                if "native_intuition" in qid:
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
                        base = 0.90 if (img_ok and fx_count >= 2 and has_freeze) else 0.42
                    else:
                        base = 0.45 * feat["hook"] + 0.35 * feat["comedy"] + 0.20 * min(feat["clean_no_cliche"], feat["native_intuition"])
                    answers[qid] = _noul_answer(base)
                else:
                    answers[qid] = _noul_answer(0.85 if has_credit else 0.35)
            elif qtype == "score":
                criteria = q.get("criteria", ["low", "mid", "high"])
                if qid.startswith("vq_"):
                    if "banner" in qid:
                        v = 0.93 if (img_ok and feat["hook"] > 0.65) else 0.48
                    elif "subtitle" in qid:
                        v = 0.92 if (img_ok and beat_count >= 4) else 0.50
                    elif "transformative" in qid:
                        v = 0.95 if (fx_count >= 4 and has_freeze) else (0.70 if fx_count >= 2 else 0.25)
                    elif "glitch" in qid:
                        v = 0.94 if img_ok else 0.30
                    else:
                        v = 0.91 if (img_ok and fx_count >= 2 and has_freeze) else 0.45
                    answers[qid] = _score_answer(v, criteria)
                elif "hook" in qid or "banner" in qid:
                    answers[qid] = _score_answer(feat["hook"], criteria)
                elif "inner_thought" in qid:
                    answers[qid] = _score_answer(feat["has_inner_thought"], criteria)
                elif "transformative" in qid or "originality" in qid:
                    v = 0.93 if (fx_count >= 2 and feat["richness"] >= 0.75 and feat["clean_no_cliche"] > 0.5) else 0.30
                    answers[qid] = _score_answer(v, criteria)
                elif "comment" in qid:
                    v = 0.90 if ("댓글" in main_text or "?" in main_text) else 0.55
                    answers[qid] = _score_answer(v, criteria)
                else:
                    v = 0.55 * feat["comedy"] + 0.30 * feat["richness"] + 0.15 * feat["clean_no_cliche"]
                    answers[qid] = _score_answer(v, criteria)

        return {
            "model": self.model,
            "answers": answers,
            "usage": {"input_tokens": 0, "output_tokens": 0},
        }
