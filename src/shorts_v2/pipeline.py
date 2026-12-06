"""End-to-end Shorts-V2 pipeline orchestrator (source/ingest -> plan -> YPP audit -> VoxCPM2 -> render)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from shorts_v2.config import AppConfig
from shorts_v2.models import (
    EpisodePlan,
    RedditCandidate,
    RenderArtifacts,
    VoiceManifest,
    YppAuditReport,
)
from shorts_v2.planning.planner import EpisodePlanner
from shorts_v2.render.composer import ShortsComposer
from shorts_v2.sourcing.ingest import ingest_local_video
from shorts_v2.sourcing.reddit import RedditSourcer
from shorts_v2.utils.text import slugify
from shorts_v2.voice.engine import synthesize_episode_narration
from shorts_v2.ypp.auditor import YppAuditor


@dataclass
class PipelineResult:
    episode_dir: Path
    candidate: RedditCandidate
    plan: EpisodePlan
    audit: YppAuditReport
    voice: VoiceManifest
    render: RenderArtifacts


class ShortsPipeline:
    """Coordinates every stage of Shorts-V2 with resumable per-episode workspaces."""

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.sourcer = RedditSourcer(cfg)
        self.planner = EpisodePlanner(cfg)
        self.auditor = YppAuditor(cfg)
        self.composer = ShortsComposer(cfg)

    def run_from_local_video(
        self,
        video_path: str | Path,
        title: str = "",
        author: str = "original_creator",
        subreddit: str = "Unexpected",
        source_url: str = "",
        platform: str = "Reddit",
        plan_mode: str = "auto",
        voice_backend: str | None = None,
        voice_profile: str | None = None,
        recordings_dir: Path | None = None,
        skip_audit: bool = False,
        episode_dir: Path | None = None,
    ) -> PipelineResult:
        candidate, ep_dir = ingest_local_video(
            video_path=video_path,
            cfg=self.cfg,
            title=title,
            author=author,
            subreddit=subreddit,
            source_url=source_url,
            platform=platform,
            episode_dir=episode_dir,
        )
        return self._execute_from_candidate(
            candidate=candidate,
            episode_dir=ep_dir,
            plan_mode=plan_mode,
            voice_backend=voice_backend,
            voice_profile=voice_profile,
            recordings_dir=recordings_dir,
            skip_audit=skip_audit,
        )

    def run_from_reddit(
        self,
        subreddits: list[str] | None = None,
        pick_index: int = 0,
        plan_mode: str = "auto",
        voice_backend: str | None = None,
        voice_profile: str | None = None,
        skip_audit: bool = False,
    ) -> PipelineResult:
        candidates = self.sourcer.discover(subreddits=subreddits, top_n=max(10, pick_index + 1))
        if not candidates:
            raise RuntimeError("No approved viral Reddit candidates matched the sourcing criteria.")
        if pick_index >= len(candidates):
            raise IndexError(f"Requested candidate index {pick_index}, but only {len(candidates)} found.")

        chosen = candidates[pick_index]
        ep_slug = f"{slugify(chosen.title, max_len=28)}-{chosen.id}"
        ep_dir = self.cfg.workspace_dir / "episodes" / ep_slug
        ep_dir.mkdir(parents=True, exist_ok=True)

        self.sourcer.download_candidate(chosen, ep_dir)
        (ep_dir / "candidate.json").write_text(chosen.model_dump_json(indent=2), encoding="utf-8")

        result = self._execute_from_candidate(
            candidate=chosen,
            episode_dir=ep_dir,
            plan_mode=plan_mode,
            voice_backend=voice_backend,
            voice_profile=voice_profile,
            skip_audit=skip_audit,
        )
        self.sourcer.ledger.mark_processed(chosen.id)
        return result

    def _execute_from_candidate(
        self,
        candidate: RedditCandidate,
        episode_dir: Path,
        plan_mode: str = "auto",
        voice_backend: str | None = None,
        voice_profile: str | None = None,
        recordings_dir: Path | None = None,
        skip_audit: bool = False,
    ) -> PipelineResult:
        # 1) Plan (extract keyframes + comedy script + visual direction)
        plan = self.planner.create_plan(candidate, episode_dir, mode=plan_mode)

        # 2) Pre-voice YPP gate check
        pre_audit = self.auditor.audit(plan, output_dir=episode_dir)
        if not pre_audit.passed and not skip_audit:
            raise RuntimeError(
                f"YPP Originality Gate FAILED ({pre_audit.total_score}/{pre_audit.min_pass_score}). "
                f"Review `{episode_dir / 'ypp_report.md'}`, refine `{episode_dir / 'episode.json'}`, "
                f"or pass `--skip-audit` to force rendering."
            )

        # 3) VoxCPM2 voice cloning synthesis + broadcast mastering
        voice_manifest = synthesize_episode_narration(
            plan=plan,
            episode_dir=episode_dir,
            cfg=self.cfg,
            backend_override=voice_backend,
            profile_name=voice_profile,
            recordings_dir=recordings_dir,
        )

        # 4) Re-audit with exact measured voice durations
        final_audit = self.auditor.audit(plan, output_dir=episode_dir)
        if not final_audit.passed and not skip_audit:
            raise RuntimeError(
                f"Post-voice YPP Audit FAILED ({final_audit.total_score}/{final_audit.min_pass_score}). "
                f"Check `{episode_dir / 'ypp_report.md'}`."
            )

        # 5) Render final 1080x1920 @해치웠나-style Short + SRT + upload pack + QA frames
        artifacts = self.composer.compose(plan, episode_dir)

        return PipelineResult(
            episode_dir=episode_dir,
            candidate=candidate,
            plan=plan,
            audit=final_audit,
            voice=voice_manifest,
            render=artifacts,
        )
