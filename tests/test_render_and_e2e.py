"""End-to-end rendering and full pipeline integration tests (9:16 MP4, blur zones, freeze frames, SRT, QA)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from shorts_v2.config import AppConfig
from shorts_v2.models import BlurZone
from shorts_v2.pipeline import ShortsPipeline
from shorts_v2.planning.planner import EpisodePlanner
from shorts_v2.render.composer import ShortsComposer
from shorts_v2.sourcing.ingest import ingest_local_video
from shorts_v2.utils.media import measure_live_motion_metrics, probe_media
from shorts_v2.voice.engine import synthesize_episode_narration


def test_full_e2e_pipeline_vertical_video(
    test_cfg: AppConfig,
    vertical_sample_video: Path,
) -> None:
    pipeline = ShortsPipeline(test_cfg)
    result = pipeline.run_from_local_video(
        video_path=vertical_sample_video,
        title="Rookie outsmarts veteran crew",
        author="carpenter_pro",
        subreddit="Unexpected",
        source_url="https://www.reddit.com/r/Unexpected/comments/test001/",
        plan_mode="template",
        voice_backend="dry_run",
    )

    assert result.audit.passed is True
    assert result.audit.total_score >= 90

    mp4 = Path(result.render.output_mp4)
    assert mp4.exists()
    probe = probe_media(mp4)
    assert probe.width == 1080
    assert probe.height == 1920
    assert probe.has_audio is True
    assert probe.duration_sec >= 15.0

    motion = measure_live_motion_metrics(mp4)
    assert motion["live_motion_pct"] >= 88.0, f"Unexpected video freeze/stutter: {motion}"
    assert motion["max_static_streak_sec"] <= 1.2, f"Unexpected static streak: {motion}"

    # Verify SRT, upload pack, and QA frame contact sheet
    srt_text = Path(result.render.srt_path).read_text(encoding="utf-8")
    assert "-->" in srt_text
    assert "잠깐 스톱" in srt_text

    upload_md = Path(result.render.upload_pack_md).read_text(encoding="utf-8")
    assert "carpenter_pro" in upload_md
    assert "저작권/삭제 문의" in upload_md

    qa_path = Path(result.render.qa_frames_png)
    assert qa_path.exists()
    with Image.open(qa_path) as im:
        assert im.width > 900
        assert im.height > 1000


def test_landscape_clip_with_foreign_subtitle_blur_zone(
    test_cfg: AppConfig,
    landscape_sample_video: Path,
) -> None:
    cand, ep_dir = ingest_local_video(
        video_path=landscape_sample_video,
        cfg=test_cfg,
        title="Hilarious prank caught on CCTV",
        author="cctv_funny",
        subreddit="ContagiousLaughter",
    )
    plan = EpisodePlanner(test_cfg).create_plan(cand, ep_dir, mode="template")
    # Add a foreign subtitle blur zone at bottom of video stage
    plan.blur_zones.append(BlurZone(x=0.1, y=0.82, w=0.8, h=0.14, sigma=16))
    # Keep first 3 beats for fast test coverage of landscape ambient blur + blur_zone + zoom + callout
    plan.beats = plan.beats[:3]
    synthesize_episode_narration(plan, ep_dir, test_cfg, backend_override="dry_run")

    artifacts = ShortsComposer(test_cfg).compose(plan, ep_dir)
    probe = probe_media(artifacts.output_mp4)
    assert probe.width == 1080
    assert probe.height == 1920
    assert probe.has_audio is True
    assert probe.duration_sec > 6.0


def test_dynamic_subtitle_chunks_and_sidechain_bgm(
    test_cfg: AppConfig,
    vertical_sample_video: Path,
) -> None:
    cand, ep_dir = ingest_local_video(
        video_path=vertical_sample_video,
        cfg=test_cfg,
        title="Dog runs in mud then freezes at shower",
        author="pet_owner",
        subreddit="funny",
    )
    plan = EpisodePlanner(test_cfg).create_plan(cand, ep_dir, mode="template")
    plan.beats = plan.beats[:2]
    plan.beats[0].subtitle_chunks = ["흙탕물 보자마자", "미친 듯이 질주ㅋㅋ", "딱 1초 뒤 반전?!"]
    plan.beats[1].subtitle_chunks = ["집에 오자마자", "그대로 석상 모드!!"]
    synthesize_episode_narration(plan, ep_dir, test_cfg, backend_override="dry_run")

    assert test_cfg.render.enable_dynamic_subtitles is True
    assert test_cfg.render.bgm_sidechain_ducking is True
    artifacts = ShortsComposer(test_cfg).compose(plan, ep_dir)
    probe = probe_media(artifacts.output_mp4)
    assert probe.width == 1080
    assert probe.height == 1920
    assert probe.has_audio is True
    srt_text = Path(artifacts.srt_path).read_text(encoding="utf-8")
    assert "흙탕물 보자마자" in srt_text
    assert "딱 1초 뒤 반전?!" in srt_text
    assert "그대로 석상 모드!!" in srt_text
    assert (ep_dir / "render" / "overlays" / "beat_01_c02.png").exists()
    assert (ep_dir / "render" / "overlays" / "beat_02_c01.png").exists()
