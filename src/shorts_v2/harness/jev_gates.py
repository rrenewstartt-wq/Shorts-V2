"""Gate 1A (Hook Lab), Gate 1B (Comedy Script 5-Scorer), and Gate 2 (Multimodal Video Parity) Jev 95+ Loops."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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
    HOOK_THRESHOLDS,
    HOOK_WEIGHTS,
    SCRIPT_H2H_QUESTIONS,
    SCRIPT_QUESTIONS,
    SCRIPT_SCORER_GROUPS,
    SCRIPT_THRESHOLDS,
    VIDEO_PARITY_QUESTIONS,
    VIDEO_THRESHOLDS,
    VIDEO_WEIGHTS,
)
from shorts_v2.harness.korean_lint import lint_korean_script, lint_korean_text
from shorts_v2.harness.state import file_sha256, utc_now_iso
from shorts_v2.models import EffectType, EpisodePlan


class HookCandidate(BaseModel):
    id: str
    line1: str
    line2: str
    opening_hook: str


class HookGateReport(BaseModel):
    gate: str = "gate_1a_hook"
    episode_id: str
    evaluated_at: str = Field(default_factory=utc_now_iso)
    evaluation_mode: str  # "jev_live" | "heuristic_dry_run"
    model: str
    candidate_count: int
    winner_id: str
    winner_line1: str
    winner_line2: str
    winner_opening_hook: str
    winner_raw_score: float
    ref_baseline_raw_score: float
    hook_jev_95_score: float
    winner_want_to_watch_prob: float
    winner_zero_cliche_prob: float
    h2h_prefer_click_pct: float
    watch_verdict_binary: str  # "보고 싶다" | "보기 싫다"
    passed_95: bool
    failures: list[str] = Field(default_factory=list)
    candidate_rankings: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


class ScriptGateReport(BaseModel):
    gate: str = "gate_1b_script"
    episode_id: str
    evaluated_at: str = Field(default_factory=utc_now_iso)
    evaluation_mode: str
    model: str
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


class VideoGateReport(BaseModel):
    gate: str = "gate_2_video"
    episode_id: str
    evaluated_at: str = Field(default_factory=utc_now_iso)
    evaluation_mode: str
    model: str
    qa_frames_png: str
    final_mp4_sha256: str
    raw_grand_score: float
    video_parity_95_score: float
    watch_desire_score: float
    zero_glitches_score: float
    transformative_fx_score: float
    zero_foreign_text_prob: float = 1.0
    want_to_watch_prob: float
    watch_verdict_binary: str
    passed_95: bool
    axis_scores: dict[str, dict[str, float]] = Field(default_factory=dict)
    failures: list[str] = Field(default_factory=list)
    visual_fix_priorities: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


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


def load_viral_corpus(cfg: AppConfig) -> list[dict[str, Any]]:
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
) -> float:
    """Run order-swapped A/B + B/A head-to-head choice to eliminate positional bias. Returns our win prob [0..100]."""
    r_ab = evaluator.system_one(
        state={"first_candidate": ours, "second_candidate": ref},
        questions=questions,
    )
    _add_usage(usage_acc, r_ab)
    p_ab = float(r_ab["answers"][qid]["probabilities"].get("first_candidate", 0.5))

    r_ba = evaluator.system_one(
        state={"first_candidate": ref, "second_candidate": ours},
        questions=questions,
    )
    _add_usage(usage_acc, r_ba)
    p_ba = float(r_ba["answers"][qid]["probabilities"].get("second_candidate", 0.5))

    return round(((p_ab + p_ba) / 2.0) * 100.0, 2)


def build_default_hook_candidates(plan: EpisodePlan) -> list[HookCandidate]:
    """Generate 5 distinct competing Korean Shorts hook variants seeded from the episode plan."""
    opening = plan.beats[0].narration_text if plan.beats else plan.concept_summary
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
            opening_hook="잠깐만요, 지금 표정 변화 놓치지 마세요! 예상했던 전개랑 정반대로 흘러가는데 진짜 웃음 못 참습니다ㅋㅋ",
        ),
    ]


# ===========================================================================
# Gate 1A — Hook Team Evaluation
# ===========================================================================

def evaluate_hook_gate_1a(
    plan: EpisodePlan,
    episode_dir: Path,
    cfg: AppConfig,
    candidates: list[HookCandidate] | None = None,
    offline_eval: bool = False,
) -> HookGateReport:
    """Evaluate >=5 competing hooks with TypeSafe Jev + order-swapped viral H2H."""
    evaluator, eval_mode = _resolve_evaluator(offline_eval)
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}

    hooks_file = episode_dir / "harness" / "hooks_candidates.json"
    if candidates is None:
        if hooks_file.exists():
            raw = json.loads(hooks_file.read_text(encoding="utf-8"))
            candidates = [HookCandidate.model_validate(item) for item in raw]
        else:
            candidates = build_default_hook_candidates(plan)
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

    corpus = load_viral_corpus(cfg)
    rankings: list[dict[str, Any]] = []
    model_used = getattr(evaluator, "model", "jev-latest")

    for cand in candidates:
        st = {
            "top_banner": {"line1": cand.line1, "line2": cand.line2},
            "opening_hook": cand.opening_hook,
            "episode_concept": plan.concept_summary,
        }
        resp = evaluator.system_one(state=st, questions=HOOK_QUESTIONS)
        _add_usage(usage, resp)
        model_used = resp.get("model", model_used)
        ans = resp["answers"]

        dim_scores = {
            qid: _norm_answer_0_100(ans[qid], HOOK_QUESTIONS[qid])
            for qid in HOOK_WEIGHTS
        }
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
            }
        )

    rankings.sort(key=lambda r: (r["raw_score"], r["want_to_watch_prob"]), reverse=True)
    winner = rankings[0]

    # Reference baseline + symmetric order-swapped H2H against up to 3 viral corpus entries
    ref_raws: list[float] = []
    h2h_wins: list[float] = []
    winner_payload = {
        "line1": winner["line1"],
        "line2": winner["line2"],
        "text": winner["opening_hook"],
    }
    for ref in corpus[:3]:
        ref_st = {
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
            )
        )

    ref_baseline = round(sum(ref_raws) / len(ref_raws), 2) if ref_raws else 80.0
    h2h_avg = round(sum(h2h_wins) / len(h2h_wins), 2) if h2h_wins else 80.0
    # Combine parity against viral openings + H2H click preference
    base_parity = _parity_score(winner["raw_score"], ref_baseline)
    hook_95 = round(min(100.0, 0.72 * base_parity + 0.28 * min(100.0, h2h_avg * 1.15)), 2)

    verdict = "보고 싶다" if winner["want_to_watch_prob"] >= HOOK_THRESHOLDS["min_want_to_watch_prob"] else "보기 싫다"
    failures: list[str] = []
    winner_lint = lint_korean_text(
        f"{winner['line1']} {winner['line2']} {winner['opening_hook']}",
        location="gate_1a_winner",
    )
    if not winner_lint.passed:
        verdict = "보기 싫다"
        for iss in winner_lint.issues:
            failures.append(f"한국어 직역·번역투 차단({iss.matched_text}): {iss.remediation}")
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

    report = HookGateReport(
        episode_id=plan.episode_id,
        evaluation_mode=eval_mode,
        model=model_used,
        candidate_count=len(candidates),
        winner_id=winner["id"],
        winner_line1=winner["line1"],
        winner_line2=winner["line2"],
        winner_opening_hook=winner["opening_hook"],
        winner_raw_score=winner["raw_score"],
        ref_baseline_raw_score=ref_baseline,
        hook_jev_95_score=hook_95,
        winner_want_to_watch_prob=winner["want_to_watch_prob"],
        winner_zero_cliche_prob=winner["zero_cliche_prob"],
        h2h_prefer_click_pct=h2h_avg,
        watch_verdict_binary=verdict,
        passed_95=(len(failures) == 0),
        failures=failures,
        candidate_rankings=rankings,
        usage=usage,
    )
    _save_jev_report(episode_dir, "hook_gate_latest", report, _render_hook_md(report))
    return report


# ===========================================================================
# Gate 1B — Script Team 5-Scorer Evaluation
# ===========================================================================

def _plan_to_script_state(plan: EpisodePlan) -> dict[str, Any]:
    full_script = " ".join(b.narration_text.strip() for b in plan.beats if b.narration_text.strip())
    all_fx = [fx for b in plan.beats for fx in b.effects]
    return {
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
    """Run 5-scorer Korean comedy/curiosity/YPP Jev evaluation + anti-calque lint + order-swapped viral H2H."""
    evaluator, eval_mode = _resolve_evaluator(offline_eval)
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
    state = _plan_to_script_state(plan)

    resp = evaluator.system_one(state=state, questions=SCRIPT_QUESTIONS)
    _add_usage(usage, resp)
    model_used = resp.get("model", getattr(evaluator, "model", "jev-latest"))
    ans = resp["answers"]

    q_scores = {qid: _norm_answer_0_100(ans[qid], SCRIPT_QUESTIONS[qid]) for qid in SCRIPT_QUESTIONS}

    # Evaluate viral corpus references to get honest per-scorer baselines + order-swapped H2H
    corpus = load_viral_corpus(cfg)
    ref_group_avgs: dict[str, list[float]] = {g: [] for g in SCRIPT_SCORER_GROUPS}
    h2h_wins: list[float] = []

    subtitle_highlights = " / ".join(
        b.subtitle_text.strip() for b in plan.beats if b.subtitle_text.strip()
    )
    ours_h2h = {
        "line1": plan.top_banner.line1,
        "line2": plan.top_banner.line2,
        "text": f"{state['full_script']} [자막/속마음: {subtitle_highlights}]",
    }
    for ref in corpus[:3]:
        ref_state = {
            "top_banner": ref["top_banner"],
            "concept_summary": ref.get("archetype", ""),
            "original_angle": "해외 바이럴 클립 한국어 해설 각색",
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

    # Deterministic Korean localization & anti-calque lint (hard veto on awkward English-meme calques)
    lint_rep = lint_korean_script(plan)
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
            failures.append(f"한국어 직역·번역투 차단 {msg}")
    if native_intuition_prob < SCRIPT_THRESHOLDS["min_native_intuition_prob"]:
        failures.append(
            f"한국어 직관성(비직역 밈) 미달 ({native_intuition_prob:.2f} < {SCRIPT_THRESHOLDS['min_native_intuition_prob']})"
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

    # Rank weakest individual questions (+ prepend deterministic calque lint fixes first!)
    rewrite_priorities: list[dict[str, Any]] = [
        {"question_id": f"korean_lint:{iss.location}", "score": 0.0, "instruction": f"'{iss.matched_text}' → {iss.remediation}"}
        for iss in lint_rep.issues
    ]
    rewrite_priorities.extend(
        {"question_id": qid, "score": score, "instruction": SCRIPT_QUESTIONS[qid]["instructions"]}
        for qid, score in sorted(q_scores.items(), key=lambda kv: kv[1])[:4]
    )

    report = ScriptGateReport(
        episode_id=plan.episode_id,
        evaluation_mode=eval_mode,
        model=model_used,
        raw_grand_score=raw_grand,
        ref_baseline_raw_score=ref_grand,
        script_jev_95_score=script_95,
        want_to_watch_prob=want_prob,
        zero_dry_prob=zero_dry_prob,
        native_intuition_prob=native_intuition_prob,
        zero_boring_filler_prob=zero_filler_prob,
        h2h_avg_prefer_watch_win_pct=h2h_avg,
        watch_verdict_binary=verdict,
        passed_95=(len(failures) == 0),
        scorer_scores=scorer_scores,
        localization_lint_issues=lint_messages,
        failures=failures,
        rewrite_priorities=rewrite_priorities,
        usage=usage,
    )
    _save_jev_report(episode_dir, "script_gate_latest", report, _render_script_md(report))
    return report


# ===========================================================================
# Gate 2 — Multimodal Video Parity Evaluation (`qa_frames.png` + MP4 SHA-256)
# ===========================================================================

def evaluate_video_gate_2(
    plan: EpisodePlan,
    episode_dir: Path,
    qa_frames_png: Path,
    final_mp4: Path,
    offline_eval: bool = False,
) -> VideoGateReport:
    """Evaluate rendered 6-frame QA contact sheet visually via TypeSafe Jev multimodal assets."""
    if not qa_frames_png.exists():
        raise FileNotFoundError(f"QA contact sheet missing: {qa_frames_png}")
    if not final_mp4.exists():
        raise FileNotFoundError(f"Final rendered MP4 missing: {final_mp4}")

    evaluator, eval_mode = _resolve_evaluator(offline_eval)
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
    mp4_hash = file_sha256(final_mp4)
    all_fx = [fx for b in plan.beats for fx in b.effects]

    img_placeholder = "{{QA_SHEET_IMAGE_01}}"
    assets = None if offline_eval else {img_placeholder: encode_image_asset(qa_frames_png)}
    state: dict[str, Any] = {
        "qa_sheet_image": img_placeholder,
        "top_banner": {"line1": plan.top_banner.line1, "line2": plan.top_banner.line2},
        "beat_count": len(plan.beats),
        "visual_fx_count": len(all_fx),
        "has_freeze_frame": any(fx.type == EffectType.FREEZE_FRAME for fx in all_fx),
        "has_credit": bool(plan.credit.display_text.strip()),
    }
    if offline_eval:
        state["_local_qa_image_path"] = str(qa_frames_png.resolve())

    resp = evaluator.system_one(state=state, questions=VIDEO_PARITY_QUESTIONS, assets=assets)
    _add_usage(usage, resp)
    model_used = resp.get("model", getattr(evaluator, "model", "jev-latest"))
    ans = resp["answers"]

    axis_scores: dict[str, dict[str, float]] = {}
    raw_grand = 0.0
    for qid, weight in VIDEO_WEIGHTS.items():
        raw_axis = _norm_answer_0_100(ans[qid], VIDEO_PARITY_QUESTIONS[qid])
        par_axis = _parity_score(raw_axis, 84.0)
        axis_scores[qid] = {"raw": raw_axis, "parity": par_axis, "weight": weight}
        raw_grand += raw_axis * weight

    raw_grand = round(raw_grand, 2)
    want_prob = round(float(ans["vq_want_to_watch_noul"]["noul"]), 4)
    zero_foreign_text_prob = round(float(ans["vq_zero_foreign_text_leak"]["noul"]), 4)
    watch_desire_score = axis_scores["vq_watch_desire"]["raw"]
    zero_glitches_score = axis_scores["vq_zero_visual_glitches"]["raw"]
    transformative_score = axis_scores["vq_transformative_fx_craft"]["raw"]

    video_95 = round(min(100.0, _parity_score(raw_grand, 84.0) * (0.85 + 0.15 * want_prob)), 2)
    verdict = (
        "보고 싶다"
        if (want_prob >= 0.72 and zero_foreign_text_prob >= VIDEO_THRESHOLDS["min_zero_foreign_text_prob"])
        else "보기 싫다"
    )

    min_axis_par = min(v["parity"] for v in axis_scores.values())
    failures: list[str] = []
    if video_95 < VIDEO_THRESHOLDS["min_parity_score"]:
        failures.append(f"video_parity_95_score 미달 ({video_95} < {VIDEO_THRESHOLDS['min_parity_score']})")
    if raw_grand < VIDEO_THRESHOLDS["min_raw_grand_score"]:
        failures.append(f"raw_grand_score 미달 ({raw_grand} < {VIDEO_THRESHOLDS['min_raw_grand_score']})")
    if watch_desire_score < VIDEO_THRESHOLDS["min_watch_desire_score"]:
        failures.append(f"시청 욕구 점수 미달 ({watch_desire_score} < {VIDEO_THRESHOLDS['min_watch_desire_score']})")
    if zero_glitches_score < VIDEO_THRESHOLDS["min_zero_glitches_score"]:
        failures.append(f"시각 결함(두부/겹침) 점수 미달 ({zero_glitches_score} < {VIDEO_THRESHOLDS['min_zero_glitches_score']})")
    if zero_foreign_text_prob < VIDEO_THRESHOLDS["min_zero_foreign_text_prob"]:
        failures.append(
            f"원본 외국어 자막 블러 누수 감지 ({zero_foreign_text_prob:.2f} < {VIDEO_THRESHOLDS['min_zero_foreign_text_prob']})"
        )
    if transformative_score < VIDEO_THRESHOLDS["min_transformative_fx_score"]:
        failures.append(f"변형 연출 점수 미달 ({transformative_score} < {VIDEO_THRESHOLDS['min_transformative_fx_score']})")
    if min_axis_par < VIDEO_THRESHOLDS["min_axis_parity"]:
        failures.append(f"최저 축 패리티 미달 ({min_axis_par} < {VIDEO_THRESHOLDS['min_axis_parity']})")

    fix_priorities = [
        {"axis": ax, "raw": vals["raw"], "parity": vals["parity"]}
        for ax, vals in sorted(axis_scores.items(), key=lambda kv: kv[1]["raw"])[:3]
    ]

    report = VideoGateReport(
        episode_id=plan.episode_id,
        evaluation_mode=eval_mode,
        model=model_used,
        qa_frames_png=str(qa_frames_png.resolve()),
        final_mp4_sha256=mp4_hash,
        raw_grand_score=raw_grand,
        video_parity_95_score=video_95,
        watch_desire_score=watch_desire_score,
        zero_glitches_score=zero_glitches_score,
        transformative_fx_score=transformative_score,
        zero_foreign_text_prob=zero_foreign_text_prob,
        want_to_watch_prob=want_prob,
        watch_verdict_binary=verdict,
        passed_95=(len(failures) == 0),
        axis_scores=axis_scores,
        failures=failures,
        visual_fix_priorities=fix_priorities,
        usage=usage,
    )
    _save_jev_report(episode_dir, "video_gate_latest", report, _render_video_md(report))
    return report


def _save_jev_report(episode_dir: Path, stem: str, model_obj: BaseModel, md_text: str) -> None:
    out_dir = episode_dir / "jev_audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{stem}.json").write_text(
        json.dumps(model_obj.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out_dir / f"{stem}.md").write_text(md_text, encoding="utf-8")


def _render_hook_md(r: HookGateReport) -> str:
    st = "PASS (95+)" if r.passed_95 else "REJECT (재작성 필요)"
    lines = [
        f"# Gate 1A — 0.5초 후킹·배너랩 판정 (`{r.episode_id}`)",
        "",
        f"- **판정**: **{st}** · 시청자 직감: **{r.watch_verdict_binary}**",
        f"- **평가 모드 / 모델**: `{r.evaluation_mode}` / `{r.model}`",
        f"- **Hook Parity 95+ 점수**: **{r.hook_jev_95_score}** (원점수 {r.winner_raw_score} / 바이럴 기준 {r.ref_baseline_raw_score})",
        f"- **보고 싶다 확률**: `{r.winner_want_to_watch_prob:.2f}` · **비상투/비직역**: `{r.winner_zero_cliche_prob:.2f}` · **H2H 승률**: `{r.h2h_prefer_click_pct}%`",
        f"- **우승 훅 (`{r.winner_id}`)**: `{r.winner_line1}` / `{r.winner_line2}` — {r.winner_opening_hook}",
    ]
    if r.failures:
        lines.extend(["", "## 미달 항목", *[f"- {f}" for f in r.failures]])
    return "\n".join(lines) + "\n"


def _render_script_md(r: ScriptGateReport) -> str:
    st = "PASS (95+)" if r.passed_95 else "REJECT (재작성 필요)"
    lines = [
        f"# Gate 1B — 대본팀 5-Scorer 재미·호기심·YPP 판정 (`{r.episode_id}`)",
        "",
        f"- **판정**: **{st}** · 시청자 직감: **{r.watch_verdict_binary}**",
        f"- **평가 모드 / 모델**: `{r.evaluation_mode}` / `{r.model}`",
        f"- **Script Parity 95+ 점수**: **{r.script_jev_95_score}** (원점수 {r.raw_grand_score} / 바이럴 기준 {r.ref_baseline_raw_score})",
        f"- **보고 싶다 확률**: `{r.want_to_watch_prob:.2f}` · **비직역**: `{r.zero_dry_prob:.2f}` · **한국어 직관성**: `{r.native_intuition_prob:.2f}` · **H2H 승률**: `{r.h2h_avg_prefer_watch_win_pct}%`",
        f"- **한국어 로컬라이징 린트 이슈**: `{len(r.localization_lint_issues)}건`",
        "",
        "| 스코어러 | 원점수 | 바이럴 기준 | 패리티 |",
        "|---|---:|---:|---:|",
    ]
    for name, vals in r.scorer_scores.items():
        lines.append(f"| `{name}` | {vals['raw']} | {vals['ref_baseline']} | {vals['parity']} |")
    if r.localization_lint_issues:
        lines.extend(["", "## 한국어 직역·번역투 차단 내역", *[f"- {m}" for m in r.localization_lint_issues]])
    if r.failures:
        lines.extend(["", "## 미달 항목", *[f"- {f}" for f in r.failures]])
    return "\n".join(lines) + "\n"


def _render_video_md(r: VideoGateReport) -> str:
    st = "PASS (95+)" if r.passed_95 else "REJECT (재렌더 필요)"
    lines = [
        f"# Gate 2 — 멀티모달 시각 패리티 판정 (`{r.episode_id}`)",
        "",
        f"- **판정**: **{st}** · 시청자 직감: **{r.watch_verdict_binary}**",
        f"- **평가 모드 / 모델**: `{r.evaluation_mode}` / `{r.model}`",
        f"- **Video Parity 95+ 점수**: **{r.video_parity_95_score}** (원점수 {r.raw_grand_score})",
        f"- **원본 외국어 자막 무누수 확률**: `{r.zero_foreign_text_prob:.2f}`",
        f"- **대상 MP4 SHA-256**: `{r.final_mp4_sha256[:16]}...`",
        "",
        "| 시각 축 | 원점수 | 패리티 |",
        "|---|---:|---:|",
    ]
    for ax, vals in r.axis_scores.items():
        lines.append(f"| `{ax}` | {vals['raw']} | {vals['parity']} |")
    if r.failures:
        lines.extend(["", "## 미달 항목", *[f"- {f}" for f in r.failures]])
    return "\n".join(lines) + "\n"
