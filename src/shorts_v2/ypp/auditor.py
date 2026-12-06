"""Automated YPP Reused-Content & Transformative Originality Gate (0-100 scoring)."""

from __future__ import annotations

from pathlib import Path

from shorts_v2.config import AppConfig
from shorts_v2.models import BeatPhase, EffectType, EpisodePlan, YppAuditReport, YppCheckResult
from shorts_v2.utils.text import count_effective_chars, estimate_korean_speech_duration


class YppAuditor:
    """Scores an EpisodePlan against concrete YouTube YPP Reused Content safeguards."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg

    def audit(self, plan: EpisodePlan, output_dir: Path | None = None) -> YppAuditReport:
        ypp = self.cfg.ypp
        checks: list[YppCheckResult] = []
        warnings: list[str] = []

        # Estimate rendered beat durations & narration coverage
        total_duration = 0.0
        narrated_duration = 0.0
        total_narration_chars = 0
        visual_fx_count = 0
        max_unbroken_raw = 0.0
        current_raw_streak = 0.0

        for beat in plan.beats:
            raw_span = max(0.1, (beat.source_end - beat.source_start) / max(0.4, beat.speed))
            freeze_extra = sum(
                fx.freeze_hold_sec
                for fx in beat.effects
                if fx.type == EffectType.FREEZE_FRAME
            )
            speech_dur = (
                beat.audio_duration_sec
                if beat.audio_duration_sec is not None
                else estimate_korean_speech_duration(beat.narration_text)
            )
            beat_dur = max(raw_span + freeze_extra, speech_dur + 0.25 if speech_dur > 0 else raw_span)
            total_duration += beat_dur
            if speech_dur > 0:
                narrated_duration += min(beat_dur, speech_dur + 0.15)
                total_narration_chars += count_effective_chars(beat.narration_text)

            has_transform = bool(beat.effects) or abs(beat.speed - 1.0) >= 0.08
            visual_fx_count += len(beat.effects)
            if has_transform:
                current_raw_streak = 0.0
            else:
                current_raw_streak += raw_span
                max_unbroken_raw = max(max_unbroken_raw, current_raw_streak)

        coverage = round(narrated_duration / total_duration, 3) if total_duration > 0 else 0.0

        # 1) Narration Density & Commentary Coverage (25 pts)
        narration_ok = (
            coverage >= ypp.min_narration_coverage_ratio
            and total_narration_chars >= ypp.min_narration_chars
        )
        narration_score = 25 if narration_ok else int(
            25
            * min(1.0, coverage / max(0.01, ypp.min_narration_coverage_ratio))
            * min(1.0, total_narration_chars / max(1, ypp.min_narration_chars))
        )
        checks.append(
            YppCheckResult(
                name="narration_coverage",
                passed=narration_ok,
                weight=25,
                score=narration_score,
                detail=(
                    f"해설 오디오 커버리지 {coverage * 100:.1f}% (기준 ≥{ypp.min_narration_coverage_ratio * 100:.0f}%), "
                    f"유효 한국어 글자수 {total_narration_chars}자 (기준 ≥{ypp.min_narration_chars}자)"
                ),
                remediation=(
                    ""
                    if narration_ok
                    else "단순 짧은 자막 대신 상황 비유·속마음 해설·한줄평 대사를 추가해 전체 러닝타임의 65% 이상을 해설로 채우세요."
                ),
            )
        )

        # 2) Transformative Narrative Structure & Original Angle (20 pts)
        phases = {b.phase for b in plan.beats}
        roles = {b.role for b in plan.beats}
        has_arc = (
            len(plan.beats) >= ypp.min_beat_count
            and BeatPhase.HOOK in phases
            and bool(phases & {BeatPhase.CLIMAX, BeatPhase.REACTION})
            and bool(plan.original_angle.strip())
            and len(roles) >= 2
        )
        arc_score = 0
        if len(plan.beats) >= ypp.min_beat_count:
            arc_score += 5
        if BeatPhase.HOOK in phases:
            arc_score += 4
        if phases & {BeatPhase.CLIMAX, BeatPhase.REACTION}:
            arc_score += 4
        if plan.original_angle.strip():
            arc_score += 4
        if len(roles) >= 2:
            arc_score += 3
        checks.append(
            YppCheckResult(
                name="narrative_originality",
                passed=has_arc,
                weight=20,
                score=arc_score,
                detail=(
                    f"비트 {len(plan.beats)}개, 화자 역할 {len(roles)}종, "
                    f"아크 단계={sorted(p.value for p in phases)}, 독창적 기획각도={'있음' if plan.original_angle.strip() else '없음'}"
                ),
                remediation=(
                    ""
                    if has_arc
                    else "hook -> buildup -> climax/reaction -> takeaway 구조로 4개 이상 비트와 다양한 화자 역할(해설+속마음/대사)을 구성하세요."
                ),
            )
        )

        # 3) Visual Transformation & Anti-Raw-Repost (25 pts)
        visual_ok = (
            visual_fx_count >= ypp.min_visual_fx_count
            and max_unbroken_raw <= ypp.max_unbroken_raw_clip_sec
        )
        vis_score = 0
        vis_score += min(15, int(15 * (visual_fx_count / max(1, ypp.min_visual_fx_count))))
        if max_unbroken_raw <= ypp.max_unbroken_raw_clip_sec:
            vis_score += 10
        else:
            vis_score += max(0, int(10 * (ypp.max_unbroken_raw_clip_sec / max_unbroken_raw)))
        checks.append(
            YppCheckResult(
                name="visual_transformation",
                passed=visual_ok,
                weight=25,
                score=vis_score,
                detail=(
                    f"시각 연출 FX {visual_fx_count}개 (기준 ≥{ypp.min_visual_fx_count}), "
                    f"최대 무변형 원본 연속 길이 {max_unbroken_raw:.1f}초 (기준 ≤{ypp.max_unbroken_raw_clip_sec:.1f}초)"
                ),
                remediation=(
                    ""
                    if visual_ok
                    else "5초 이상 무편집 재생 구간을 쪼개고 freeze_frame, zoom_in, callout_arrow, thought_bubble 등 시각 연출을 추가하세요."
                ),
            )
        )

        # 4) Audio Transformation & Ducking (10 pts)
        audio_ok = (not ypp.require_audio_ducking) or plan.use_audio_ducking
        checks.append(
            YppCheckResult(
                name="audio_transformation",
                passed=audio_ok,
                weight=10,
                score=10 if audio_ok else 3,
                detail=f"원본 오디오 덕킹(Ducking)={plan.use_audio_ducking}, VoxCPM2 클론 해설 트랙 분리 적용",
                remediation="" if audio_ok else "`use_audio_ducking=True`로 설정해 해설 음성이 주인공이 되도록 믹싱하세요.",
            )
        )

        # 5) Copyright Attribution & Agency Risk Guard (10 pts)
        risk_approved = True if plan.candidate is None else plan.candidate.risk.approved
        has_credit = bool(plan.credit.display_text.strip() or plan.credit.creator_handle.strip())
        has_footer = "[출처" in plan.youtube.description or "Credit" in plan.youtube.description
        attr_ok = risk_approved and ((not ypp.require_credit) or (has_credit and has_footer))
        attr_score = (5 if risk_approved else 0) + (3 if has_credit else 0) + (2 if has_footer else 0)
        checks.append(
            YppCheckResult(
                name="attribution_and_rights",
                passed=attr_ok,
                weight=10,
                score=attr_score,
                detail=(
                    f"에이전시 리스크 통과={risk_approved}, 하단 출처 표기={has_credit}, "
                    f"설명란 크레딧/삭제문의={has_footer}"
                ),
                remediation=(
                    ""
                    if attr_ok
                    else "ViralHog/Jukin 등 에이전시 클립을 제외하고 원작자 출처 표기 및 삭제 요청 이메일 안내를 포함하세요."
                ),
            )
        )

        # 6) Shorts Mobile Readability & Pacing (10 pts)
        dur_ok = 12.0 <= total_duration <= 59.5
        banner_ok = (
            len(plan.top_banner.line1.strip()) <= ypp.max_top_banner_chars_per_line
            and len(plan.top_banner.line2.strip()) <= ypp.max_top_banner_chars_per_line
        )
        max_sub_len = max((len(b.subtitle_text.strip()) for b in plan.beats), default=0)
        sub_ok = max_sub_len <= ypp.max_subtitle_chars_per_line * 2
        pacing_ok = dur_ok and banner_ok and sub_ok
        pacing_score = (4 if dur_ok else 1) + (3 if banner_ok else 1) + (3 if sub_ok else 1)
        checks.append(
            YppCheckResult(
                name="shorts_readability_pacing",
                passed=pacing_ok,
                weight=10,
                score=pacing_score,
                detail=(
                    f"예상 총 길이 {total_duration:.1f}초 (권장 15~58초), "
                    f"상단 배너 {len(plan.top_banner.line1)}/{len(plan.top_banner.line2)}자, "
                    f"최대 자막 길이 {max_sub_len}자"
                ),
                remediation=(
                    ""
                    if pacing_ok
                    else "상단 배너 각 줄을 14자 이내로 줄이고, 총 길이를 15~58초 범위로 맞추세요."
                ),
            )
        )

        if plan.candidate and plan.candidate.risk.level == "medium":
            warnings.extend(plan.candidate.risk.reasons)
        if not any(
            fx.type == EffectType.FREEZE_FRAME for b in plan.beats for fx in b.effects
        ):
            warnings.append(
                "클라이맥스 구간에 `freeze_frame` 연출을 1회 이상 넣으면 변형적 해설 체감도와 시청 지속률이 크게 올라갑니다."
            )

        total_score = sum(c.score for c in checks)
        critical_failed = any(
            (not c.passed) for c in checks if c.name in ("narration_coverage", "attribution_and_rights")
        )
        passed = (total_score >= ypp.min_pass_score) and (not critical_failed)

        report = YppAuditReport(
            episode_id=plan.episode_id,
            passed=passed,
            total_score=total_score,
            min_pass_score=ypp.min_pass_score,
            estimated_total_duration_sec=round(total_duration, 2),
            narration_coverage_ratio=coverage,
            total_narration_chars=total_narration_chars,
            visual_fx_count=visual_fx_count,
            max_unbroken_raw_sec=round(max_unbroken_raw, 2),
            checks=checks,
            warnings=warnings,
        )

        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "ypp_report.json").write_text(
                report.model_dump_json(indent=2), encoding="utf-8"
            )
            (output_dir / "ypp_report.md").write_text(
                render_audit_markdown(report), encoding="utf-8"
            )

        return report


def render_audit_markdown(report: YppAuditReport) -> str:
    """Format YppAuditReport as a concise human-readable Markdown checklist."""
    status = "PASS (YPP 변형적 콘텐츠 기준 통과)" if report.passed else "FAIL (수정 필요)"
    lines = [
        f"# YPP 독창성·재사용 콘텐츠 검수 리포트 — `{report.episode_id}`",
        "",
        f"- **최종 판정**: **{status}**",
        f"- **종합 점수**: **{report.total_score} / 100** (통과 기준: {report.min_pass_score}점)",
        f"- **예상 영상 길이**: {report.estimated_total_duration_sec:.1f}초",
        f"- **해설 커버리지**: {report.narration_coverage_ratio * 100:.1f}% ({report.total_narration_chars}자)",
        f"- **시각 변형 연출 수**: {report.visual_fx_count}개 (최대 무변형 원본 연속 {report.max_unbroken_raw_sec:.1f}초)",
        "",
        "## 세부 항목 점검",
        "",
        "| 항목 | 판정 | 점수 | 상세 |",
        "|---|---|---:|---|",
    ]
    for chk in report.checks:
        icon = "PASS" if chk.passed else "FAIL"
        lines.append(f"| `{chk.name}` | {icon} | {chk.score}/{chk.weight} | {chk.detail} |")

    remediations = [c for c in report.checks if c.remediation]
    if remediations:
        lines.extend(["", "## 개선 권장 사항", ""])
        for c in remediations:
            lines.append(f"- **`{c.name}`**: {c.remediation}")

    if report.warnings:
        lines.extend(["", "## 추가 주의사항", ""])
        for w in report.warnings:
            lines.append(f"- {w}")

    return "\n".join(lines) + "\n"
