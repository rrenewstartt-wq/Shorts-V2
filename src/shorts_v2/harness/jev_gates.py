"""5-Stage Diverse Multi-Scorer TypeSafe Jev 95+ Gate System (`v1.2`).

Stages & 23 Diverse Named Scorers:
- Gate 0  (`evaluate_source_gate_0`):  4 scorers — Sourcing & Visual Comedy Premise (raw keyframes sheet + rights)
- Gate 1A (`evaluate_hook_gate_1a`):   4 scorers — 0.5s Scroll-Stop Hook & 2-Line Banner Duel + H2H
- Gate 1B (`evaluate_script_gate_1b`): 6 scorers — Bilingual Comedy Script, Cultural Trend Resonance & YPP + H2H
- Gate 1C (`evaluate_voice_gate_1c`):  4 scorers — VoxCPM2 Real Voice Delivery, Pacing & Spoken Clarity
- Gate 2  (`evaluate_video_gate_2`):   5 scorers — Multimodal Video Parity (`qa_frames.png` + 30fps live motion + final verdict)

Every stage logs round-by-round iterations to `jev_audit/iteration_log.json`, enforces `>= 95.0` AND
`'보고 싶다'`, and rolls up into `jev_audit/full_5stage_verdict.{json,md}`.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from shorts_v2.config import AppConfig
from shorts_v2.harness.jev_client import (
    OfflineHeuristicEvaluator,
    TypeSafeJevClient,
    encode_image_asset,
)
from shorts_v2.harness.jev_questions import (
    HOOK_H2H_QUESTIONS,
    HOOK_QUESTIONS,
    HOOK_SCORER_GROUPS,
    HOOK_THRESHOLDS,
    HOOK_WEIGHTS,
    SCRIPT_H2H_QUESTIONS,
    SCRIPT_QUESTIONS,
    SCRIPT_SCORER_GROUPS,
    SCRIPT_THRESHOLDS,
    SOURCE_QUESTIONS,
    SOURCE_SCORER_GROUPS,
    SOURCE_THRESHOLDS,
    VIDEO_PARITY_QUESTIONS,
    VIDEO_SCORER_GROUPS,
    VIDEO_THRESHOLDS,
    VIDEO_WEIGHTS,
    VOICE_QUESTIONS,
    VOICE_SCORER_GROUPS,
    VOICE_THRESHOLDS,
)
from shorts_v2.harness.korean_lint import (
    detect_plan_language,
    detect_text_language,
    lint_script_localization,
    lint_text_localization,
)
from shorts_v2.harness.state import file_sha256, utc_now_iso
from shorts_v2.models import EffectType, EpisodePlan
from shorts_v2.utils.media import measure_live_motion_metrics, probe_media, run_ffmpeg


class HookCandidate(BaseModel):
    id: str
    line1: str
    line2: str
    opening_hook: str


class SourceGateReport(BaseModel):
    gate: str = "gate_0_source"
    episode_id: str
    evaluated_at: str = Field(default_factory=utc_now_iso)
    round_number: int = 1
    evaluation_mode: str  # "jev_live" | "heuristic_dry_run"
    model: str
    keyframes_sheet_path: str
    raw_grand_score: float
    source_jev_95_score: float
    want_to_watch_prob: float
    rights_safety_prob: float
    watch_verdict_binary: str  # "보고 싶다" | "보기 싫다"
    passed_95: bool
    scorer_scores: dict[str, dict[str, float]] = Field(default_factory=dict)
    question_scores: dict[str, float] = Field(default_factory=dict)
    failures: list[str] = Field(default_factory=list)
    fix_priorities: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


def compute_banner_sha256(line1: str, line2: str) -> str:
    """Stable SHA-256 digest of the 2-line top hook banner so stale Hook Gate passes are detected."""
    payload = f"{(line1 or '').strip()}\n{(line2 or '').strip()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def compute_script_text_sha256(plan: EpisodePlan) -> str:
    """Stable SHA-256 digest of all viewer-facing copy (banner, beats, subtitles, badges, YT copy)."""
    canonical = {
        "banner": [plan.top_banner.line1.strip(), plan.top_banner.line2.strip()],
        "beats": [
            {
                "i": b.index,
                "n": b.narration_text.strip(),
                "s": b.subtitle_text.strip(),
                "c": [c.strip() for c in b.subtitle_chunks],
                "fx": [fx.label.strip() for fx in b.effects],
            }
            for b in plan.beats
        ],
        "yt_title": plan.youtube.title.strip(),
        "yt_pin": plan.youtube.pinned_comment.strip(),
    }
    blob = json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


class HookGateReport(BaseModel):
    gate: str = "gate_1a_hook"
    episode_id: str
    target_language: str = "ko"
    evaluated_at: str = Field(default_factory=utc_now_iso)
    round_number: int = 1
    evaluation_mode: str  # "jev_live" | "heuristic_dry_run"
    model: str
    candidate_count: int
    winner_id: str
    winner_line1: str
    winner_line2: str
    winner_opening_hook: str
    banner_sha256: str = ""
    winner_raw_score: float
    ref_baseline_raw_score: float
    hook_jev_95_score: float
    winner_want_to_watch_prob: float
    winner_zero_cliche_prob: float
    h2h_prefer_click_pct: float
    watch_verdict_binary: str  # "보고 싶다" | "보기 싫다"
    passed_95: bool
    scorer_scores: dict[str, dict[str, float]] = Field(default_factory=dict)
    failures: list[str] = Field(default_factory=list)
    candidate_rankings: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


class ScriptGateReport(BaseModel):
    gate: str = "gate_1b_script"
    episode_id: str
    target_language: str = "ko"
    evaluated_at: str = Field(default_factory=utc_now_iso)
    round_number: int = 1
    evaluation_mode: str
    model: str
    script_text_sha256: str = ""
    raw_grand_score: float
    ref_baseline_raw_score: float
    script_jev_95_score: float
    want_to_watch_prob: float
    zero_dry_prob: float
    native_intuition_prob: float = 1.0
    zero_boring_filler_prob: float
    h2h_avg_prefer_watch_win_pct: float
    watch_verdict_binary: str
    passed_95: bool
    scorer_scores: dict[str, dict[str, float]] = Field(default_factory=dict)
    localization_lint_issues: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
    rewrite_priorities: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


class VoiceGateReport(BaseModel):
    gate: str = "gate_1c_voice"
    episode_id: str
    target_language: str = "ko"
    evaluated_at: str = Field(default_factory=utc_now_iso)
    round_number: int = 1
    evaluation_mode: str
    model: str
    backend: str
    sample_rate: int = 48000
    segment_count: int = 0
    total_narration_sec: float = 0.0
    max_beat_dur_sec: float = 0.0
    min_chars_per_sec: float = 0.0
    raw_grand_score: float
    voice_jev_95_score: float
    want_to_listen_prob: float
    real_voice_prob: float
    watch_verdict_binary: str
    passed_95: bool
    scorer_scores: dict[str, dict[str, float]] = Field(default_factory=dict)
    spoken_lint_issues: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
    fix_priorities: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


class VideoGateReport(BaseModel):
    gate: str = "gate_2_video"
    episode_id: str
    target_language: str = "ko"
    evaluated_at: str = Field(default_factory=utc_now_iso)
    round_number: int = 1
    evaluation_mode: str
    model: str
    qa_frames_png: str
    final_mp4_sha256: str
    live_motion_pct: float = 100.0
    max_static_streak_sec: float = 0.0
    raw_grand_score: float
    video_parity_95_score: float
    watch_desire_score: float
    zero_glitches_score: float
    transformative_fx_score: float
    zero_foreign_text_prob: float = 1.0
    want_to_watch_prob: float
    would_replay_or_comment_prob: float = 1.0
    watch_verdict_binary: str
    passed_95: bool
    axis_scores: dict[str, dict[str, float]] = Field(default_factory=dict)
    scorer_scores: dict[str, dict[str, float]] = Field(default_factory=dict)
    failures: list[str] = Field(default_factory=list)
    visual_fix_priorities: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


class Full5StageVerdictReport(BaseModel):
    episode_id: str
    generated_at: str = Field(default_factory=utc_now_iso)
    stages_evaluated: int
    stages_passed_95: int
    stages_total: int = 5
    total_scorers_evaluated: int
    all_live_jev: bool
    all_passed_95: bool
    final_watch_verdict: str  # "보고 싶다" | "보기 싫다"
    stage_summaries: list[dict[str, Any]] = Field(default_factory=list)
    next_fix_actions: list[str] = Field(default_factory=list)


def _norm_answer_0_100(ans: dict[str, Any], q_def: dict[str, Any]) -> float:
    if ans["type"] == "noul":
        return round(float(ans["noul"]) * 100.0, 2)
    if ans["type"] == "score":
        top = max(1, len(q_def.get("criteria", ["0", "1"])) - 1)
        return round((float(ans["score"]) / top) * 100.0, 2)
    return 0.0


def _parity_score(raw: float, ref_raw: float) -> float:
    """Compute reference-parity score on a 0..100 scale anchored to viral reference baseline."""
    baseline = max(65.0, min(90.0, ref_raw))
    ratio = raw / baseline
    # Parity reaches 95+ when our raw score matches or exceeds the viral benchmark cleanly
    parity = 95.0 * ratio if ratio <= 1.0 else min(100.0, 95.0 + (ratio - 1.0) * 35.0)
    return round(max(0.0, min(100.0, parity)), 2)


def load_viral_corpus(cfg: AppConfig, language: str = "ko") -> list[dict[str, Any]]:
    """Load same-language viral humor Shorts benchmark corpus (`ko` or `ja`)."""
    if language == "ja":
        jp_path = cfg.project_root / "references" / "viral_shorts_corpus_jp.json"
        if jp_path.exists():
            data = json.loads(jp_path.read_text(encoding="utf-8"))
            return list(data.get("entries", []))
    corpus_path = cfg.project_root / "references" / "viral_shorts_corpus.json"
    if not corpus_path.exists():
        return []
    data = json.loads(corpus_path.read_text(encoding="utf-8"))
    return list(data.get("entries", []))


def _resolve_evaluator(offline_eval: bool) -> tuple[Any, str]:
    if offline_eval:
        return OfflineHeuristicEvaluator(), "heuristic_dry_run"
    client = TypeSafeJevClient()
    return client, "jev_live"


def _add_usage(acc: dict[str, int], resp: dict[str, Any]) -> None:
    u = resp.get("usage", {})
    acc["input_tokens"] = acc.get("input_tokens", 0) + int(u.get("input_tokens", 0))
    acc["output_tokens"] = acc.get("output_tokens", 0) + int(u.get("output_tokens", 0))


def _order_swapped_h2h(
    evaluator: Any,
    ours: dict[str, Any],
    ref: dict[str, Any],
    questions: dict[str, dict[str, Any]],
    qid: str,
    usage_acc: dict[str, int],
    target_language: str = "ko",
) -> float:
    """Run order-swapped A/B + B/A head-to-head choice to eliminate positional bias. Returns our win prob [0..100]."""
    r_ab = evaluator.system_one(
        state={"target_language": target_language, "first_candidate": ours, "second_candidate": ref},
        questions=questions,
    )
    _add_usage(usage_acc, r_ab)
    p_ab = float(r_ab["answers"][qid]["probabilities"].get("first_candidate", 0.5))

    r_ba = evaluator.system_one(
        state={"target_language": target_language, "first_candidate": ref, "second_candidate": ours},
        questions=questions,
    )
    _add_usage(usage_acc, r_ba)
    p_ba = float(r_ba["answers"][qid]["probabilities"].get("second_candidate", 0.5))

    return round(((p_ab + p_ba) / 2.0) * 100.0, 2)


def _build_keyframes_sheet(episode_dir: Path) -> Path:
    """Create or refresh a compact 3x2 JPEG contact sheet of raw clip keyframes for Gate 0 multimodal Jev."""
    kf_dir = episode_dir / "keyframes"
    sheet_path = kf_dir / "keyframes_sheet.jpg"
    kf_dir.mkdir(parents=True, exist_ok=True)

    candidates = sorted(
        p
        for p in kf_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() in (".jpg", ".jpeg", ".png")
        and p.name != "keyframes_sheet.jpg"
    )

    source_mp4 = episode_dir / "source.mp4"
    if len(candidates) < 2 and source_mp4.exists():
        info = probe_media(source_mp4)
        dur = max(1.0, info.duration_sec)
        for idx in range(6):
            t = max(0.05, min(dur - 0.05, dur * (idx + 0.5) / 6.0))
            out_img = kf_dir / f"frame_{idx + 1:02d}.jpg"
            run_ffmpeg(
                [
                    "-y",
                    "-ss",
                    f"{t:.3f}",
                    "-i",
                    str(source_mp4),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "3",
                    str(out_img),
                ]
            )
        candidates = sorted(
            p
            for p in kf_dir.iterdir()
            if p.is_file()
            and p.suffix.lower() in (".jpg", ".jpeg", ".png")
            and p.name != "keyframes_sheet.jpg"
        )

    if not candidates:
        qa_fallback = episode_dir / "qa_frames.png"
        if qa_fallback.exists():
            return qa_fallback
        raise FileNotFoundError(
            f"No keyframes or source.mp4 found in {episode_dir} to build Gate 0 keyframes_sheet.jpg"
        )

    # Pick up to 6 evenly spaced frames
    if len(candidates) > 6:
        step = (len(candidates) - 1) / 5.0
        picked = [candidates[round(i * step)] for i in range(6)]
    else:
        picked = candidates[:6]

    cols, rows = 3, 2
    cell_w, cell_h = 320, 540
    canvas = Image.new("RGB", (cols * cell_w, rows * cell_h), (16, 19, 28))
    for i, img_p in enumerate(picked):
        r, c = divmod(i, cols)
        with Image.open(img_p) as im:
            rgb = im.convert("RGB")
            fitted = ImageOps.contain(rgb, (cell_w - 8, cell_h - 8))
            ox = c * cell_w + (cell_w - fitted.width) // 2
            oy = r * cell_h + (cell_h - fitted.height) // 2
            canvas.paste(fitted, (ox, oy))

    canvas.save(sheet_path, format="JPEG", quality=86)
    return sheet_path


def _append_iteration_ledger(
    episode_dir: Path,
    gate: str,
    evaluation_mode: str,
    model: str,
    parity_95_score: float,
    raw_grand_score: float,
    watch_verdict_binary: str,
    passed_95: bool,
    scorer_scores: dict[str, dict[str, float]],
    failures: list[str],
) -> int:
    """Append this evaluation round to `jev_audit/iteration_log.json` and return the 1-indexed round number."""
    out_dir = episode_dir / "jev_audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "iteration_log.json"
    entries: list[dict[str, Any]] = []
    if log_path.exists():
        try:
            entries = json.loads(log_path.read_text(encoding="utf-8"))
            if not isinstance(entries, list):
                entries = []
        except json.JSONDecodeError:
            entries = []

    round_num = sum(1 for e in entries if e.get("gate") == gate) + 1
    entries.append(
        {
            "round": round_num,
            "gate": gate,
            "evaluated_at": utc_now_iso(),
            "evaluation_mode": evaluation_mode,
            "model": model,
            "parity_95_score": parity_95_score,
            "raw_grand_score": raw_grand_score,
            "watch_verdict_binary": watch_verdict_binary,
            "passed_95": passed_95,
            "scorer_parities": {k: v.get("parity", v.get("raw", 0.0)) for k, v in scorer_scores.items()},
            "failures": failures,
        }
    )
    log_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return round_num


# ===========================================================================
# Gate 0 — Sourcing & Visual Comedy Premise (4 Diverse Scorers)
# ===========================================================================

def evaluate_source_gate_0(
    episode_dir: Path,
    cfg: AppConfig,
    plan: EpisodePlan | None = None,
    offline_eval: bool = False,
) -> SourceGateReport:
    """Evaluate raw clip keyframes & metadata across 4 diverse Jev scorers BEFORE investing in scripting."""
    evaluator, eval_mode = _resolve_evaluator(offline_eval)
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}

    cand_path = episode_dir / "candidate.json"
    source_meta: dict[str, Any] = {}
    episode_id = plan.episode_id if plan else episode_dir.name
    if cand_path.exists():
        cand_raw = json.loads(cand_path.read_text(encoding="utf-8"))
        episode_id = str(cand_raw.get("id") or episode_id)
        risk = cand_raw.get("risk") if isinstance(cand_raw.get("risk"), dict) else {}
        source_meta = {
            "title": str(cand_raw.get("title", "")),
            "platform": str(cand_raw.get("platform", "Reddit")),
            "subreddit": str(cand_raw.get("subreddit", "")),
            "duration_sec": float(cand_raw.get("duration_sec", 15.0)),
            "viral_score": float(cand_raw.get("viral_score", 0.0)),
            "risk_level": str(risk.get("level", "low")),
            "risk_approved": bool(risk.get("approved", True)),
            "matched_agencies": list(risk.get("matched_agencies", [])),
            "risk_reasons": list(risk.get("reasons", [])),
        }
    elif plan is not None:
        source_meta = {
            "title": plan.concept_summary or f"{plan.top_banner.line1} {plan.top_banner.line2}",
            "subreddit": "local",
            "duration_sec": float(plan.source_duration_sec),
            "viral_score": 80.0,
            "risk_level": "low",
            "risk_approved": True,
            "risk_flags": [],
        }

    sheet_path = _build_keyframes_sheet(episode_dir)
    img_placeholder = "{{KEYFRAMES_SHEET_IMAGE_01}}"
    assets = None if offline_eval else {img_placeholder: encode_image_asset(sheet_path)}
    state: dict[str, Any] = {
        "keyframes_sheet_image": img_placeholder,
        "title": source_meta.get("title", ""),
        "duration_sec": source_meta.get("duration_sec", 15.0),
        "source_metadata": source_meta,
    }
    if offline_eval:
        state["_local_keyframes_sheet_path"] = str(sheet_path.resolve())

    resp = evaluator.system_one(state=state, questions=SOURCE_QUESTIONS, assets=assets)
    _add_usage(usage, resp)
    model_used = resp.get("model", getattr(evaluator, "model", "jev-latest"))
    ans = resp["answers"]

    q_scores = {qid: _norm_answer_0_100(ans[qid], SOURCE_QUESTIONS[qid]) for qid in SOURCE_QUESTIONS}
    scorer_scores: dict[str, dict[str, float]] = {}
    raw_grand = 0.0
    for gname, gdef in SOURCE_SCORER_GROUPS.items():
        g_raw = round(sum(q_scores[q] for q in gdef["questions"]) / len(gdef["questions"]), 2)
        g_par = _parity_score(g_raw, 76.0)
        scorer_scores[gname] = {
            "raw": g_raw,
            "ref_baseline": 76.0,
            "parity": g_par,
            "weight": float(gdef["weight"]),
        }
        raw_grand += g_raw * float(gdef["weight"])

    raw_grand = round(raw_grand, 2)
    want_prob = round(float(ans["src_want_to_watch_noul"]["noul"]), 4)
    rights_prob = round(float(ans["src_zero_agency_or_ip_risk"]["noul"]), 4)
    source_95 = round(min(100.0, _parity_score(raw_grand, 76.0) * (0.90 + 0.10 * want_prob)), 2)

    verdict = (
        "보고 싶다"
        if (
            want_prob >= SOURCE_THRESHOLDS["min_want_to_watch_prob"]
            and rights_prob >= SOURCE_THRESHOLDS["min_rights_safety_prob"]
            and bool(source_meta.get("risk_approved", True))
        )
        else "보기 싫다"
    )
    min_scorer_par = min(v["parity"] for v in scorer_scores.values())
    failures: list[str] = []
    if not bool(source_meta.get("risk_approved", True)):
        failures.append("원본 클립 에이전시/저작권 리스크 승인 실패 (`risk.approved=False`)")
    if source_95 < SOURCE_THRESHOLDS["min_parity_score"]:
        failures.append(f"source_jev_95_score 미달 ({source_95} < {SOURCE_THRESHOLDS['min_parity_score']})")
    if raw_grand < SOURCE_THRESHOLDS["min_raw_grand_score"]:
        failures.append(f"raw_grand_score 미달 ({raw_grand} < {SOURCE_THRESHOLDS['min_raw_grand_score']})")
    if want_prob < SOURCE_THRESHOLDS["min_want_to_watch_prob"]:
        failures.append(f"소재 '보고 싶다' 확률 미달 ({want_prob:.2f} < {SOURCE_THRESHOLDS['min_want_to_watch_prob']})")
    if rights_prob < SOURCE_THRESHOLDS["min_rights_safety_prob"]:
        failures.append(f"에이전시·IP 무위험 확률 미달 ({rights_prob:.2f} < {SOURCE_THRESHOLDS['min_rights_safety_prob']})")
    if min_scorer_par < SOURCE_THRESHOLDS["min_scorer_parity"]:
        failures.append(f"최저 스코어러 패리티 미달 ({min_scorer_par} < {SOURCE_THRESHOLDS['min_scorer_parity']})")

    fix_priorities = [
        {"question_id": qid, "score": sc, "instruction": SOURCE_QUESTIONS[qid]["instructions"]}
        for qid, sc in sorted(q_scores.items(), key=lambda kv: kv[1])[:3]
    ]
    passed = len(failures) == 0
    round_num = _append_iteration_ledger(
        episode_dir=episode_dir,
        gate="gate_0_source",
        evaluation_mode=eval_mode,
        model=model_used,
        parity_95_score=source_95,
        raw_grand_score=raw_grand,
        watch_verdict_binary=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        failures=failures,
    )
    report = SourceGateReport(
        episode_id=episode_id,
        round_number=round_num,
        evaluation_mode=eval_mode,
        model=model_used,
        keyframes_sheet_path=str(sheet_path.resolve()),
        raw_grand_score=raw_grand,
        source_jev_95_score=source_95,
        want_to_watch_prob=want_prob,
        rights_safety_prob=rights_prob,
        watch_verdict_binary=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        question_scores=q_scores,
        failures=failures,
        fix_priorities=fix_priorities,
        usage=usage,
    )
    _save_jev_report(episode_dir, "source_gate_latest", report, _render_source_md(report))
    build_full_5stage_verdict(episode_dir)
    return report


# ===========================================================================
# Gate 1A — Hook Team 4-Scorer Evaluation + Viral H2H
# ===========================================================================

def build_default_hook_candidates(plan: EpisodePlan, language: str = "ko") -> list[HookCandidate]:
    """Generate 5 distinct competing Shorts hook variants (`ko` or `ja`) seeded from the episode plan."""
    opening = plan.beats[0].narration_text if plan.beats else plan.concept_summary
    if language == "ja":
        return [
            HookCandidate(
                id="hook_01_plan_primary",
                line1=plan.top_banner.line1,
                line2=plan.top_banner.line2,
                opening_hook=opening,
            ),
            HookCandidate(
                id="hook_02_jp_tsukkomi_twist",
                line1="みんな油断してたのに",
                line2="3秒で現場が凍りついた瞬間",
                opening_hook="最初はみんな普通に笑って見てたんですが、たった3秒でまさかの大惨事になっちゃいます！",
            ),
            HookCandidate(
                id="hook_03_jp_confidence_fail",
                line1="ドヤ顔MAXだったのに",
                line2="メンタル崩壊した最強オチ",
                opening_hook="さっきまで完璧な自信満々だったのに、次の瞬間、予想外の展開で一撃ノックアウトされます。",
            ),
            HookCandidate(
                id="hook_04_jp_buzz_curiosity",
                line1="海外でガチバズりした",
                line2="想像超えのどんでん返し",
                opening_hook="海外SNSでコメント欄が大爆笑したこの動画、最後まで見たらツッコミが止まらなくなりますよ！",
            ),
            HookCandidate(
                id="hook_05_jp_instant_regret",
                line1="たった3秒見ただけで",
                line2="笑いこらえられない理由",
                opening_hook="ちょっと待って、今の表情の変化見逃さないで！予想と真逆のオチが秒で炸裂します！",
            ),
        ]

    return [
        HookCandidate(
            id="hook_01_plan_primary",
            line1=plan.top_banner.line1,
            line2=plan.top_banner.line2,
            opening_hook=opening,
        ),
        HookCandidate(
            id="hook_02_irony_contrast",
            line1="다들 방심하고 있다가",
            line2="3초 만에 뒤집힌 레전드",
            opening_hook="처음엔 다들 별일 없겠지 하고 지켜봤는데, 딱 3초 만에 현장 분위기 완전히 뒤집혀 버립니다!",
        ),
        HookCandidate(
            id="hook_03_inner_thought",
            line1="자신감 풀충전 했다가",
            line2="멘탈 산산조각 난 결말",
            opening_hook="주인공 표정만 보면 이미 승리가 확정된 얼굴인데, 예상 적중 0% 반전이 바로 터져버리는데요?",
        ),
        HookCandidate(
            id="hook_04_curiosity_reason",
            line1="해외에서 조회수 터진",
            line2="상상 초월 반전 영상",
            opening_hook="해외 레딧에서 순식간에 난리 난 이 영상, 끝까지 보시면 왜 댓글창이 폭발했는지 바로 아실 겁니다!",
        ),
        HookCandidate(
            id="hook_05_direct_punch",
            line1="딱 3초만 지켜보면",
            line2="웃음 참기 실패하는 이유",
            opening_hook="잠깐만요, 지금 표정 변화 놓치지 마세요! 예상했던 전개랑 정반대로 흘러가는데 진짜 웃음 못 참습니다!",
        ),
    ]


def evaluate_hook_gate_1a(
    plan: EpisodePlan,
    episode_dir: Path,
    cfg: AppConfig,
    candidates: list[HookCandidate] | None = None,
    offline_eval: bool = False,
) -> HookGateReport:
    """Evaluate >=5 competing hooks with 4 diverse Jev scorers + order-swapped same-language viral H2H."""
    evaluator, eval_mode = _resolve_evaluator(offline_eval)
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
    target_lang = detect_plan_language(plan, default_language=cfg.planning.default_language)

    hooks_file = episode_dir / "harness" / "hooks_candidates.json"
    if candidates is None:
        if hooks_file.exists():
            raw = json.loads(hooks_file.read_text(encoding="utf-8"))
            candidates = [HookCandidate.model_validate(item) for item in raw]
            # Structural fix: ALWAYS ensure the live `episode.json` top_banner is evaluated as a candidate
            # so manual/agent edits to `plan.top_banner` are never silently dropped or reverted to stale JSON!
            cur_l1 = (plan.top_banner.line1 or "").strip()
            cur_l2 = (plan.top_banner.line2 or "").strip()
            if cur_l1 and not any(
                c.line1.strip() == cur_l1 and c.line2.strip() == cur_l2 for c in candidates
            ):
                live_opening = " ".join(
                    b.narration_text.strip() for b in plan.beats[:2] if b.narration_text.strip()
                )
                candidates.insert(
                    0,
                    HookCandidate(
                        id="live_plan_banner",
                        line1=cur_l1,
                        line2=cur_l2,
                        opening_hook=live_opening or (candidates[0].opening_hook if candidates else ""),
                    ),
                )
                hooks_file.write_text(
                    json.dumps([c.model_dump() for c in candidates], ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
        else:
            candidates = build_default_hook_candidates(plan, language=target_lang)
            hooks_file.parent.mkdir(parents=True, exist_ok=True)
            hooks_file.write_text(
                json.dumps([c.model_dump() for c in candidates], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    else:
        hooks_file.parent.mkdir(parents=True, exist_ok=True)
        hooks_file.write_text(
            json.dumps([c.model_dump() for c in candidates], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    corpus = load_viral_corpus(cfg, language=target_lang)
    rankings: list[dict[str, Any]] = []
    model_used = getattr(evaluator, "model", "jev-latest")

    for cand in candidates:
        st = {
            "target_language": target_lang,
            "top_banner": {"line1": cand.line1, "line2": cand.line2},
            "opening_hook": cand.opening_hook,
            "episode_concept": plan.concept_summary,
        }
        resp = evaluator.system_one(state=st, questions=HOOK_QUESTIONS)
        _add_usage(usage, resp)
        model_used = resp.get("model", model_used)
        ans = resp["answers"]

        q_scores = {qid: _norm_answer_0_100(ans[qid], HOOK_QUESTIONS[qid]) for qid in HOOK_QUESTIONS}
        dim_scores = {qid: q_scores[qid] for qid in HOOK_WEIGHTS}
        raw_score = round(sum(dim_scores[k] * w for k, w in HOOK_WEIGHTS.items()), 2)
        want_prob = float(ans["ht_want_to_watch"]["noul"])
        zero_cliche_prob = float(ans["ht_zero_cliche_or_dry_translation"]["noul"])
        # Penalize cliché/dry openings cleanly in code
        effective_raw = round(raw_score * (0.65 + 0.35 * zero_cliche_prob), 2)

        rankings.append(
            {
                "id": cand.id,
                "line1": cand.line1,
                "line2": cand.line2,
                "opening_hook": cand.opening_hook,
                "raw_score": effective_raw,
                "want_to_watch_prob": round(want_prob, 4),
                "zero_cliche_prob": round(zero_cliche_prob, 4),
                "dimensions": dim_scores,
                "all_q_scores": q_scores,
            }
        )

    rankings.sort(key=lambda r: (r["raw_score"], r["want_to_watch_prob"]), reverse=True)
    winner = rankings[0]

    # Reference baseline + symmetric order-swapped H2H against up to 3 same-language viral corpus entries
    ref_raws: list[float] = []
    ref_group_avgs: dict[str, list[float]] = {g: [] for g in HOOK_SCORER_GROUPS}
    h2h_wins: list[float] = []
    winner_payload = {
        "line1": winner["line1"],
        "line2": winner["line2"],
        "text": winner["opening_hook"],
    }
    for ref in corpus[:3]:
        ref_st = {
            "target_language": target_lang,
            "top_banner": ref["top_banner"],
            "opening_hook": ref["opening_hook"],
            "episode_concept": ref.get("archetype", ""),
        }
        ref_resp = evaluator.system_one(state=ref_st, questions=HOOK_QUESTIONS)
        _add_usage(usage, ref_resp)
        ref_ans = ref_resp["answers"]
        r_raw = sum(
            _norm_answer_0_100(ref_ans[k], HOOK_QUESTIONS[k]) * w
            for k, w in HOOK_WEIGHTS.items()
        )
        ref_raws.append(r_raw)
        for gname, gdef in HOOK_SCORER_GROUPS.items():
            g_ref_raw = sum(
                _norm_answer_0_100(ref_ans[q], HOOK_QUESTIONS[q]) for q in gdef["questions"]
            ) / len(gdef["questions"])
            ref_group_avgs[gname].append(g_ref_raw)

        ref_payload = {
            "line1": ref["top_banner"]["line1"],
            "line2": ref["top_banner"]["line2"],
            "text": ref["opening_hook"],
        }
        h2h_wins.append(
            _order_swapped_h2h(
                evaluator,
                ours=winner_payload,
                ref=ref_payload,
                questions=HOOK_H2H_QUESTIONS,
                qid="h2h_prefer_click",
                usage_acc=usage,
                target_language=target_lang,
            )
        )

    scorer_scores: dict[str, dict[str, float]] = {}
    winner_q = winner["all_q_scores"]
    for gname, gdef in HOOK_SCORER_GROUPS.items():
        g_raw = round(sum(winner_q[q] for q in gdef["questions"]) / len(gdef["questions"]), 2)
        g_ref = round(sum(ref_group_avgs[gname]) / len(ref_group_avgs[gname]), 2) if ref_group_avgs[gname] else 80.0
        scorer_scores[gname] = {
            "raw": g_raw,
            "ref_baseline": g_ref,
            "parity": _parity_score(g_raw, g_ref),
            "weight": float(gdef["weight"]),
        }

    ref_baseline = round(sum(ref_raws) / len(ref_raws), 2) if ref_raws else 80.0
    h2h_avg = round(sum(h2h_wins) / len(h2h_wins), 2) if h2h_wins else 80.0
    base_parity = _parity_score(winner["raw_score"], ref_baseline)
    hook_95 = round(min(100.0, 0.72 * base_parity + 0.28 * min(100.0, h2h_avg * 1.35)), 2)

    verdict = "보고 싶다" if winner["want_to_watch_prob"] >= HOOK_THRESHOLDS["min_want_to_watch_prob"] else "보기 싫다"
    failures: list[str] = []
    winner_lint = lint_text_localization(
        f"{winner['line1']} {winner['line2']} {winner['opening_hook']}",
        location="gate_1a_winner",
        language=target_lang,
    )
    if not winner_lint.passed:
        verdict = "보기 싫다"
        for iss in winner_lint.issues:
            failures.append(f"로컬라이징·비직역 차단({iss.matched_text}): {iss.remediation}")
    if len(candidates) < HOOK_THRESHOLDS["min_competing_candidates"]:
        failures.append(f"경쟁 훅 후보 부족 ({len(candidates)}개 < {HOOK_THRESHOLDS['min_competing_candidates']}개)")
    if hook_95 < HOOK_THRESHOLDS["min_parity_score"]:
        failures.append(f"hook_jev_95_score 미달 ({hook_95} < {HOOK_THRESHOLDS['min_parity_score']})")
    if winner["raw_score"] < HOOK_THRESHOLDS["min_winner_raw_score"]:
        failures.append(f"winner_raw_score 미달 ({winner['raw_score']} < {HOOK_THRESHOLDS['min_winner_raw_score']})")
    if winner["want_to_watch_prob"] < HOOK_THRESHOLDS["min_want_to_watch_prob"]:
        failures.append(f"'보고 싶다' 확률 미달 ({winner['want_to_watch_prob']:.2f} < {HOOK_THRESHOLDS['min_want_to_watch_prob']})")
    if winner["zero_cliche_prob"] < HOOK_THRESHOLDS["min_zero_cliche_prob"]:
        failures.append(f"비상투·비직역 기준 미달 ({winner['zero_cliche_prob']:.2f} < {HOOK_THRESHOLDS['min_zero_cliche_prob']})")
    if h2h_avg < HOOK_THRESHOLDS["min_h2h_prefer_click_pct"]:
        failures.append(f"바이럴 오프닝 H2H 승률 미달 ({h2h_avg}% < {HOOK_THRESHOLDS['min_h2h_prefer_click_pct']}%)")

    passed = len(failures) == 0
    round_num = _append_iteration_ledger(
        episode_dir=episode_dir,
        gate="gate_1a_hook",
        evaluation_mode=eval_mode,
        model=model_used,
        parity_95_score=hook_95,
        raw_grand_score=winner["raw_score"],
        watch_verdict_binary=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        failures=failures,
    )

    clean_rankings = [{k: v for k, v in r.items() if k != "all_q_scores"} for r in rankings]
    report = HookGateReport(
        episode_id=plan.episode_id,
        target_language=target_lang,
        round_number=round_num,
        evaluation_mode=eval_mode,
        model=model_used,
        candidate_count=len(candidates),
        winner_id=winner["id"],
        winner_line1=winner["line1"],
        winner_line2=winner["line2"],
        winner_opening_hook=winner["opening_hook"],
        banner_sha256=compute_banner_sha256(winner["line1"], winner["line2"]),
        winner_raw_score=winner["raw_score"],
        ref_baseline_raw_score=ref_baseline,
        hook_jev_95_score=hook_95,
        winner_want_to_watch_prob=winner["want_to_watch_prob"],
        winner_zero_cliche_prob=winner["zero_cliche_prob"],
        h2h_prefer_click_pct=h2h_avg,
        watch_verdict_binary=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        failures=failures,
        candidate_rankings=clean_rankings,
        usage=usage,
    )
    _save_jev_report(episode_dir, "hook_gate_latest", report, _render_hook_md(report))
    build_full_5stage_verdict(episode_dir)
    return report


# ===========================================================================
# Gate 1B — Script Team 6-Scorer Evaluation + Viral H2H
# ===========================================================================

def _plan_to_script_state(plan: EpisodePlan, target_language: str) -> dict[str, Any]:
    full_script = " ".join(b.narration_text.strip() for b in plan.beats if b.narration_text.strip())
    all_fx = [fx for b in plan.beats for fx in b.effects]
    return {
        "target_language": target_language,
        "top_banner": {"line1": plan.top_banner.line1, "line2": plan.top_banner.line2},
        "concept_summary": plan.concept_summary,
        "original_angle": plan.original_angle,
        "full_script": full_script,
        "beat_count": len(plan.beats),
        "visual_fx_count": len(all_fx),
        "has_freeze_frame": any(fx.type == EffectType.FREEZE_FRAME for fx in all_fx),
        "has_credit": bool(plan.credit.display_text.strip() or plan.credit.creator_handle.strip()),
        "beats": [
            {
                "index": b.index,
                "phase": b.phase.value,
                "role": b.role.value,
                "narration": b.narration_text,
                "subtitle": b.subtitle_text,
                "effects": [fx.type.value for fx in b.effects],
            }
            for b in plan.beats
        ],
    }


def evaluate_script_gate_1b(
    plan: EpisodePlan,
    episode_dir: Path,
    cfg: AppConfig,
    offline_eval: bool = False,
) -> ScriptGateReport:
    """Run 6-scorer bilingual comedy/curiosity/cultural-trend/YPP Jev evaluation + localization lint + H2H."""
    evaluator, eval_mode = _resolve_evaluator(offline_eval)
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
    target_lang = detect_plan_language(plan, default_language=cfg.planning.default_language)
    state = _plan_to_script_state(plan, target_language=target_lang)

    resp = evaluator.system_one(state=state, questions=SCRIPT_QUESTIONS)
    _add_usage(usage, resp)
    model_used = resp.get("model", getattr(evaluator, "model", "jev-latest"))
    ans = resp["answers"]

    q_scores = {qid: _norm_answer_0_100(ans[qid], SCRIPT_QUESTIONS[qid]) for qid in SCRIPT_QUESTIONS}

    # Evaluate same-language viral corpus references to get honest per-scorer baselines + order-swapped H2H
    corpus = load_viral_corpus(cfg, language=target_lang)
    ref_group_avgs: dict[str, list[float]] = {g: [] for g in SCRIPT_SCORER_GROUPS}
    h2h_wins: list[float] = []

    subtitle_highlights = " / ".join(
        b.subtitle_text.strip() for b in plan.beats if b.subtitle_text.strip()
    )
    sub_tag = "字幕・ツッコミ" if target_lang == "ja" else "자막/속마음"
    ours_h2h = {
        "line1": plan.top_banner.line1,
        "line2": plan.top_banner.line2,
        "text": f"{state['full_script']} [{sub_tag}: {subtitle_highlights}]",
    }
    for ref in corpus[:3]:
        ref_state = {
            "target_language": target_lang,
            "top_banner": ref["top_banner"],
            "concept_summary": ref.get("archetype", ""),
            "original_angle": "海外バズ動画の日本語ツッコミ解説" if target_lang == "ja" else "해외 바이럴 클립 한국어 해설 각색",
            "full_script": ref["script_sample"],
            "beat_count": 5,
            "visual_fx_count": 3,
            "has_freeze_frame": True,
            "has_credit": True,
        }
        ref_resp = evaluator.system_one(state=ref_state, questions=SCRIPT_QUESTIONS)
        _add_usage(usage, ref_resp)
        ref_ans = ref_resp["answers"]
        for gname, gdef in SCRIPT_SCORER_GROUPS.items():
            g_raw = sum(
                _norm_answer_0_100(ref_ans[q], SCRIPT_QUESTIONS[q]) for q in gdef["questions"]
            ) / len(gdef["questions"])
            ref_group_avgs[gname].append(g_raw)

        h2h_wins.append(
            _order_swapped_h2h(
                evaluator,
                ours=ours_h2h,
                ref={
                    "line1": ref["top_banner"]["line1"],
                    "line2": ref["top_banner"]["line2"],
                    "text": ref["script_sample"],
                },
                questions=SCRIPT_H2H_QUESTIONS,
                qid="h2h_prefer_watch",
                usage_acc=usage,
                target_language=target_lang,
            )
        )

    scorer_scores: dict[str, dict[str, float]] = {}
    raw_grand = 0.0
    ref_grand = 0.0
    for gname, gdef in SCRIPT_SCORER_GROUPS.items():
        g_raw = round(
            sum(q_scores[q] for q in gdef["questions"]) / len(gdef["questions"]),
            2,
        )
        g_ref = round(
            sum(ref_group_avgs[gname]) / len(ref_group_avgs[gname]), 2
        ) if ref_group_avgs[gname] else 80.0
        g_par = _parity_score(g_raw, g_ref)
        scorer_scores[gname] = {
            "raw": g_raw,
            "ref_baseline": g_ref,
            "parity": g_par,
            "weight": float(gdef["weight"]),
        }
        raw_grand += g_raw * float(gdef["weight"])
        ref_grand += g_ref * float(gdef["weight"])

    raw_grand = round(raw_grand, 2)
    ref_grand = round(ref_grand, 2)
    h2h_avg = round(sum(h2h_wins) / len(h2h_wins), 2) if h2h_wins else 80.0
    overall_parity = _parity_score(raw_grand, ref_grand)
    script_95 = round(min(100.0, 0.72 * overall_parity + 0.28 * min(100.0, h2h_avg * 1.15)), 2)

    want_prob = round(float(ans["watch_want_to_watch"]["noul"]), 4)
    zero_dry_prob = round(float(ans["sc_not_dry_translation"]["noul"]), 4)
    native_intuition_prob = round(float(ans["sc_korean_native_intuition"]["noul"]), 4)
    zero_filler_prob = round(float(ans["watch_zero_boring_filler"]["noul"]), 4)

    # Deterministic bilingual localization & anti-calque lint
    lint_rep = lint_script_localization(plan, language=target_lang)
    lint_messages = [
        f"[{iss.location}] '{iss.matched_text}': {iss.remediation}" for iss in lint_rep.issues
    ]

    verdict = (
        "보고 싶다"
        if (
            want_prob >= SCRIPT_THRESHOLDS["min_want_to_watch_prob"]
            and native_intuition_prob >= SCRIPT_THRESHOLDS["min_native_intuition_prob"]
            and lint_rep.passed
        )
        else "보기 싫다"
    )

    min_scorer_par = min(v["parity"] for v in scorer_scores.values())
    failures: list[str] = []
    if not lint_rep.passed:
        for msg in lint_messages:
            failures.append(f"로컬라이징·비직역 차단 {msg}")
    if native_intuition_prob < SCRIPT_THRESHOLDS["min_native_intuition_prob"]:
        failures.append(
            f"네이티브 직관성(비직역 밈) 미달 ({native_intuition_prob:.2f} < {SCRIPT_THRESHOLDS['min_native_intuition_prob']})"
        )
    if script_95 < SCRIPT_THRESHOLDS["min_parity_score"]:
        failures.append(f"script_jev_95_score 미달 ({script_95} < {SCRIPT_THRESHOLDS['min_parity_score']})")
    if raw_grand < SCRIPT_THRESHOLDS["min_raw_grand_score"]:
        failures.append(f"raw_grand_score 미달 ({raw_grand} < {SCRIPT_THRESHOLDS['min_raw_grand_score']})")
    if want_prob < SCRIPT_THRESHOLDS["min_want_to_watch_prob"]:
        failures.append(f"'보고 싶다' 확률 미달 ({want_prob:.2f} < {SCRIPT_THRESHOLDS['min_want_to_watch_prob']})")
    if zero_dry_prob < SCRIPT_THRESHOLDS["min_zero_dry_prob"]:
        failures.append(f"비직역·독창 해설 기준 미달 ({zero_dry_prob:.2f} < {SCRIPT_THRESHOLDS['min_zero_dry_prob']})")
    if h2h_avg < SCRIPT_THRESHOLDS["min_h2h_win_pct"]:
        failures.append(f"바이럴 대본 H2H 승률 미달 ({h2h_avg}% < {SCRIPT_THRESHOLDS['min_h2h_win_pct']}%)")
    if min_scorer_par < SCRIPT_THRESHOLDS["min_scorer_parity"]:
        failures.append(f"최저 스코어러 패리티 미달 ({min_scorer_par} < {SCRIPT_THRESHOLDS['min_scorer_parity']})")

    rewrite_priorities: list[dict[str, Any]] = [
        {"question_id": f"korean_lint:{iss.location}", "score": 0.0, "instruction": f"'{iss.matched_text}' → {iss.remediation}"}
        for iss in lint_rep.issues
    ]
    rewrite_priorities.extend(
        {"question_id": qid, "score": score, "instruction": SCRIPT_QUESTIONS[qid]["instructions"]}
        for qid, score in sorted(q_scores.items(), key=lambda kv: kv[1])[:4]
    )

    passed = len(failures) == 0
    round_num = _append_iteration_ledger(
        episode_dir=episode_dir,
        gate="gate_1b_script",
        evaluation_mode=eval_mode,
        model=model_used,
        parity_95_score=script_95,
        raw_grand_score=raw_grand,
        watch_verdict_binary=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        failures=failures,
    )

    report = ScriptGateReport(
        episode_id=plan.episode_id,
        target_language=target_lang,
        round_number=round_num,
        evaluation_mode=eval_mode,
        model=model_used,
        script_text_sha256=compute_script_text_sha256(plan),
        raw_grand_score=raw_grand,
        ref_baseline_raw_score=ref_grand,
        script_jev_95_score=script_95,
        want_to_watch_prob=want_prob,
        zero_dry_prob=zero_dry_prob,
        native_intuition_prob=native_intuition_prob,
        zero_boring_filler_prob=zero_filler_prob,
        h2h_avg_prefer_watch_win_pct=h2h_avg,
        watch_verdict_binary=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        localization_lint_issues=lint_messages,
        failures=failures,
        rewrite_priorities=rewrite_priorities,
        usage=usage,
    )
    _save_jev_report(episode_dir, "script_gate_latest", report, _render_script_md(report))
    build_full_5stage_verdict(episode_dir)
    return report


# ===========================================================================
# Gate 1C — Voice & Audio Delivery (4 Diverse Scorers)
# ===========================================================================

def evaluate_voice_gate_1c(
    plan: EpisodePlan,
    episode_dir: Path,
    cfg: AppConfig,
    offline_eval: bool = False,
) -> VoiceGateReport:
    """Evaluate VoxCPM2 cloned narration delivery, comedic fit, beat pacing, and spoken clarity (4 scorers)."""
    vm_path = episode_dir / "voice_manifest.json"
    if not vm_path.exists():
        raise FileNotFoundError(f"voice_manifest.json missing: {vm_path}")

    evaluator, eval_mode = _resolve_evaluator(offline_eval)
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
    target_lang = detect_plan_language(plan, default_language=cfg.planning.default_language)
    vm_raw = json.loads(vm_path.read_text(encoding="utf-8"))

    backend = str(vm_raw.get("backend", "unknown"))
    sample_rate = int(vm_raw.get("sample_rate", 48000))
    total_dur = float(vm_raw.get("total_narration_sec", 0.0))
    raw_segments = vm_raw.get("segments") if isinstance(vm_raw.get("segments"), list) else []

    enriched_segments: list[dict[str, Any]] = []
    spoken_lint_issues: list[str] = []
    max_beat_dur = 0.0
    min_cps = 999.0

    for idx, seg in enumerate(raw_segments, start=1):
        dur = float(seg.get("duration_sec", 0.0))
        text = str(seg.get("text", "")).strip()
        if not text and idx <= len(plan.beats):
            text = plan.beats[idx - 1].narration_text.strip()
        tts_override = str(seg.get("tts_input_text", "")).strip()
        if not tts_override and idx <= len(plan.beats):
            tts_override = (plan.beats[idx - 1].tts_reading_override or "").strip()
        char_len = len(re.sub(r"\s+", "", text))
        cps = round(char_len / max(0.25, dur), 2) if dur > 0 else 0.0
        max_beat_dur = max(max_beat_dur, dur)
        if dur > 0 and char_len > 0:
            min_cps = min(min_cps, cps)

        lrep = lint_text_localization(
            text,
            location=f"voice_beat_{idx:02d}",
            check_tts_artifacts=True,
            language=target_lang,
        )
        for iss in lrep.issues:
            spoken_lint_issues.append(f"[{iss.location}] '{iss.matched_text}': {iss.remediation}")

        wav_raw = str(seg.get("wav_path", "")).strip()
        wav_p = Path(wav_raw) if wav_raw else (episode_dir / "audio" / f"beat_{idx:02d}.wav")
        wav_exists = wav_p.is_file()
        seg_sr = sample_rate
        seg_kb = 0.0
        if wav_exists:
            seg_kb = round(wav_p.stat().st_size / 1024.0, 1)
            try:
                import soundfile as sf

                seg_sr = int(sf.info(str(wav_p)).samplerate)
            except Exception:
                pass

        enriched_segments.append(
            {
                "beat_index": int(seg.get("beat_index", idx)),
                "backend": backend,
                "wav_exists": wav_exists,
                "sample_rate": seg_sr,
                "file_size_kb": seg_kb,
                "duration_sec": round(dur, 3),
                "chars": char_len,
                "chars_per_sec": cps,
                "style_prompt": str(seg.get("style_prompt") or seg.get("style") or ""),
                "tts_reading_override_applied": bool(tts_override and tts_override != text),
                "text": text,
            }
        )

    if min_cps == 999.0:
        min_cps = 0.0
    if total_dur <= 0 and enriched_segments:
        total_dur = round(sum(s["duration_sec"] for s in enriched_segments), 3)

    state: dict[str, Any] = {
        "target_language": target_lang,
        "voice_manifest": {
            "backend": backend,
            "profile_name": str(vm_raw.get("profile_name", cfg.voice.profile_name)),
            "cloning_mode": str(vm_raw.get("cloning_mode", cfg.voice.cloning_mode)),
            "sample_rate": sample_rate,
            "total_narration_sec": round(total_dur, 3),
            "segment_count": len(enriched_segments),
            "max_beat_dur": round(max_beat_dur, 3),
            "min_chars_per_sec": round(min_cps, 2),
            "has_tts_artifacts": len(spoken_lint_issues) > 0,
            "mastering_style": (
                "bright_comedic_crisp_jp (+8% pitch, +6% tempo, +3dB presence, -14 LUFS)"
                if target_lang == "ja"
                else "natural_energetic_kr (-14 LUFS broadcast mastering)"
            ),
            "segments": enriched_segments,
        },
    }

    resp = evaluator.system_one(state=state, questions=VOICE_QUESTIONS)
    _add_usage(usage, resp)
    model_used = resp.get("model", getattr(evaluator, "model", "jev-latest"))
    ans = resp["answers"]

    q_scores = {qid: _norm_answer_0_100(ans[qid], VOICE_QUESTIONS[qid]) for qid in VOICE_QUESTIONS}
    scorer_scores: dict[str, dict[str, float]] = {}
    raw_grand = 0.0
    for gname, gdef in VOICE_SCORER_GROUPS.items():
        g_raw = round(sum(q_scores[q] for q in gdef["questions"]) / len(gdef["questions"]), 2)
        g_par = _parity_score(g_raw, 84.0)
        scorer_scores[gname] = {
            "raw": g_raw,
            "ref_baseline": 84.0,
            "parity": g_par,
            "weight": float(gdef["weight"]),
        }
        raw_grand += g_raw * float(gdef["weight"])

    raw_grand = round(raw_grand, 2)
    want_listen_prob = round(float(ans["vc_want_to_keep_listening_noul"]["noul"]), 4)
    real_voice_prob = round(float(ans["vc_real_voice_authenticity"]["noul"]), 4)
    voice_95 = round(min(100.0, _parity_score(raw_grand, 84.0) * (0.86 + 0.14 * want_listen_prob)), 2)

    is_real_backend = backend in ("voxcpm2_local", "voxcpm2_http", "pre_recorded")
    min_scorer_par = min(v["parity"] for v in scorer_scores.values())
    failures: list[str] = []
    if not is_real_backend:
        failures.append(f"실음성 클로닝 미사용 (backend=`{backend}` — `voxcpm2_local`/`voxcpm2_http`/`pre_recorded` 필수)")
    if max_beat_dur > 7.2:
        failures.append(f"단일 비트 음성이 너무 김 (max_beat_dur={max_beat_dur:.2f}s > 7.2s — 무음/늘어짐 정리 필요)")
    if spoken_lint_issues:
        for msg in spoken_lint_issues:
            failures.append(f"음성 대본 발음/기호 결함 {msg}")
    if voice_95 < VOICE_THRESHOLDS["min_parity_score"]:
        failures.append(f"voice_jev_95_score 미달 ({voice_95} < {VOICE_THRESHOLDS['min_parity_score']})")
    if raw_grand < VOICE_THRESHOLDS["min_raw_grand_score"]:
        failures.append(f"raw_grand_score 미달 ({raw_grand} < {VOICE_THRESHOLDS['min_raw_grand_score']})")
    if want_listen_prob < VOICE_THRESHOLDS["min_want_to_listen_prob"]:
        failures.append(f"청취 지속('보고 싶다') 확률 미달 ({want_listen_prob:.2f} < {VOICE_THRESHOLDS['min_want_to_listen_prob']})")
    if real_voice_prob < VOICE_THRESHOLDS["min_real_voice_prob"]:
        failures.append(f"실음성 진정성 확률 미달 ({real_voice_prob:.2f} < {VOICE_THRESHOLDS['min_real_voice_prob']})")
    if min_scorer_par < VOICE_THRESHOLDS["min_scorer_parity"]:
        failures.append(f"최저 보이스 스코어러 패리티 미달 ({min_scorer_par} < {VOICE_THRESHOLDS['min_scorer_parity']})")

    verdict = (
        "보고 싶다"
        if (
            is_real_backend
            and want_listen_prob >= VOICE_THRESHOLDS["min_want_to_listen_prob"]
            and real_voice_prob >= VOICE_THRESHOLDS["min_real_voice_prob"]
            and not spoken_lint_issues
            and max_beat_dur <= 7.2
        )
        else "보기 싫다"
    )
    fix_priorities = [
        {"question_id": qid, "score": sc, "instruction": VOICE_QUESTIONS[qid]["instructions"]}
        for qid, sc in sorted(q_scores.items(), key=lambda kv: kv[1])[:3]
    ]
    passed = len(failures) == 0
    round_num = _append_iteration_ledger(
        episode_dir=episode_dir,
        gate="gate_1c_voice",
        evaluation_mode=eval_mode,
        model=model_used,
        parity_95_score=voice_95,
        raw_grand_score=raw_grand,
        watch_verdict_binary=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        failures=failures,
    )

    report = VoiceGateReport(
        episode_id=plan.episode_id,
        target_language=target_lang,
        round_number=round_num,
        evaluation_mode=eval_mode,
        model=model_used,
        backend=backend,
        sample_rate=sample_rate,
        segment_count=len(enriched_segments),
        total_narration_sec=round(total_dur, 3),
        max_beat_dur_sec=round(max_beat_dur, 3),
        min_chars_per_sec=round(min_cps, 2),
        raw_grand_score=raw_grand,
        voice_jev_95_score=voice_95,
        want_to_listen_prob=want_listen_prob,
        real_voice_prob=real_voice_prob,
        watch_verdict_binary=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        spoken_lint_issues=spoken_lint_issues,
        failures=failures,
        fix_priorities=fix_priorities,
        usage=usage,
    )
    _save_jev_report(episode_dir, "voice_gate_latest", report, _render_voice_md(report))
    build_full_5stage_verdict(episode_dir)
    return report


# ===========================================================================
# Gate 2 — Multimodal Video Parity (5 Diverse Scorers + 30fps Live Motion)
# ===========================================================================

def evaluate_video_gate_2(
    plan: EpisodePlan,
    episode_dir: Path,
    qa_frames_png: Path,
    final_mp4: Path,
    cfg: AppConfig | None = None,
    offline_eval: bool = False,
) -> VideoGateReport:
    """Evaluate rendered 6-frame QA contact sheet + real 30fps motion telemetry across 5 diverse scorers."""
    if not qa_frames_png.exists():
        raise FileNotFoundError(f"QA contact sheet missing: {qa_frames_png}")
    if not final_mp4.exists():
        raise FileNotFoundError(f"Final rendered MP4 missing: {final_mp4}")

    evaluator, eval_mode = _resolve_evaluator(offline_eval)
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
    default_lang = cfg.planning.default_language if cfg is not None else "ko"
    target_lang = detect_plan_language(plan, default_language=default_lang)

    mp4_hash = file_sha256(final_mp4)
    motion = measure_live_motion_metrics(final_mp4)
    live_motion_pct = round(float(motion["live_motion_pct"]), 2)
    max_static_streak_sec = round(float(motion["max_static_streak_sec"]), 3)
    probe = probe_media(final_mp4)

    voice_backend = "unknown"
    vm_path = episode_dir / "voice_manifest.json"
    if vm_path.exists():
        try:
            voice_backend = str(json.loads(vm_path.read_text(encoding="utf-8")).get("backend", "unknown"))
        except json.JSONDecodeError:
            voice_backend = "unknown"

    all_fx = [fx for b in plan.beats for fx in b.effects]
    edition_metadata = {
        "target_language": target_lang,
        "channel_name": cfg.channel.name if cfg is not None else "Shorts-V2",
        "original_angle": plan.original_angle,
        "bar_bg_color": cfg.render.bar_bg_color if cfg is not None else "#0A0A0D",
        "stage_accent_color": cfg.render.stage_accent_color if cfg is not None else "",
        "act2_zoom_factor": cfg.render.act2_zoom_factor if cfg is not None else 1.22,
        "has_cold_open": bool(cfg is not None and cfg.render.cold_open_climax_sec > 0),
        "voice_cloning_summary": f"{voice_backend} 48kHz localized comedic commentary ({len(plan.beats)} beats)",
    }

    from shorts_v2.utils.media import extract_hero_frame

    img_placeholder = "{{QA_SHEET_IMAGE_01}}"
    hero_placeholder = "{{QA_HERO_FRAME_01}}"
    hero_png = episode_dir / "jev_audit" / "qa_hero_frame.png"
    assets: dict[str, dict[str, str]] | None = None
    if not offline_eval:
        # Sample mid-beat timestamps (where overlays & subtitles are active) rather than blind fractions
        beat_midpoints: list[float] = []
        cursor_t = 0.0
        for b in plan.beats:
            b_dur = float(b.rendered_duration_sec or b.audio_duration_sec or 3.5)
            beat_midpoints.append(cursor_t + b_dur * 0.55)
            cursor_t += b_dur
        extract_hero_frame(
            final_mp4,
            hero_png,
            width=540,
            candidate_timestamps=beat_midpoints or None,
        )
        assets = {
            img_placeholder: encode_image_asset(qa_frames_png),
            hero_placeholder: encode_image_asset(hero_png),
        }
    state: dict[str, Any] = {
        "target_language": target_lang,
        "qa_sheet_image": img_placeholder,
        "hero_frame_image": hero_placeholder,
        "top_banner": {"line1": plan.top_banner.line1, "line2": plan.top_banner.line2},
        "beat_count": len(plan.beats),
        "visual_fx_count": len(all_fx),
        "has_freeze_frame": any(fx.type == EffectType.FREEZE_FRAME for fx in all_fx),
        "has_credit": bool(plan.credit.display_text.strip()),
        "live_motion_pct": live_motion_pct,
        "max_static_streak_sec": max_static_streak_sec,
        "duration_sec": round(probe.duration_sec, 2),
        "voice_backend": voice_backend,
        "edition_metadata": edition_metadata,
    }
    if offline_eval:
        state["_local_qa_image_path"] = str(qa_frames_png.resolve())

    resp = evaluator.system_one(state=state, questions=VIDEO_PARITY_QUESTIONS, assets=assets)
    _add_usage(usage, resp)
    model_used = resp.get("model", getattr(evaluator, "model", "jev-latest"))
    ans = resp["answers"]

    q_scores = {qid: _norm_answer_0_100(ans[qid], VIDEO_PARITY_QUESTIONS[qid]) for qid in VIDEO_PARITY_QUESTIONS}

    axis_scores: dict[str, dict[str, float]] = {}
    raw_grand = 0.0
    for qid, weight in VIDEO_WEIGHTS.items():
        raw_axis = q_scores[qid]
        par_axis = _parity_score(raw_axis, 78.0)
        axis_scores[qid] = {"raw": raw_axis, "parity": par_axis, "weight": weight}
        raw_grand += raw_axis * weight

    scorer_scores: dict[str, dict[str, float]] = {}
    for gname, gdef in VIDEO_SCORER_GROUPS.items():
        g_raw = round(sum(q_scores[q] for q in gdef["questions"]) / len(gdef["questions"]), 2)
        scorer_scores[gname] = {
            "raw": g_raw,
            "ref_baseline": 78.0,
            "parity": _parity_score(g_raw, 78.0),
            "weight": float(gdef["weight"]),
        }

    raw_grand = round(raw_grand, 2)
    want_prob = round(float(ans["vq_want_to_watch_noul"]["noul"]), 4)
    replay_comment_prob = round(float(ans["vq_would_replay_or_comment_noul"]["noul"]), 4)
    zero_foreign_text_prob = round(float(ans["vq_zero_foreign_text_leak"]["noul"]), 4)
    watch_desire_score = axis_scores["vq_watch_desire"]["raw"]
    zero_glitches_score = axis_scores["vq_zero_visual_glitches"]["raw"]
    transformative_score = axis_scores["vq_transformative_fx_craft"]["raw"]

    video_95 = round(min(100.0, _parity_score(raw_grand, 78.0)), 2)
    motion_ok = live_motion_pct >= 85.0 and max_static_streak_sec <= 1.6

    verdict = (
        "보고 싶다"
        if (
            want_prob >= VIDEO_THRESHOLDS["min_want_to_watch_prob"]
            and zero_foreign_text_prob >= VIDEO_THRESHOLDS["min_zero_foreign_text_prob"]
            and motion_ok
        )
        else "보기 싫다"
    )

    min_scorer_par = min(v["parity"] for v in scorer_scores.values())
    min_scorer_thresh = VIDEO_THRESHOLDS.get("min_scorer_parity", 90.0)
    failures: list[str] = []
    if not motion_ok:
        failures.append(
            f"연속 30fps 모션 기준 미달 (live_motion={live_motion_pct:.1f}% < 85% 또는 max_freeze={max_static_streak_sec:.2f}s > 1.6s)"
        )
    if video_95 < VIDEO_THRESHOLDS["min_parity_score"]:
        failures.append(f"video_parity_95_score 미달 ({video_95} < {VIDEO_THRESHOLDS['min_parity_score']})")
    if raw_grand < VIDEO_THRESHOLDS["min_raw_grand_score"]:
        failures.append(f"raw_grand_score 미달 ({raw_grand} < {VIDEO_THRESHOLDS['min_raw_grand_score']})")
    if watch_desire_score < VIDEO_THRESHOLDS["min_watch_desire_score"]:
        failures.append(f"시청 욕구 점수 미달 ({watch_desire_score} < {VIDEO_THRESHOLDS['min_watch_desire_score']})")
    if want_prob < VIDEO_THRESHOLDS["min_want_to_watch_prob"]:
        failures.append(f"최종 '보고 싶다' 확률 미달 ({want_prob:.2f} < {VIDEO_THRESHOLDS['min_want_to_watch_prob']})")
    if zero_glitches_score < VIDEO_THRESHOLDS["min_zero_glitches_score"]:
        failures.append(f"시각 결함(두부/겹침) 점수 미달 ({zero_glitches_score} < {VIDEO_THRESHOLDS['min_zero_glitches_score']})")
    if zero_foreign_text_prob < VIDEO_THRESHOLDS["min_zero_foreign_text_prob"]:
        failures.append(
            f"원본 외국어 자막 블러 누수 감지 ({zero_foreign_text_prob:.2f} < {VIDEO_THRESHOLDS['min_zero_foreign_text_prob']})"
        )
    if transformative_score < VIDEO_THRESHOLDS["min_transformative_fx_score"]:
        failures.append(f"변형 연출 점수 미달 ({transformative_score} < {VIDEO_THRESHOLDS['min_transformative_fx_score']})")
    if min_scorer_par < min_scorer_thresh:
        failures.append(f"최저 비디오 스코어러 패리티 미달 ({min_scorer_par} < {min_scorer_thresh})")

    fix_priorities = [
        {"axis": ax, "raw": vals["raw"], "parity": vals["parity"]}
        for ax, vals in sorted(axis_scores.items(), key=lambda kv: kv[1]["raw"])[:3]
    ]

    passed = len(failures) == 0
    round_num = _append_iteration_ledger(
        episode_dir=episode_dir,
        gate="gate_2_video",
        evaluation_mode=eval_mode,
        model=model_used,
        parity_95_score=video_95,
        raw_grand_score=raw_grand,
        watch_verdict_binary=verdict,
        passed_95=passed,
        scorer_scores=scorer_scores,
        failures=failures,
    )
    if not passed and round_num >= 5:
        failures.append(
            f"[CIRCUIT BREAKER] 동일 게이트 {round_num}회 누적 실패 — 무한 재시도 중단 후 근본 원인 점검 또는 사용자 확인 필요"
        )

    report = VideoGateReport(
        episode_id=plan.episode_id,
        target_language=target_lang,
        round_number=round_num,
        evaluation_mode=eval_mode,
        model=model_used,
        qa_frames_png=str(qa_frames_png.resolve()),
        final_mp4_sha256=mp4_hash,
        live_motion_pct=live_motion_pct,
        max_static_streak_sec=max_static_streak_sec,
        raw_grand_score=raw_grand,
        video_parity_95_score=video_95,
        watch_desire_score=watch_desire_score,
        zero_glitches_score=zero_glitches_score,
        transformative_fx_score=transformative_score,
        zero_foreign_text_prob=zero_foreign_text_prob,
        want_to_watch_prob=want_prob,
        would_replay_or_comment_prob=replay_comment_prob,
        watch_verdict_binary=verdict,
        passed_95=passed,
        axis_scores=axis_scores,
        scorer_scores=scorer_scores,
        failures=failures,
        visual_fix_priorities=fix_priorities,
        usage=usage,
    )
    _save_jev_report(episode_dir, "video_gate_latest", report, _render_video_md(report))
    build_full_5stage_verdict(episode_dir)
    return report


# ===========================================================================
# Consolidated 5-Stage 23-Scorer Final Verdict Builder
# ===========================================================================

_STAGE_SPEC: tuple[tuple[str, str, str, str], ...] = (
    ("gate_0_source", "Stage 0 — 소재·반전·저작권", "source_gate_latest.json", "source_jev_95_score"),
    ("gate_1a_hook", "Stage 1A — 0.5초 후킹·배너랩", "hook_gate_latest.json", "hook_jev_95_score"),
    ("gate_1b_script", "Stage 1B — 6-Scorer 코미디 대본", "script_gate_latest.json", "script_jev_95_score"),
    ("gate_1c_voice", "Stage 1C — 보이스·오디오 딜리버리", "voice_gate_latest.json", "voice_jev_95_score"),
    ("gate_2_video", "Stage 2 — 멀티모달 완성 영상 패리티", "video_gate_latest.json", "video_parity_95_score"),
)


def build_full_5stage_verdict(episode_dir: Path) -> Full5StageVerdictReport:
    """Aggregate all 5 Jev stages, 23 diverse scorers, and round counts into one holistic watch verdict."""
    audit_dir = episode_dir / "jev_audit"
    audit_dir.mkdir(parents=True, exist_ok=True)

    episode_id = episode_dir.name
    stage_summaries: list[dict[str, Any]] = []
    next_fix_actions: list[str] = []
    stages_evaluated = 0
    stages_passed = 0
    total_scorers = 0
    all_live = True

    for gate_key, label, fname, score_field in _STAGE_SPEC:
        p = audit_dir / fname
        if not p.exists():
            all_live = False
            stage_summaries.append(
                {
                    "gate": gate_key,
                    "label": label,
                    "status": "MISSING",
                    "round": 0,
                    "evaluation_mode": "none",
                    "score_95": 0.0,
                    "scorer_count": 0,
                    "watch_verdict": "미평가",
                    "passed_95": False,
                }
            )
            next_fix_actions.append(f"[{label}] 아직 Jev 평가 미실행 — 해당 단계 게이트를 실행하세요.")
            continue

        data = json.loads(p.read_text(encoding="utf-8"))
        episode_id = str(data.get("episode_id") or episode_id)
        stages_evaluated += 1
        sc_map = data.get("scorer_scores") if isinstance(data.get("scorer_scores"), dict) else {}
        sc_count = len(sc_map)
        total_scorers += sc_count
        eval_mode = str(data.get("evaluation_mode", "unknown"))
        if eval_mode != "jev_live":
            all_live = False
        score_95 = float(data.get(score_field, 0.0))
        verdict = str(data.get("watch_verdict_binary", "보기 싫다"))
        passed = bool(data.get("passed_95", False)) and score_95 >= 95.0 and verdict == "보고 싶다"
        if passed:
            stages_passed += 1
        else:
            fails = data.get("failures") or []
            top_fail = fails[0] if fails else f"95점 미달({score_95}) 또는 '{verdict}'"
            next_fix_actions.append(f"[{label}] Round #{data.get('round_number', 1)} REJECT → {top_fail}")

        stage_summaries.append(
            {
                "gate": gate_key,
                "label": label,
                "status": "PASS (95+)" if passed else "REJECT",
                "round": int(data.get("round_number", 1)),
                "evaluation_mode": eval_mode,
                "score_95": score_95,
                "scorer_count": sc_count,
                "scorer_scores": sc_map,
                "watch_verdict": verdict,
                "passed_95": passed,
            }
        )

    all_passed = (stages_evaluated == 5) and (stages_passed == 5)
    final_verdict = "보고 싶다" if all_passed else "보기 싫다"

    summary = Full5StageVerdictReport(
        episode_id=episode_id,
        stages_evaluated=stages_evaluated,
        stages_passed_95=stages_passed,
        total_scorers_evaluated=total_scorers,
        all_live_jev=all_live,
        all_passed_95=all_passed,
        final_watch_verdict=final_verdict,
        stage_summaries=stage_summaries,
        next_fix_actions=next_fix_actions,
    )
    _save_jev_report(episode_dir, "full_5stage_verdict", summary, _render_full_5stage_md(summary))
    return summary


# ===========================================================================
# Markdown Renderers & Persistence
# ===========================================================================

def _save_jev_report(episode_dir: Path, stem: str, model_obj: BaseModel, md_text: str) -> None:
    out_dir = episode_dir / "jev_audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{stem}.json").write_text(
        json.dumps(model_obj.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out_dir / f"{stem}.md").write_text(md_text, encoding="utf-8")


def _render_source_md(r: SourceGateReport) -> str:
    st = "PASS (95+)" if r.passed_95 else "REJECT (소재 재선정/개선 필요)"
    lines = [
        f"# Gate 0 — 소재·반전·저작권 4-Scorer 판정 (`{r.episode_id}` · Round #{r.round_number})",
        "",
        f"- **판정**: **{st}** · 시청자 직감: **{r.watch_verdict_binary}**",
        f"- **평가 모드 / 모델**: `{r.evaluation_mode}` / `{r.model}`",
        f"- **Source Parity 95+ 점수**: **{r.source_jev_95_score}** (원점수 {r.raw_grand_score})",
        f"- **보고 싶다 확률**: `{r.want_to_watch_prob:.2f}` · **저작권·에이전시 무위험**: `{r.rights_safety_prob:.2f}`",
        "",
        "| 스코어러 (4) | 원점수 | 패리티 | 가중치 |",
        "|---|---:|---:|---:|",
    ]
    for name, vals in r.scorer_scores.items():
        lines.append(f"| `{name}` | {vals['raw']} | {vals['parity']} | {vals['weight']:.2f} |")
    if r.failures:
        lines.extend(["", "## 미달 항목", *[f"- {f}" for f in r.failures]])
    return "\n".join(lines) + "\n"


def _render_hook_md(r: HookGateReport) -> str:
    st = "PASS (95+)" if r.passed_95 else "REJECT (재작성 필요)"
    lines = [
        f"# Gate 1A — 0.5초 후킹·배너랩 4-Scorer 판정 (`{r.episode_id}` · `{r.target_language}` · Round #{r.round_number})",
        "",
        f"- **판정**: **{st}** · 시청자 직감: **{r.watch_verdict_binary}**",
        f"- **평가 모드 / 모델**: `{r.evaluation_mode}` / `{r.model}`",
        f"- **Hook Parity 95+ 점수**: **{r.hook_jev_95_score}** (원점수 {r.winner_raw_score} / 바이럴 기준 {r.ref_baseline_raw_score})",
        f"- **보고 싶다 확률**: `{r.winner_want_to_watch_prob:.2f}` · **비상투/비직역**: `{r.winner_zero_cliche_prob:.2f}` · **H2H 승률**: `{r.h2h_prefer_click_pct}%`",
        f"- **우승 훅 (`{r.winner_id}`)**: `{r.winner_line1}` / `{r.winner_line2}` — {r.winner_opening_hook}",
        "",
        "| 스코어러 (4) | 원점수 | 바이럴 기준 | 패리티 |",
        "|---|---:|---:|---:|",
    ]
    for name, vals in r.scorer_scores.items():
        lines.append(f"| `{name}` | {vals['raw']} | {vals['ref_baseline']} | {vals['parity']} |")
    if r.failures:
        lines.extend(["", "## 미달 항목", *[f"- {f}" for f in r.failures]])
    return "\n".join(lines) + "\n"


def _render_script_md(r: ScriptGateReport) -> str:
    st = "PASS (95+)" if r.passed_95 else "REJECT (재작성 필요)"
    lines = [
        f"# Gate 1B — 대본팀 6-Scorer 재미·문화·호기심·YPP 판정 (`{r.episode_id}` · `{r.target_language}` · Round #{r.round_number})",
        "",
        f"- **판정**: **{st}** · 시청자 직감: **{r.watch_verdict_binary}**",
        f"- **평가 모드 / 모델**: `{r.evaluation_mode}` / `{r.model}`",
        f"- **Script Parity 95+ 점수**: **{r.script_jev_95_score}** (원점수 {r.raw_grand_score} / 바이럴 기준 {r.ref_baseline_raw_score})",
        f"- **보고 싶다 확률**: `{r.want_to_watch_prob:.2f}` · **비직역**: `{r.zero_dry_prob:.2f}` · **네이티브 직관성**: `{r.native_intuition_prob:.2f}` · **H2H 승률**: `{r.h2h_avg_prefer_watch_win_pct}%`",
        f"- **로컬라이징 린트 이슈**: `{len(r.localization_lint_issues)}건`",
        "",
        "| 스코어러 (6) | 원점수 | 바이럴 기준 | 패리티 |",
        "|---|---:|---:|---:|",
    ]
    for name, vals in r.scorer_scores.items():
        lines.append(f"| `{name}` | {vals['raw']} | {vals['ref_baseline']} | {vals['parity']} |")
    if r.localization_lint_issues:
        lines.extend(["", "## 직역·번역투·상투어 차단 내역", *[f"- {m}" for m in r.localization_lint_issues]])
    if r.failures:
        lines.extend(["", "## 미달 항목", *[f"- {f}" for f in r.failures]])
    return "\n".join(lines) + "\n"


def _render_voice_md(r: VoiceGateReport) -> str:
    st = "PASS (95+)" if r.passed_95 else "REJECT (재녹음/재마스터링 필요)"
    lines = [
        f"# Gate 1C — 보이스·오디오 딜리버리 4-Scorer 판정 (`{r.episode_id}` · `{r.target_language}` · Round #{r.round_number})",
        "",
        f"- **판정**: **{st}** · 시청자 직감: **{r.watch_verdict_binary}**",
        f"- **평가 모드 / 모델**: `{r.evaluation_mode}` / `{r.model}`",
        f"- **Voice Parity 95+ 점수**: **{r.voice_jev_95_score}** (원점수 {r.raw_grand_score})",
        f"- **백엔드 / 샘플레이트**: `{r.backend}` / `{r.sample_rate}Hz` · **총 길이**: `{r.total_narration_sec:.2f}s` (최장 비트 `{r.max_beat_dur_sec:.2f}s`, 최저 `{r.min_chars_per_sec:.2f}자/초`)",
        f"- **계속 듣고 싶다 확률**: `{r.want_to_listen_prob:.2f}` · **실음성 진정성**: `{r.real_voice_prob:.2f}`",
        "",
        "| 스코어러 (4) | 원점수 | 패리티 | 가중치 |",
        "|---|---:|---:|---:|",
    ]
    for name, vals in r.scorer_scores.items():
        lines.append(f"| `{name}` | {vals['raw']} | {vals['parity']} | {vals['weight']:.2f} |")
    if r.failures:
        lines.extend(["", "## 미달 항목", *[f"- {f}" for f in r.failures]])
    return "\n".join(lines) + "\n"


def _render_video_md(r: VideoGateReport) -> str:
    st = "PASS (95+)" if r.passed_95 else "REJECT (재렌더 필요)"
    lines = [
        f"# Gate 2 — 멀티모달 완성 영상 5-Scorer 패리티 판정 (`{r.episode_id}` · `{r.target_language}` · Round #{r.round_number})",
        "",
        f"- **판정**: **{st}** · 최종 시청자 판정: **{r.watch_verdict_binary}**",
        f"- **평가 모드 / 모델**: `{r.evaluation_mode}` / `{r.model}`",
        f"- **Video Parity 95+ 점수**: **{r.video_parity_95_score}** (원점수 {r.raw_grand_score})",
        f"- **보고 싶다 확률**: `{r.want_to_watch_prob:.2f}` · **재시청/댓글 유도**: `{r.would_replay_or_comment_prob:.2f}` · **외국어 자막 무누수**: `{r.zero_foreign_text_prob:.2f}`",
        f"- **연속 30fps 라이브 모션**: `{r.live_motion_pct:.1f}%` (최대 정지 `{r.max_static_streak_sec:.2f}s`)",
        f"- **대상 MP4 SHA-256**: `{r.final_mp4_sha256[:16]}...`",
        "",
        "## 5개 멀티모달 스코어러",
        "| 스코어러 (5) | 원점수 | 패리티 | 가중치 |",
        "|---|---:|---:|---:|",
    ]
    for name, vals in r.scorer_scores.items():
        lines.append(f"| `{name}` | {vals['raw']} | {vals['parity']} | {vals['weight']:.2f} |")
    lines.extend(
        [
            "",
            "## 7개 세부 시각·모션 축",
            "| 시각 축 | 원점수 | 패리티 |",
            "|---|---:|---:|",
        ]
    )
    for ax, vals in r.axis_scores.items():
        lines.append(f"| `{ax}` | {vals['raw']} | {vals['parity']} |")
    if r.failures:
        lines.extend(["", "## 미달 항목", *[f"- {f}" for f in r.failures]])
    return "\n".join(lines) + "\n"


def _render_full_5stage_md(r: Full5StageVerdictReport) -> str:
    mode_tag = "LIVE TypeSafe Jev (`jev-latest`)" if r.all_live_jev else "MIXED / DRY-RUN (실전 배포 전 LIVE Jev 재평가 필요)"
    lines = [
        f"# Shorts-V2 전 단계 23-Scorer TypeSafe Jev 최종 성적표 — `{r.episode_id}`",
        "",
        f"- **최종 시청자 판정**: **`{r.final_watch_verdict}`** ({'전 5단계 95점+ 통과!' if r.all_passed_95 else '미통과 단계 뜯어고치기 필요'})",
        f"- **통과 단계**: `{r.stages_passed_95} / {r.stages_total}` · **가동된 개별 채점기**: `{r.total_scorers_evaluated} / 23`",
        f"- **평가 신뢰도**: {mode_tag}",
        "",
        "| 단계 | 라운드 | 평가 모드 | 95+ 점수 | 채점기 수 | 판정 | 시청자 직감 |",
        "|---|---:|---|---:|---:|---|---|",
    ]
    for s in r.stage_summaries:
        lines.append(
            f"| {s['label']} | #{s['round']} | `{s['evaluation_mode']}` | **{s['score_95']}** | {s['scorer_count']} | {s['status']} | **{s['watch_verdict']}** |"
        )
    if r.next_fix_actions:
        lines.extend(["", "## 95점+ 달성을 위한 즉시 수정 지시서", *[f"- {a}" for a in r.next_fix_actions]])
    return "\n".join(lines) + "\n"
