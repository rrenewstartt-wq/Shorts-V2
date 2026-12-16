"""Hardened Independent Governance Auditor for Shorts-V2 Studio Harness.

Enforces:
- All 9 standalone divisions completed with non-empty `agent_provenance` & real artifacts
- Gate 1A (Hook 95+ & '보고 싶다'), Gate 1B (Script 95+ & '보고 싶다'), YPP Originality Gate, Gate 2 (Video 95+)
- Distinct `08_independent_qa` `agent_id` (cannot match `04_comedy_script` or `07_visual_direction`)
- Live `final_mp4_sha256` cryptographic match across Render, Independent QA, Gate 2, and C5 Council
- Monotonic timestamps (`final_mp4.mtime <= 08_independent_qa <= C5_watch_listen_ship`)
- Optional `--strict-jev` mode rejecting non-live `heuristic_dry_run` gate reports for production shipping
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from shorts_v2.config import AppConfig
from shorts_v2.harness.jev_gates import (
    HookGateReport,
    ScriptGateReport,
    SourceGateReport,
    VideoGateReport,
    VoiceGateReport,
    compute_banner_sha256,
    compute_script_text_sha256,
)
from shorts_v2.harness.korean_lint import lint_script_localization
from shorts_v2.harness.registry import COUNCILS, DIVISIONS
from shorts_v2.harness.state import (
    CouncilSignoff,
    WatchListenQaReport,
    file_sha256,
    load_or_init_state,
    parse_iso_timestamp,
    save_state,
    utc_now_iso,
)
from shorts_v2.models import EpisodePlan, RenderArtifacts, YppAuditReport
from shorts_v2.sourcing.risk_guard import assess_candidate_risk


class CouncilAuditFinding(BaseModel):
    scope: str
    passed: bool
    detail: str


class CouncilAuditReport(BaseModel):
    episode_id: str
    audited_at: str = Field(default_factory=utc_now_iso)
    strict_jev: bool = False
    require_real_voice: bool = False
    ship_ready: bool
    live_final_mp4_sha256: str = ""
    divisions_completed: int
    divisions_total: int
    councils_approved: int
    councils_total: int
    findings: list[CouncilAuditFinding] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CouncilAuditor:
    """Audits every division, Jev 95+ gate, YPP gate, localization lint, real voice, independent QA, and council."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg

    def audit(
        self,
        episode_dir: Path,
        strict_jev: bool = False,
        council_agent_id: str = "council_governance_auditor",
        auto_approve_councils: bool = True,
        require_real_voice: bool = False,
    ) -> CouncilAuditReport:
        ep_dir = episode_dir.resolve()
        state = load_or_init_state(ep_dir)
        findings: list[CouncilAuditFinding] = []
        warnings: list[str] = []
        enforce_real_voice = require_real_voice or strict_jev

        # 1) Audit all 9 divisions + artifact existence
        div_pass: dict[str, bool] = {}
        for spec in DIVISIONS:
            signoff = state.divisions.get(spec.id)
            missing_artifacts = [
                rel for rel in spec.required_artifacts if not (ep_dir / rel).exists()
            ]
            has_prov = bool(signoff and signoff.status == "completed" and signoff.provenance and signoff.provenance.agent_id)
            ok = has_prov and not missing_artifacts
            div_pass[spec.id] = ok
            if ok:
                findings.append(
                    CouncilAuditFinding(
                        scope=f"division:{spec.id}",
                        passed=True,
                        detail=f"완료 ({spec.korean_name}, agent={signoff.provenance.agent_id})",  # type: ignore[union-attr]
                    )
                )
            else:
                reasons = []
                if not has_prov:
                    reasons.append("본부 signoff 미완료")
                if missing_artifacts:
                    reasons.append(f"누락 산출물: {', '.join(missing_artifacts)}")
                findings.append(
                    CouncilAuditFinding(
                        scope=f"division:{spec.id}",
                        passed=False,
                        detail=f"미충족 ({spec.korean_name}): {'; '.join(reasons)}",
                    )
                )

        ep_json_path = ep_dir / "episode.json"
        live_plan: EpisodePlan | None = None
        if ep_json_path.exists():
            live_plan = EpisodePlan.model_validate_json(ep_json_path.read_text(encoding="utf-8"))

        # 2) Audit Gate 1A (Hook + banner SHA-256 freshness)
        hook_path = ep_dir / "jev_audit" / "hook_gate_latest.json"
        hook_ok = False
        hook_report: HookGateReport | None = None
        if hook_path.exists():
            hook_report = HookGateReport.model_validate_json(hook_path.read_text(encoding="utf-8"))
            mode_ok = (not strict_jev) or (hook_report.evaluation_mode == "jev_live")
            if hook_report.evaluation_mode != "jev_live":
                warnings.append("Gate 1A가 `heuristic_dry_run` 모드로 평가되었습니다. 실전 배포 전 `TYPESAFE_API_KEY`로 라이브 Jev 평가를 실행하세요.")
            banner_sha_ok = (
                (live_plan is None)
                or (not hook_report.banner_sha256)
                or (
                    hook_report.banner_sha256
                    == compute_banner_sha256(live_plan.top_banner.line1, live_plan.top_banner.line2)
                )
            )
            hook_ok = (
                hook_report.passed_95
                and hook_report.hook_jev_95_score >= 95.0
                and hook_report.watch_verdict_binary == "보고 싶다"
                and mode_ok
                and banner_sha_ok
            )
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_1a_hook",
                    passed=hook_ok,
                    detail=(
                        f"Gate 1A: {hook_report.hook_jev_95_score}점 / '{hook_report.watch_verdict_binary}' "
                        f"(mode={hook_report.evaluation_mode}, passed={hook_report.passed_95}, banner_sha_ok={banner_sha_ok})"
                    ),
                )
            )
        else:
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_1a_hook",
                    passed=False,
                    detail="Gate 1A 리포트(`jev_audit/hook_gate_latest.json`) 없음",
                )
            )

        # 3) Audit Gate 1B (Script + script SHA-256 freshness)
        script_path = ep_dir / "jev_audit" / "script_gate_latest.json"
        script_ok = False
        script_report: ScriptGateReport | None = None
        if script_path.exists():
            script_report = ScriptGateReport.model_validate_json(script_path.read_text(encoding="utf-8"))
            mode_ok = (not strict_jev) or (script_report.evaluation_mode == "jev_live")
            if script_report.evaluation_mode != "jev_live":
                warnings.append("Gate 1B가 `heuristic_dry_run` 모드로 평가되었습니다.")
            script_sha_ok = (
                (live_plan is None)
                or (not script_report.script_text_sha256)
                or (script_report.script_text_sha256 == compute_script_text_sha256(live_plan))
            )
            script_ok = (
                script_report.passed_95
                and script_report.script_jev_95_score >= 95.0
                and script_report.watch_verdict_binary == "보고 싶다"
                and mode_ok
                and script_sha_ok
            )
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_1b_script",
                    passed=script_ok,
                    detail=(
                        f"Gate 1B: {script_report.script_jev_95_score}점 / '{script_report.watch_verdict_binary}' "
                        f"(mode={script_report.evaluation_mode}, passed={script_report.passed_95}, script_sha_ok={script_sha_ok})"
                    ),
                )
            )
        else:
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_1b_script",
                    passed=False,
                    detail="Gate 1B 리포트(`jev_audit/script_gate_latest.json`) 없음",
                )
            )

        # 4) Audit YPP Compliance Gate
        ypp_path = ep_dir / "ypp_report.json"
        ypp_ok = False
        if ypp_path.exists():
            ypp_rep = YppAuditReport.model_validate_json(ypp_path.read_text(encoding="utf-8"))
            ypp_ok = ypp_rep.passed and ypp_rep.total_score >= self.cfg.ypp.min_pass_score
            findings.append(
                CouncilAuditFinding(
                    scope="gate:ypp_auditor",
                    passed=ypp_ok,
                    detail=f"YPP 독창성 감사: {ypp_rep.total_score}/100 (passed={ypp_rep.passed})",
                )
            )
        else:
            findings.append(
                CouncilAuditFinding(
                    scope="gate:ypp_auditor",
                    passed=False,
                    detail="YPP 리포트(`ypp_report.json`) 없음",
                )
            )

        # 5) Render integrity + live final_mp4_sha256
        render_manifest_path = ep_dir / "render_manifest.json"
        live_mp4_sha256 = ""
        final_mp4_mtime = 0.0
        render_ok = False
        if render_manifest_path.exists():
            rm = RenderArtifacts.model_validate_json(render_manifest_path.read_text(encoding="utf-8"))
            mp4_path = Path(rm.output_mp4)
            if mp4_path.exists():
                live_mp4_sha256 = file_sha256(mp4_path)
                final_mp4_mtime = mp4_path.stat().st_mtime
                render_ok = rm.width == 1080 and rm.height == 1920 and rm.duration_sec >= 12.0
                findings.append(
                    CouncilAuditFinding(
                        scope="gate:render_integrity",
                        passed=render_ok,
                        detail=f"최종 MP4 확인: {rm.width}x{rm.height}, {rm.duration_sec:.2f}s, sha256={live_mp4_sha256[:16]}...",
                    )
                )
            else:
                findings.append(
                    CouncilAuditFinding(
                        scope="gate:render_integrity",
                        passed=False,
                        detail=f"렌더 매니페스트의 MP4 파일이 존재하지 않음: {mp4_path}",
                    )
                )
        else:
            findings.append(
                CouncilAuditFinding(
                    scope="gate:render_integrity",
                    passed=False,
                    detail="렌더 매니페스트(`render_manifest.json`) 없음",
                )
            )

        # 6) Audit Gate 2 (Multimodal Video Parity + live MP4 SHA-256 bind)
        video_path = ep_dir / "jev_audit" / "video_gate_latest.json"
        video_ok = False
        if video_path.exists():
            video_rep = VideoGateReport.model_validate_json(video_path.read_text(encoding="utf-8"))
            mode_ok = (not strict_jev) or (video_rep.evaluation_mode == "jev_live")
            if video_rep.evaluation_mode != "jev_live":
                warnings.append("Gate 2가 `heuristic_dry_run` 모드로 평가되었습니다.")
            sha_ok = bool(live_mp4_sha256) and (video_rep.final_mp4_sha256 == live_mp4_sha256)
            video_ok = (
                video_rep.passed_95
                and video_rep.video_parity_95_score >= 95.0
                and video_rep.watch_verdict_binary == "보고 싶다"
                and sha_ok
                and mode_ok
            )
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_2_video",
                    passed=video_ok,
                    detail=(
                        f"Gate 2: {video_rep.video_parity_95_score}점 / '{video_rep.watch_verdict_binary}', "
                        f"SHA-256 일치={sha_ok} (mode={video_rep.evaluation_mode})"
                    ),
                )
            )
        else:
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_2_video",
                    passed=False,
                    detail="Gate 2 리포트(`jev_audit/video_gate_latest.json`) 없음",
                )
            )

        # 7) Independent QA Governance (distinct agent_id + monotonic timestamp + live SHA-256)
        qa_path = ep_dir / "harness" / "qa_watch_listen.json"
        qa_integrity_ok = False
        qa_ts = 0.0
        if qa_path.exists():
            qa_rep = WatchListenQaReport.model_validate_json(qa_path.read_text(encoding="utf-8"))
            script_agent = (
                state.divisions["04_comedy_script"].provenance.agent_id
                if state.divisions["04_comedy_script"].provenance
                else ""
            )
            render_agent = (
                state.divisions["07_visual_direction"].provenance.agent_id
                if state.divisions["07_visual_direction"].provenance
                else ""
            )
            qa_div_agent = (
                state.divisions["08_independent_qa"].provenance.agent_id
                if state.divisions["08_independent_qa"].provenance
                else ""
            )

            distinct_ok = (
                bool(qa_rep.qa_agent_id)
                and qa_rep.qa_agent_id != script_agent
                and qa_rep.qa_agent_id != render_agent
                and (not qa_div_agent or qa_rep.qa_agent_id == qa_div_agent)
            )
            sha_match = bool(live_mp4_sha256) and (qa_rep.final_mp4_sha256 == live_mp4_sha256)
            qa_ts = parse_iso_timestamp(qa_rep.inspected_at)
            # Allow 1.0s filesystem mtime granularity margin
            monotonic_ok = final_mp4_mtime > 0 and (final_mp4_mtime <= qa_ts + 1.0)
            smooth_ok = (
                qa_rep.checklist.get("smooth_live_motion", True)
                and qa_rep.live_motion_pct >= 85.0
                and qa_rep.max_static_streak_sec <= 1.6
            )
            qa_integrity_ok = distinct_ok and sha_match and monotonic_ok and smooth_ok and qa_rep.verdict == "PASS"

            findings.append(
                CouncilAuditFinding(
                    scope="gate:independent_qa_integrity",
                    passed=qa_integrity_ok,
                    detail=(
                        f"독립 QA(`{qa_rep.qa_agent_id}`): distinct_agent={distinct_ok}, "
                        f"live_sha256_match={sha_match}, monotonic_ts={monotonic_ok}, "
                        f"live_motion={qa_rep.live_motion_pct:.1f}% (max_freeze={qa_rep.max_static_streak_sec:.2f}s), "
                        f"verdict={qa_rep.verdict}"
                    ),
                )
            )
        else:
            findings.append(
                CouncilAuditFinding(
                    scope="gate:independent_qa_integrity",
                    passed=False,
                    detail="독립 시청·청취 QA 리포트(`harness/qa_watch_listen.json`) 없음",
                )
            )

        # 4b) Live Bilingual Localization & Anti-Calque Lint on episode.json (catches late manual edits too)
        korean_lint_ok = True
        sourcing_rights_ok = True
        if live_plan is not None:
            lint_rep = lint_script_localization(live_plan, language=self.cfg.planning.default_language)
            korean_lint_ok = lint_rep.passed
            if korean_lint_ok:
                findings.append(
                    CouncilAuditFinding(
                        scope="gate:korean_localization_lint",
                        passed=True,
                        detail="로컬라이징·비직역 린트 통과 (영문/한일 직역·번역투·조사오류·클리셰 0건)",
                    )
                )
            else:
                hits = ", ".join(f"{it.location}:'{it.matched_text}'" for it in lint_rep.issues[:4])
                findings.append(
                    CouncilAuditFinding(
                        scope="gate:korean_localization_lint",
                        passed=False,
                        detail=f"직역·번역투·조사오류·클리셰 감지({len(lint_rep.issues)}건): {hits}",
                    )
                )

            # 4b-2) Hardened Copyright / Mega-Creator / Broadcast Firewall on candidate metadata
            cand_to_screen = live_plan.candidate
            if cand_to_screen is None and (ep_dir / "candidate.json").exists():
                try:
                    from shorts_v2.models import RedditCandidate

                    cand_to_screen = RedditCandidate.model_validate_json(
                        (ep_dir / "candidate.json").read_text(encoding="utf-8")
                    )
                except Exception:
                    cand_to_screen = None
            if cand_to_screen is not None:
                risk = assess_candidate_risk(
                    cand_to_screen,
                    agency_blocklist=self.cfg.sourcing.agency_blocklist,
                    mega_creator_blocklist=self.cfg.sourcing.mega_creator_blocklist,
                    broadcast_blocklist=self.cfg.sourcing.broadcast_blocklist,
                    max_creator_followers=self.cfg.sourcing.max_creator_followers,
                )
                sourcing_rights_ok = risk.approved
                findings.append(
                    CouncilAuditFinding(
                        scope="gate:sourcing_rights_guard",
                        passed=sourcing_rights_ok,
                        detail=(
                            f"저작권·메가크리에이터·방송중계 방화벽: category={risk.rights_category}, "
                            f"level={risk.level}, approved={risk.approved}"
                            + (f" ({'; '.join(risk.reasons[:2])})" if not risk.approved else "")
                        ),
                    )
                )

        # 4c) Voice Manifest & Real VoxCPM2 Cloning Check
        voice_manifest_path = ep_dir / "voice_manifest.json"
        voice_real_ok = True
        if voice_manifest_path.exists():
            vm_raw = json.loads(voice_manifest_path.read_text(encoding="utf-8"))
            v_backend = str(vm_raw.get("backend", "unknown"))
            v_dur = float(vm_raw.get("total_narration_sec", 0.0))
            is_real_voice = v_backend in ("voxcpm2_local", "voxcpm2_http", "pre_recorded")
            if v_backend == "dry_run":
                warnings.append(
                    "음성 트랙이 임시 `dry_run` 오디오입니다. 실제 배포 전 VoxCPM2 본인 목소리 클로닝(`--backend voxcpm2_local` 또는 `voxcpm2_http`)을 실행하세요."
                )
            voice_real_ok = (not enforce_real_voice) or is_real_voice
            findings.append(
                CouncilAuditFinding(
                    scope="gate:real_voice_cloning",
                    passed=voice_real_ok,
                    detail=f"음성 백엔드=`{v_backend}` (총 {v_dur:.2f}s, real_voice={is_real_voice}, required={enforce_real_voice})",
                )
            )
        else:
            voice_real_ok = False
            findings.append(
                CouncilAuditFinding(
                    scope="gate:real_voice_cloning",
                    passed=False,
                    detail="음성 매니페스트(`voice_manifest.json`) 없음",
                )
            )

        # 4d) Optional Gate 0 (Source 4-Scorer) & Gate 1C (Voice 4-Scorer) audit (enforced if present or strict_jev)
        source_gate_ok = True
        src_gate_path = ep_dir / "jev_audit" / "source_gate_latest.json"
        if src_gate_path.exists():
            src_rep = SourceGateReport.model_validate_json(src_gate_path.read_text(encoding="utf-8"))
            mode_ok = (not strict_jev) or (src_rep.evaluation_mode == "jev_live")
            source_gate_ok = (
                src_rep.passed_95
                and src_rep.source_jev_95_score >= 95.0
                and src_rep.watch_verdict_binary == "보고 싶다"
                and mode_ok
            )
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_0_source",
                    passed=source_gate_ok,
                    detail=(
                        f"Gate 0: {src_rep.source_jev_95_score}점 / '{src_rep.watch_verdict_binary}' "
                        f"(mode={src_rep.evaluation_mode}, passed={src_rep.passed_95})"
                    ),
                )
            )
        elif strict_jev:
            source_gate_ok = False
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_0_source",
                    passed=False,
                    detail="Gate 0 리포트(`jev_audit/source_gate_latest.json`) 없음 (strict_jev 필수)",
                )
            )

        voice_gate_ok = True
        voice_gate_path = ep_dir / "jev_audit" / "voice_gate_latest.json"
        if voice_gate_path.exists():
            vg_rep = VoiceGateReport.model_validate_json(voice_gate_path.read_text(encoding="utf-8"))
            mode_ok = (not strict_jev) or (vg_rep.evaluation_mode == "jev_live")
            voice_gate_ok = (
                vg_rep.passed_95
                and vg_rep.voice_jev_95_score >= 95.0
                and vg_rep.watch_verdict_binary == "보고 싶다"
                and mode_ok
            )
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_1c_voice",
                    passed=voice_gate_ok,
                    detail=(
                        f"Gate 1C: {vg_rep.voice_jev_95_score}점 / '{vg_rep.watch_verdict_binary}' "
                        f"(mode={vg_rep.evaluation_mode}, passed={vg_rep.passed_95})"
                    ),
                )
            )
        elif strict_jev:
            voice_gate_ok = False
            findings.append(
                CouncilAuditFinding(
                    scope="gate:gate_1c_voice",
                    passed=False,
                    detail="Gate 1C 리포트(`jev_audit/voice_gate_latest.json`) 없음 (strict_jev 필수)",
                )
            )

        # 4e) Dedicated 3-Surface Japanese Native Proofreader Gate (mandatory for Japanese episodes)
        jp_native_qa_ok = True
        detected_lang = self.cfg.planning.default_language
        if live_plan is not None:
            from shorts_v2.harness.korean_lint import detect_plan_language

            detected_lang = detect_plan_language(
                live_plan,
                default_language=self.cfg.planning.default_language,
            )
        if detected_lang == "ja":
            from shorts_v2.harness.japanese_qa import JapaneseNativeQaReport

            jp_qa_path = ep_dir / "jev_audit" / "jp_native_qa_latest.json"
            if jp_qa_path.exists():
                jp_rep = JapaneseNativeQaReport.model_validate_json(jp_qa_path.read_text(encoding="utf-8"))
                mode_ok = (not strict_jev) or (jp_rep.evaluation_mode == "jev_live")
                asr_ok = (not strict_jev) or jp_rep.asr_verified
                screen_ok = (not strict_jev) or jp_rep.screen_verified
                sha_ok = (
                    (not live_mp4_sha256)
                    or (not jp_rep.final_mp4_sha256)
                    or (jp_rep.final_mp4_sha256 == live_mp4_sha256)
                )
                jp_native_qa_ok = (
                    jp_rep.passed_95
                    and jp_rep.jp_native_qa_95_score >= 95.0
                    and len(jp_rep.deterministic_lint_issues) == 0
                    and sha_ok
                    and mode_ok
                    and asr_ok
                    and screen_ok
                )
                findings.append(
                    CouncilAuditFinding(
                        scope="gate:jp_native_qa",
                        passed=jp_native_qa_ok,
                        detail=(
                            f"일본어 3중 원어민 검수(대본·내레이션·화면): {jp_rep.jp_native_qa_95_score}점 / "
                            f"'{jp_rep.verdict}' (ASR={jp_rep.asr_verified}/ok={asr_ok}, "
                            f"화면={jp_rep.screen_verified}/ok={screen_ok}, "
                            f"SHA일치={sha_ok}, mode={jp_rep.evaluation_mode})"
                        ),
                    )
                )
            elif strict_jev:
                jp_native_qa_ok = False
                findings.append(
                    CouncilAuditFinding(
                        scope="gate:jp_native_qa",
                        passed=False,
                        detail=(
                            "일본어 3중 원어민 검수 리포트(`jev_audit/jp_native_qa_latest.json`) 없음 "
                            "(일본어판 strict_jev 필수 — `shorts-v2 --config config/jp.yaml harness jp-qa <ep>` 실행 필요)"
                        ),
                    )
                )

        # 8) Evaluate & sign off all 5 cross-team councils
        gate_map: dict[str, bool] = {
            "risk_guard": div_pass.get("01_sourcing_radar", False)
            and div_pass.get("02_beat_forensics", False)
            and source_gate_ok
            and sourcing_rights_ok,
            "gate_1a_hook": hook_ok,
            "gate_1b_script": script_ok and korean_lint_ok,
            "ypp_auditor": ypp_ok,
            "render_integrity": render_ok and voice_real_ok and voice_gate_ok,
            "gate_2_video": video_ok,
            "independent_qa_integrity": qa_integrity_ok and korean_lint_ok and jp_native_qa_ok,
        }

        councils_approved = 0
        for cspec in COUNCILS:
            members_ok = all(div_pass.get(m, False) for m in cspec.member_divisions)
            gates_ok = all(gate_map.get(g, False) for g in cspec.required_gates)
            c_ok = members_ok and gates_ok
            now_iso = utc_now_iso()

            # Extra monotonic guard for C5: signed_at >= qa_ts
            if cspec.id == "C5_watch_listen_ship" and qa_ts > 0:
                if parse_iso_timestamp(now_iso) + 0.5 < qa_ts:
                    c_ok = False

            if auto_approve_councils:
                state.councils[cspec.id] = CouncilSignoff(
                    council_id=cspec.id,
                    status="approved" if c_ok else "rejected",
                    signed_by_agent_id=council_agent_id,
                    signed_at=now_iso,
                    final_mp4_sha256=live_mp4_sha256 if cspec.id in ("C4_voice_visual_lock", "C5_watch_listen_ship") else "",
                    gate_summary={g: gate_map.get(g, False) for g in cspec.required_gates},
                    notes="Auto-verified by CouncilAuditor" if c_ok else "Failed required divisions or gates",
                )
            if c_ok:
                councils_approved += 1
            findings.append(
                CouncilAuditFinding(
                    scope=f"council:{cspec.id}",
                    passed=c_ok,
                    detail=f"{cspec.korean_name}: members_ok={members_ok}, gates_ok={gates_ok}",
                )
            )

        save_state(ep_dir, state)

        divs_done = sum(1 for ok in div_pass.values() if ok)
        ship_ready = (divs_done == len(DIVISIONS)) and (councils_approved == len(COUNCILS))
        report = CouncilAuditReport(
            episode_id=state.episode_id,
            strict_jev=strict_jev,
            require_real_voice=enforce_real_voice,
            ship_ready=ship_ready,
            live_final_mp4_sha256=live_mp4_sha256,
            divisions_completed=divs_done,
            divisions_total=len(DIVISIONS),
            councils_approved=councils_approved,
            councils_total=len(COUNCILS),
            findings=findings,
            warnings=warnings,
        )

        out_json = ep_dir / "harness" / "council_audit.json"
        out_md = ep_dir / "harness" / "council_audit.md"
        out_json.write_text(json.dumps(report.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
        out_md.write_text(render_council_audit_md(report), encoding="utf-8")
        return report


def render_council_audit_md(report: CouncilAuditReport) -> str:
    verdict = "SHIP READY (전 본부·전 게이트·전 위원회 승인 완료)" if report.ship_ready else "BLOCKED (미통과 항목 존재)"
    lines = [
        f"# Shorts-V2 독립 스튜디오 하네스 거버넌스 감사 — `{report.episode_id}`",
        "",
        f"- **최종 출하 판정**: **{verdict}**",
        f"- **독립 본부 완료**: {report.divisions_completed} / {report.divisions_total}",
        f"- **교차 심의 위원회 승인**: {report.councils_approved} / {report.councils_total}",
        f"- **Strict Live-Jev 모드**: `{report.strict_jev}`",
        f"- **실음성(VoxCPM2) 강제 모드**: `{report.require_real_voice}`",
        f"- **Live Final MP4 SHA-256**: `{report.live_final_mp4_sha256 or 'N/A'}`",
        "",
        "| 감사 범위 | 판정 | 상세 |",
        "|---|---|---|",
    ]
    for f in report.findings:
        st = "PASS" if f.passed else "FAIL"
        lines.append(f"| `{f.scope}` | {st} | {f.detail} |")

    if report.warnings:
        lines.extend(["", "## 주의사항", *[f"- {w}" for w in report.warnings]])
    return "\n".join(lines) + "\n"
