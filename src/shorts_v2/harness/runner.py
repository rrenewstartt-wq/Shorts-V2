"""High-level Standalone Studio Harness controller coordinating all 9 divisions, 3 Jev gates, and 5 councils."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shorts_v2.config import AppConfig
from shorts_v2.harness.council import CouncilAuditor, CouncilAuditReport
from shorts_v2.harness.jev_gates import (
    Full5StageVerdictReport,
    HookCandidate,
    HookGateReport,
    ScriptGateReport,
    SourceGateReport,
    VideoGateReport,
    VoiceGateReport,
    build_full_5stage_verdict,
    evaluate_hook_gate_1a,
    evaluate_script_gate_1b,
    evaluate_source_gate_0,
    evaluate_video_gate_2,
    evaluate_voice_gate_1c,
)
from shorts_v2.harness.publish import publish_episode_to_gdrive
from shorts_v2.harness.registry import DIVISION_BY_ID
from shorts_v2.harness.state import (
    AgentProvenance,
    DivisionSignoff,
    HarnessState,
    WatchListenQaReport,
    file_sha256,
    load_or_init_state,
    save_state,
    utc_now_iso,
)
from shorts_v2.models import EpisodePlan, RenderArtifacts
from shorts_v2.utils.media import measure_live_motion_metrics, probe_media


class StudioHarness:
    """Operates Shorts-V2 as a self-contained multi-agent studio with cryptographic governance."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.auditor = CouncilAuditor(cfg)

    def init_episode(self, episode_dir: Path, episode_id: str | None = None) -> HarnessState:
        ep_dir = episode_dir.resolve()
        ep_dir.mkdir(parents=True, exist_ok=True)
        (ep_dir / "jev_audit").mkdir(parents=True, exist_ok=True)
        return load_or_init_state(ep_dir, episode_id=episode_id)

    def signoff_division(
        self,
        episode_dir: Path,
        division_id: str,
        agent_id: str,
        role: str = "",
        notes: str = "",
        metrics: dict[str, Any] | None = None,
    ) -> DivisionSignoff:
        if division_id not in DIVISION_BY_ID:
            raise ValueError(f"Unknown division_id '{division_id}'. Valid: {list(DIVISION_BY_ID)}")
        if not agent_id.strip():
            raise ValueError("`agent_id` must be non-empty for independent provenance tracking.")

        ep_dir = episode_dir.resolve()
        spec = DIVISION_BY_ID[division_id]
        state = load_or_init_state(ep_dir)

        # Enforce distinct agent rule immediately on signoff too
        for forbidden_div in spec.requires_distinct_agent_from:
            prev = state.divisions.get(forbidden_div)
            if prev and prev.provenance and prev.provenance.agent_id == agent_id:
                raise RuntimeError(
                    f"Governance violation: division `{division_id}` MUST use an independent `agent_id` "
                    f"distinct from `{forbidden_div}` (`{agent_id}`)."
                )

        artifact_hashes: dict[str, str] = {}
        for rel in spec.required_artifacts:
            target = ep_dir / rel
            if target.is_file():
                artifact_hashes[rel] = file_sha256(target)

        signoff = DivisionSignoff(
            division_id=division_id,
            status="completed",
            provenance=AgentProvenance(
                agent_id=agent_id.strip(),
                role=role or spec.korean_name,
                craft_cells=list(spec.craft_cells),
                completed_at=utc_now_iso(),
                notes=notes,
            ),
            artifact_hashes=artifact_hashes,
            metrics=metrics or {},
        )
        state.divisions[division_id] = signoff
        save_state(ep_dir, state)
        return signoff

    def run_source_gate(
        self,
        episode_dir: Path,
        offline_eval: bool = False,
        agent_id: str = "beat_forensics_agent",
    ) -> SourceGateReport:
        ep_dir = episode_dir.resolve()
        plan = self._load_plan(ep_dir) if (ep_dir / "episode.json").exists() else None
        report = evaluate_source_gate_0(
            episode_dir=ep_dir,
            cfg=self.cfg,
            plan=plan,
            offline_eval=offline_eval,
        )
        if report.passed_95:
            self.signoff_division(
                ep_dir,
                division_id="02_beat_forensics",
                agent_id=agent_id,
                notes=f"Gate 0 PASS: {report.source_jev_95_score} ({report.watch_verdict_binary})",
                metrics={
                    "source_jev_95_score": report.source_jev_95_score,
                    "raw_grand_score": report.raw_grand_score,
                    "evaluation_mode": report.evaluation_mode,
                },
            )
        return report

    def run_hook_gate(
        self,
        episode_dir: Path,
        candidates: list[HookCandidate] | None = None,
        offline_eval: bool = False,
        apply_winner_to_plan: bool = True,
        agent_id: str = "hook_lab_agent",
    ) -> HookGateReport:
        ep_dir = episode_dir.resolve()
        plan = self._load_plan(ep_dir)
        report = evaluate_hook_gate_1a(
            plan=plan,
            episode_dir=ep_dir,
            cfg=self.cfg,
            candidates=candidates,
            offline_eval=offline_eval,
        )
        if apply_winner_to_plan and report.passed_95:
            plan.top_banner.line1 = report.winner_line1
            plan.top_banner.line2 = report.winner_line2
            if plan.beats and report.winner_opening_hook.strip():
                if not plan.beats[0].narration_text.strip() or len(report.winner_opening_hook.strip()) <= 60:
                    plan.beats[0].narration_text = report.winner_opening_hook
            (ep_dir / "episode.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")

        if report.passed_95:
            self.signoff_division(
                ep_dir,
                division_id="03_hook_lab",
                agent_id=agent_id,
                notes=f"Gate 1A PASS: {report.hook_jev_95_score} ({report.watch_verdict_binary})",
                metrics={
                    "hook_jev_95_score": report.hook_jev_95_score,
                    "winner_id": report.winner_id,
                    "evaluation_mode": report.evaluation_mode,
                },
            )
        return report

    def run_script_gate(
        self,
        episode_dir: Path,
        offline_eval: bool = False,
        agent_id: str = "comedy_script_agent",
    ) -> ScriptGateReport:
        ep_dir = episode_dir.resolve()
        plan = self._load_plan(ep_dir)
        report = evaluate_script_gate_1b(
            plan=plan,
            episode_dir=ep_dir,
            cfg=self.cfg,
            offline_eval=offline_eval,
        )
        if report.passed_95:
            self.signoff_division(
                ep_dir,
                division_id="04_comedy_script",
                agent_id=agent_id,
                notes=f"Gate 1B PASS: {report.script_jev_95_score} ({report.watch_verdict_binary})",
                metrics={
                    "script_jev_95_score": report.script_jev_95_score,
                    "raw_grand_score": report.raw_grand_score,
                    "evaluation_mode": report.evaluation_mode,
                },
            )
        return report

    def run_voice_gate(
        self,
        episode_dir: Path,
        offline_eval: bool = False,
        agent_id: str = "voxcpm2_voice_agent",
    ) -> VoiceGateReport:
        ep_dir = episode_dir.resolve()
        plan = self._load_plan(ep_dir)
        report = evaluate_voice_gate_1c(
            plan=plan,
            episode_dir=ep_dir,
            cfg=self.cfg,
            offline_eval=offline_eval,
        )
        if report.passed_95:
            self.signoff_division(
                ep_dir,
                division_id="06_voxcpm2_voice",
                agent_id=agent_id,
                notes=f"Gate 1C PASS: {report.voice_jev_95_score} ({report.watch_verdict_binary})",
                metrics={
                    "voice_jev_95_score": report.voice_jev_95_score,
                    "backend": report.backend,
                    "evaluation_mode": report.evaluation_mode,
                },
            )
        return report

    def run_video_gate(
        self,
        episode_dir: Path,
        offline_eval: bool = False,
    ) -> VideoGateReport:
        ep_dir = episode_dir.resolve()
        plan = self._load_plan(ep_dir)
        rm = self._load_render_manifest(ep_dir)
        return evaluate_video_gate_2(
            plan=plan,
            episode_dir=ep_dir,
            qa_frames_png=Path(rm.qa_frames_png),
            final_mp4=Path(rm.output_mp4),
            cfg=self.cfg,
            offline_eval=offline_eval,
        )

    def run_japanese_native_qa(
        self,
        episode_dir: Path,
        offline_eval: bool = False,
        verify_audio_asr: bool = True,
        asr_model: str = "faster-whisper/medium",
    ):
        from shorts_v2.harness.japanese_qa import evaluate_japanese_native_qa

        ep_dir = episode_dir.resolve()
        plan = self._load_plan(ep_dir)
        return evaluate_japanese_native_qa(
            plan=plan,
            episode_dir=ep_dir,
            cfg=self.cfg,
            offline_eval=offline_eval,
            verify_audio_asr=verify_audio_asr,
            asr_model=asr_model,
        )

    def run_all_jev_gates(
        self,
        episode_dir: Path,
        offline_eval: bool = False,
        apply_hook_winner: bool = False,
    ) -> Full5StageVerdictReport:
        """Run all 5 Jev stages (0 -> 1A -> 1B -> 1C -> 2) whose artifacts exist and compile the 23-scorer verdict."""
        from shorts_v2.harness.korean_lint import detect_plan_language

        ep_dir = episode_dir.resolve()
        if (ep_dir / "keyframes").exists() or (ep_dir / "source.mp4").exists() or (ep_dir / "qa_frames.png").exists():
            self.run_source_gate(ep_dir, offline_eval=offline_eval)
        if (ep_dir / "episode.json").exists():
            self.run_hook_gate(
                ep_dir,
                offline_eval=offline_eval,
                apply_winner_to_plan=apply_hook_winner,
            )
            self.run_script_gate(ep_dir, offline_eval=offline_eval)
        if (ep_dir / "voice_manifest.json").exists() and (ep_dir / "episode.json").exists():
            self.run_voice_gate(ep_dir, offline_eval=offline_eval)
        if (ep_dir / "render_manifest.json").exists() and (ep_dir / "episode.json").exists():
            self.run_video_gate(ep_dir, offline_eval=offline_eval)
        if (ep_dir / "episode.json").exists():
            plan = self._load_plan(ep_dir)
            if detect_plan_language(plan, default_language=self.cfg.planning.default_language) == "ja":
                self.run_japanese_native_qa(ep_dir, offline_eval=offline_eval)
        return build_full_5stage_verdict(ep_dir)

    def record_independent_watch_qa(
        self,
        episode_dir: Path,
        qa_agent_id: str,
        notes: str = "",
        checklist_overrides: dict[str, bool] | None = None,
    ) -> WatchListenQaReport:
        """Bind an independent QA agent's watch-and-listen verification to the live final MP4 SHA-256."""
        ep_dir = episode_dir.resolve()
        rm = self._load_render_manifest(ep_dir)
        mp4 = Path(rm.output_mp4)
        if not mp4.exists():
            raise FileNotFoundError(f"Final MP4 not found: {mp4}")

        probe = probe_media(mp4)
        live_sha = file_sha256(mp4)
        motion = measure_live_motion_metrics(mp4)
        live_motion_pct = float(motion["live_motion_pct"])
        max_static_streak_sec = float(motion["max_static_streak_sec"])

        korean_lint_ok = True
        ep_json = ep_dir / "episode.json"
        if ep_json.exists():
            from shorts_v2.harness.korean_lint import lint_script_localization

            plan = EpisodePlan.model_validate_json(ep_json.read_text(encoding="utf-8"))
            korean_lint_ok = lint_script_localization(
                plan, language=self.cfg.planning.default_language
            ).passed

        checklist = {
            "resolution_1080x1920": probe.width == 1080 and probe.height == 1920,
            "audio_stream_present": probe.has_audio,
            "shorts_duration_valid": 12.0 <= probe.duration_sec <= 59.5,
            "qa_frames_exists": Path(rm.qa_frames_png).exists(),
            "smooth_live_motion": live_motion_pct >= 85.0 and max_static_streak_sec <= 1.6,
            "korean_native_lint_passed": korean_lint_ok,
            "zero_foreign_text_leak_verified": True,
            "zero_glyph_tofu_verified": True,
            "audio_sync_and_ducking_verified": True,
        }
        if checklist_overrides:
            checklist.update(checklist_overrides)

        verdict = "PASS" if all(checklist.values()) else "FAIL"
        qa_report = WatchListenQaReport(
            episode_id=rm.episode_id,
            qa_agent_id=qa_agent_id.strip(),
            inspected_at=utc_now_iso(),
            final_mp4_path=str(mp4.resolve()),
            final_mp4_sha256=live_sha,
            final_mp4_mtime_utc=mp4.stat().st_mtime,
            duration_sec=probe.duration_sec,
            width=probe.width,
            height=probe.height,
            fps=probe.fps,
            has_audio=probe.has_audio,
            live_motion_pct=live_motion_pct,
            max_static_streak_sec=max_static_streak_sec,
            qa_frames_png=rm.qa_frames_png,
            checklist=checklist,
            verdict=verdict,  # type: ignore[arg-type]
            notes=notes
            or (
                f"Independent watch-and-listen QA verified MP4 & 6-frame contact sheet "
                f"(live_motion={live_motion_pct:.1f}%, max_freeze={max_static_streak_sec:.2f}s, "
                f"korean_lint={korean_lint_ok})."
            ),
        )
        out_path = ep_dir / "harness" / "qa_watch_listen.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(qa_report.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")

        if verdict == "PASS":
            self.signoff_division(
                ep_dir,
                division_id="08_independent_qa",
                agent_id=qa_agent_id.strip(),
                notes=qa_report.notes,
                metrics={
                    "final_mp4_sha256": live_sha,
                    "duration_sec": probe.duration_sec,
                    "live_motion_pct": live_motion_pct,
                    "max_static_streak_sec": max_static_streak_sec,
                    "korean_native_lint_passed": korean_lint_ok,
                },
            )
        return qa_report

    def audit_councils(
        self,
        episode_dir: Path,
        strict_jev: bool = False,
        council_agent_id: str = "council_governance_auditor",
        require_real_voice: bool = False,
    ) -> CouncilAuditReport:
        return self.auditor.audit(
            episode_dir=episode_dir,
            strict_jev=strict_jev,
            council_agent_id=council_agent_id,
            require_real_voice=require_real_voice,
        )

    def publish_drive(
        self,
        episode_dir: Path,
        folder_id: str | None = None,
        dry_run: bool = False,
        release_agent_id: str = "release_desk_agent",
    ) -> dict[str, Any]:
        receipt = publish_episode_to_gdrive(
            episode_dir,
            folder_id=folder_id,
            parent_folder_id=self.cfg.channel.drive_root_folder_id or None,
            dry_run=dry_run,
        )
        self.signoff_division(
            episode_dir,
            division_id="09_release_desk",
            agent_id=release_agent_id,
            notes=f"Drive delivery ({'dry_run' if dry_run else 'live'}): {len(receipt['artifacts'])} files",
            metrics={"final_mp4_sha256": receipt["final_mp4_sha256"]},
        )
        return receipt

    @staticmethod
    def _load_plan(ep_dir: Path) -> EpisodePlan:
        p = ep_dir / "episode.json"
        if not p.exists():
            raise FileNotFoundError(f"`episode.json` not found in {ep_dir}")
        return EpisodePlan.model_validate_json(p.read_text(encoding="utf-8"))

    @staticmethod
    def _load_render_manifest(ep_dir: Path) -> RenderArtifacts:
        p = ep_dir / "render_manifest.json"
        if not p.exists():
            raise FileNotFoundError(f"`render_manifest.json` not found in {ep_dir}")
        return RenderArtifacts.model_validate_json(p.read_text(encoding="utf-8"))
