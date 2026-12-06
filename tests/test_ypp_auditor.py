"""Tests verifying the YPP Originality Gate rejects lazy raw reposts and passes transformative plans."""

from __future__ import annotations

from pathlib import Path

from shorts_v2.config import AppConfig
from shorts_v2.models import (
    Beat,
    BeatPhase,
    CreditInfo,
    EpisodePlan,
    SpeakerRole,
    TopBanner,
    YouTubeMetadata,
)
from shorts_v2.planning.planner import EpisodePlanner
from shorts_v2.sourcing.ingest import ingest_local_video
from shorts_v2.ypp.auditor import YppAuditor


def test_ypp_auditor_rejects_lazy_raw_clip_repost(test_cfg: AppConfig, tmp_path: Path) -> None:
    lazy_plan = EpisodePlan(
        episode_id="lazy-repost",
        source_video_path="/tmp/fake.mp4",
        source_duration_sec=20.0,
        concept_summary="",
        original_angle="",
        top_banner=TopBanner(line1="웃긴 영상", line2="보셈"),
        beats=[
            Beat(
                index=1,
                phase=BeatPhase.BUILDUP,
                role=SpeakerRole.NARRATOR,
                source_start=0.0,
                source_end=20.0,
                narration_text="와 진짜 웃기네요",
                subtitle_text="ㅋㅋㅋ",
                effects=[],
            )
        ],
        credit=CreditInfo(platform="Reddit", creator_handle="", display_text=""),
        youtube=YouTubeMetadata(title="웃긴 영상", description="그냥 올림"),
        use_audio_ducking=False,
    )
    report = YppAuditor(test_cfg).audit(lazy_plan, output_dir=tmp_path)
    assert report.passed is False
    assert report.total_score < test_cfg.ypp.min_pass_score
    assert (tmp_path / "ypp_report.md").exists()
    assert (tmp_path / "ypp_report.json").exists()


def test_ypp_auditor_passes_transformative_template_plan(
    test_cfg: AppConfig,
    vertical_sample_video: Path,
) -> None:
    cand, ep_dir = ingest_local_video(
        video_path=vertical_sample_video,
        cfg=test_cfg,
        title="Unexpected twist in kitchen",
        author="chef_mike",
        subreddit="Unexpected",
    )
    plan = EpisodePlanner(test_cfg).create_plan(cand, ep_dir, mode="template")
    report = YppAuditor(test_cfg).audit(plan, output_dir=ep_dir)

    assert report.passed is True
    assert report.total_score >= 90
    assert report.narration_coverage_ratio >= 0.65
    assert report.visual_fx_count >= 5
    assert (ep_dir / "ypp_report.md").read_text(encoding="utf-8").find("PASS") != -1
