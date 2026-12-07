"""Comprehensive tests for the Shorts-V2 Standalone Studio Harness (9 divisions, 3 Jev gates, 5 councils)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from shorts_v2.config import AppConfig
from shorts_v2.harness.jev_client import TypeSafeApiError, TypeSafeJevClient, encode_image_asset
from shorts_v2.harness.jev_gates import HookCandidate, evaluate_hook_gate_1a, evaluate_script_gate_1b
from shorts_v2.harness.registry import COUNCILS, DIVISIONS
from shorts_v2.harness.runner import StudioHarness
from shorts_v2.models import (
    Beat,
    BeatPhase,
    CreditInfo,
    EpisodePlan,
    RenderArtifacts,
    SpeakerRole,
    TopBanner,
    YouTubeMetadata,
)
from shorts_v2.planning.planner import EpisodePlanner
from shorts_v2.sourcing.ingest import ingest_local_video
from shorts_v2.ypp.auditor import YppAuditor


def test_registry_has_9_divisions_20_cells_and_5_councils() -> None:
    assert len(DIVISIONS) == 9
    total_cells = sum(len(d.craft_cells) for d in DIVISIONS)
    assert total_cells == 20
    assert len(COUNCILS) == 5


def test_typesafe_jev_client_fails_loudly_without_key_and_sends_official_image_header(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    no_key_client = TypeSafeJevClient(api_key="")
    with pytest.raises(TypeSafeApiError, match="TYPESAFE_API_KEY"):
        no_key_client.system_one(state="hello", questions={"q": {"type": "noul", "instructions": "Is greeting?"}})

    captured: dict[str, Any] = {}

    def _fake_post(url: str, json: dict[str, Any], headers: dict[str, str], timeout: float):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return httpx.Response(
            200,
            json={
                "model": "jev-1.14.0",
                "answers": {"ok": {"type": "noul", "noul": 0.94}},
                "usage": {"input_tokens": 110, "output_tokens": 10},
            },
        )

    monkeypatch.setattr(httpx, "post", _fake_post)
    img_path = tmp_path / "sheet.png"
    Image.new("RGB", (64, 64), (10, 20, 30)).save(img_path, format="PNG")

    client = TypeSafeJevClient(api_key="ts_live_dummy", model="jev-latest")
    res = client.system_one(
        state={"qa_sheet_image": "{{IMG}}"},
        questions={"ok": {"type": "noul", "instructions": "Clean frame?"}},
        assets={"{{IMG}}": encode_image_asset(img_path)},
    )
    assert captured["url"] == "https://api.typesafe.ai/v1/systemone"
    assert captured["headers"]["Authorization"] == "Bearer ts_live_dummy"
    assert captured["headers"]["TypeSafe-Danger-Zone-Images"] == "true"
    assert captured["json"]["assets"]["{{IMG}}"]["type"] == "image"
    assert captured["json"]["assets"]["{{IMG}}"]["format"] == "png"
    assert res["answers"]["ok"]["noul"] == 0.94


def test_gate_1a_rejects_cliche_dry_hooks_and_passes_punchy_korean_hooks(
    test_cfg: AppConfig,
    vertical_sample_video: Path,
) -> None:
    cand, ep_dir = ingest_local_video(vertical_sample_video, test_cfg, title="Funny twist")
    plan = EpisodePlanner(test_cfg).create_plan(cand, ep_dir, mode="template")

    bad_hooks = [
        HookCandidate(
            id=f"bad_{i}",
            line1="안녕하세요 오늘 영상",
            line2="구독과 좋아요 부탁",
            opening_hook="안녕하세요 오늘은 한 남성이 걸어가는 그냥 웃긴 이 영상은 아주 평범합니다.",
        )
        for i in range(5)
    ]
    bad_rep = evaluate_hook_gate_1a(plan, ep_dir, test_cfg, candidates=bad_hooks, offline_eval=True)
    assert bad_rep.passed_95 is False
    assert bad_rep.watch_verdict_binary == "보기 싫다"
    assert bad_rep.failures

    good_rep = evaluate_hook_gate_1a(plan, ep_dir, test_cfg, candidates=None, offline_eval=True)
    # Remove cached hooks_candidates.json if any and test default 5 punchy hooks
    (ep_dir / "harness" / "hooks_candidates.json").unlink(missing_ok=True)
    good_rep = evaluate_hook_gate_1a(plan, ep_dir, test_cfg, candidates=None, offline_eval=True)
    assert good_rep.passed_95 is True
    assert good_rep.hook_jev_95_score >= 95.0
    assert good_rep.watch_verdict_binary == "보고 싶다"
    assert (ep_dir / "jev_audit" / "hook_gate_latest.md").exists()


def test_gate_1b_rejects_dry_translation_and_emits_rewrite_priorities(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    dry_plan = EpisodePlan(
        episode_id="dry-ep",
        source_video_path="/tmp/x.mp4",
        source_duration_sec=15.0,
        top_banner=TopBanner(line1="안녕하세요", line2="그냥 웃긴 영상"),
        beats=[
            Beat(
                index=1,
                phase=BeatPhase.HOOK,
                role=SpeakerRole.NARRATOR,
                source_start=0.0,
                source_end=15.0,
                narration_text="안녕하세요 이 영상은 한 남성이 문을 여는 장면입니다.",
                subtitle_text="문 열음",
            )
        ],
        credit=CreditInfo(),
        youtube=YouTubeMetadata(title="영상", description="설명"),
    )
    rep = evaluate_script_gate_1b(dry_plan, tmp_path, test_cfg, offline_eval=True)
    assert rep.passed_95 is False
    assert rep.watch_verdict_binary == "보기 싫다"
    assert len(rep.rewrite_priorities) > 0


def test_council_governance_enforces_distinct_qa_sha256_monotonic_and_strict_jev(
    test_cfg: AppConfig,
    vertical_sample_video: Path,
) -> None:
    cand, ep_dir = ingest_local_video(
        video_path=vertical_sample_video,
        cfg=test_cfg,
        title="Rookie outsmarts veteran crew",
        author="carpenter_dan",
        subreddit="Unexpected",
    )
    harness = StudioHarness(test_cfg)
    harness.init_episode(ep_dir, episode_id=cand.id)
    harness.signoff_division(ep_dir, "01_sourcing_radar", agent_id="scout_01")

    plan = EpisodePlanner(test_cfg).create_plan(cand, ep_dir, mode="template")
    harness.signoff_division(ep_dir, "02_beat_forensics", agent_id="forensics_01")

    hook_rep = harness.run_hook_gate(ep_dir, offline_eval=True, agent_id="hook_01")
    assert hook_rep.passed_95 is True

    script_rep = harness.run_script_gate(ep_dir, offline_eval=True, agent_id="script_01")
    assert script_rep.passed_95 is True

    ypp_rep = YppAuditor(test_cfg).audit(plan, output_dir=ep_dir)
    assert ypp_rep.passed is True
    harness.signoff_division(ep_dir, "05_ypp_compliance", agent_id="ypp_01")

    # Lightweight fake voice + rendered artifacts to test governance invariants rapidly
    (ep_dir / "voice_manifest.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
    harness.signoff_division(ep_dir, "06_voxcpm2_voice", agent_id="voice_01")

    # Create valid 1080x1920 14s MP4 + QA PNG + SRT + upload pack
    from shorts_v2.utils.media import run_ffmpeg

    final_mp4 = ep_dir / f"{cand.id}_short.mp4"
    run_ffmpeg(
        [
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=360x640:rate=30:duration=14",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=48000:duration=14",
            "-vf",
            "scale=1080:1920:flags=fast_bilinear",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(final_mp4),
        ]
    )
    qa_png = ep_dir / "qa_frames.png"
    Image.new("RGB", (1128, 1320), (20, 24, 30)).save(qa_png, format="PNG")
    srt_path = ep_dir / "subtitles.srt"
    srt_path.write_text("1\n00:00:00,000 --> 00:00:03,000\n테스트\n", encoding="utf-8")
    upload_md = ep_dir / "upload_pack.md"
    upload_md.write_text("# Upload Pack\n", encoding="utf-8")

    rm = RenderArtifacts(
        episode_id=cand.id,
        output_mp4=str(final_mp4.resolve()),
        srt_path=str(srt_path.resolve()),
        upload_pack_md=str(upload_md.resolve()),
        qa_frames_png=str(qa_png.resolve()),
        duration_sec=14.0,
        width=1080,
        height=1920,
        fps=30.0,
        file_size_bytes=final_mp4.stat().st_size,
    )
    (ep_dir / "render_manifest.json").write_text(rm.model_dump_json(indent=2), encoding="utf-8")
    harness.signoff_division(ep_dir, "07_visual_direction", agent_id="render_01")

    video_rep = harness.run_video_gate(ep_dir, offline_eval=True)
    assert video_rep.passed_95 is True

    # 1) Governance MUST REJECT reusing script/render agent_id for 08_independent_qa!
    with pytest.raises(RuntimeError, match="independent"):
        harness.record_independent_watch_qa(ep_dir, qa_agent_id="render_01")

    # 2) Valid independent QA agent passes on moving video
    qa_rep = harness.record_independent_watch_qa(ep_dir, qa_agent_id="independent_qa_99")
    assert qa_rep.verdict == "PASS"
    assert qa_rep.checklist["smooth_live_motion"] is True
    assert qa_rep.live_motion_pct >= 90.0

    harness.publish_drive(ep_dir, dry_run=True, release_agent_id="release_01")

    # 3) Full governance audit PASSES (9/9 divisions, 5/5 councils)
    audit_ok = harness.audit_councils(ep_dir, strict_jev=False)
    assert audit_ok.ship_ready is True
    assert audit_ok.divisions_completed == 9
    assert audit_ok.councils_approved == 5

    # 4) --strict-jev MUST BLOCK when gates ran in heuristic_dry_run mode!
    audit_strict = harness.audit_councils(ep_dir, strict_jev=True)
    assert audit_strict.ship_ready is False

    # 5) Tampering final MP4 after QA MUST BREAK SHA-256 + monotonic audit!
    with final_mp4.open("ab") as fh:
        fh.write(b"\x00tamper")
    future_ts = final_mp4.stat().st_mtime + 120.0
    os.utime(final_mp4, (future_ts, future_ts))

    audit_tampered = harness.audit_councils(ep_dir, strict_jev=False)
    assert audit_tampered.ship_ready is False
    qa_finding = next(f for f in audit_tampered.findings if f.scope == "gate:independent_qa_integrity")
    assert qa_finding.passed is False


def test_independent_qa_rejects_stuttering_frozen_video(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    """Anti-stutter QA gate MUST FAIL a frozen/static video automatically."""
    from shorts_v2.utils.media import run_ffmpeg

    ep_dir = tmp_path / "frozen_ep"
    ep_dir.mkdir(parents=True, exist_ok=True)
    frozen_mp4 = ep_dir / "frozen_ep_short.mp4"
    run_ffmpeg(
        [
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=navy:s=1080x1920:r=30:d=14",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=48000:duration=14",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(frozen_mp4),
        ]
    )
    qa_png = ep_dir / "qa_frames.png"
    Image.new("RGB", (360, 640), (20, 24, 30)).save(qa_png, format="PNG")
    rm = RenderArtifacts(
        episode_id="frozen_ep",
        output_mp4=str(frozen_mp4.resolve()),
        srt_path=str((ep_dir / "subtitles.srt").resolve()),
        upload_pack_md=str((ep_dir / "upload_pack.md").resolve()),
        qa_frames_png=str(qa_png.resolve()),
        duration_sec=14.0,
        width=1080,
        height=1920,
        fps=30.0,
        file_size_bytes=frozen_mp4.stat().st_size,
    )
    (ep_dir / "render_manifest.json").write_text(rm.model_dump_json(indent=2), encoding="utf-8")

    harness = StudioHarness(test_cfg)
    harness.init_episode(ep_dir, episode_id="frozen_ep")
    qa_rep = harness.record_independent_watch_qa(ep_dir, qa_agent_id="independent_qa_freeze_check")
    assert qa_rep.verdict == "FAIL"
    assert qa_rep.checklist["smooth_live_motion"] is False
    assert qa_rep.live_motion_pct < 20.0
    assert qa_rep.max_static_streak_sec >= 10.0


def test_gate_1b_and_korean_lint_reject_english_meme_calques_and_tts_slang(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    """Anti-calque linter & Gate 1B MUST reject literal English-meme translations ('가로 물/세로 물') while allowing natural Korean."""
    from shorts_v2.harness.korean_lint import lint_korean_script, lint_korean_text

    # 1) No false positives on Korean verbs ending in '그는' (잠그는 / 담그는) or natural localized copy
    assert lint_korean_text("욕실 문을 잠그는 순간 강아지가 발을 흙탕물에 담그는 표정으로 돌변합니다!").passed is True
    assert lint_korean_text("흙탕물 천국 vs 샤워기 지옥").passed is True

    # 2) Catch literal calques, translationese pronouns, untranslated English, and TTS chat slang
    calque_plan = EpisodePlan(
        episode_id="calque-ep",
        source_video_path="/tmp/x.mp4",
        source_duration_sec=17.4,
        top_banner=TopBanner(line1="흙탕물엔 환장하던 강아지", line2="샤워실 넣자마자 돌변한 표정"),
        beats=[
            Beat(
                index=1,
                phase=BeatPhase.HOOK,
                role=SpeakerRole.NARRATOR,
                source_start=0.0,
                source_end=6.0,
                narration_text="강물에 뛰어들더니 욕실 문 앞에서는 바로 석상이 돼버리죠!",
                subtitle_text="욕실 앞 오자마자 석상 모드?!",
            ),
            Beat(
                index=2,
                phase=BeatPhase.REACTION,
                role=SpeakerRole.DIALOGUE,
                source_start=6.0,
                source_end=12.0,
                narration_text="해외에선 가로 물은 천국인데 세로 물은 지옥이냐며 난리 났네요ㅋㅋ",
                subtitle_text="가로 물 천국 vs 세로 물 지옥",
            ),
            Beat(
                index=3,
                phase=BeatPhase.TAKEAWAY,
                role=SpeakerRole.CTA,
                source_start=12.0,
                source_end=17.4,
                narration_text="당신은 My dog in vertical water 장면을 어떻게 보셨나요?",
                subtitle_text="여러분 댕댕이도 이러나요?",
            ),
        ],
        credit=CreditInfo(),
        youtube=YouTubeMetadata(title="강아지 반전", description="설명"),
    )

    lint_rep = lint_korean_script(calque_plan)
    assert lint_rep.passed is False
    matched_texts = [it.matched_text for it in lint_rep.issues]
    assert any("가로 물" in m for m in matched_texts)
    assert any("세로 물" in m for m in matched_texts)
    assert any("ㅋㅋ" in m for m in matched_texts)
    assert any("당신은" in m for m in matched_texts)
    assert any("My dog in vertical water" in m for m in matched_texts)

    gate_rep = evaluate_script_gate_1b(calque_plan, tmp_path, test_cfg, offline_eval=True)
    assert gate_rep.passed_95 is False
    assert gate_rep.watch_verdict_binary == "보기 싫다"
    assert len(gate_rep.localization_lint_issues) >= 5
    assert gate_rep.rewrite_priorities[0]["question_id"].startswith("korean_lint:")


def test_council_blocks_dry_run_voice_and_late_calque_edit(
    test_cfg: AppConfig,
    vertical_sample_video: Path,
) -> None:
    """Council MUST block dry_run voice when require_real_voice=True, and catch calques injected directly into episode.json."""
    from shorts_v2.utils.media import run_ffmpeg

    cand, ep_dir = ingest_local_video(
        video_path=vertical_sample_video,
        cfg=test_cfg,
        title="Dog water twist",
        author="dog_owner",
        subreddit="funny",
    )
    harness = StudioHarness(test_cfg)
    harness.init_episode(ep_dir, episode_id=cand.id)
    harness.signoff_division(ep_dir, "01_sourcing_radar", agent_id="scout_01")

    plan = EpisodePlanner(test_cfg).create_plan(cand, ep_dir, mode="template")
    harness.signoff_division(ep_dir, "02_beat_forensics", agent_id="forensics_01")
    assert harness.run_hook_gate(ep_dir, offline_eval=True, agent_id="hook_01").passed_95 is True
    assert harness.run_script_gate(ep_dir, offline_eval=True, agent_id="script_01").passed_95 is True
    assert YppAuditor(test_cfg).audit(plan, output_dir=ep_dir).passed is True
    harness.signoff_division(ep_dir, "05_ypp_compliance", agent_id="ypp_01")

    # Start with dry_run voice manifest
    (ep_dir / "voice_manifest.json").write_text(
        json.dumps({"backend": "dry_run", "total_narration_sec": 20.0}),
        encoding="utf-8",
    )
    harness.signoff_division(ep_dir, "06_voxcpm2_voice", agent_id="voice_01")

    final_mp4 = ep_dir / f"{cand.id}_short.mp4"
    run_ffmpeg(
        [
            "-y",
            "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=14",
            "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=14",
            "-vf", "scale=1080:1920:flags=fast_bilinear",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(final_mp4),
        ]
    )
    qa_png = ep_dir / "qa_frames.png"
    Image.new("RGB", (1128, 1320), (20, 24, 30)).save(qa_png, format="PNG")
    srt_path = ep_dir / "subtitles.srt"
    srt_path.write_text("1\n00:00:00,000 --> 00:00:03,000\n테스트\n", encoding="utf-8")
    upload_md = ep_dir / "upload_pack.md"
    upload_md.write_text("# Upload Pack\n", encoding="utf-8")
    rm = RenderArtifacts(
        episode_id=cand.id,
        output_mp4=str(final_mp4.resolve()),
        srt_path=str(srt_path.resolve()),
        upload_pack_md=str(upload_md.resolve()),
        qa_frames_png=str(qa_png.resolve()),
        duration_sec=14.0,
        width=1080,
        height=1920,
        fps=30.0,
        file_size_bytes=final_mp4.stat().st_size,
    )
    (ep_dir / "render_manifest.json").write_text(rm.model_dump_json(indent=2), encoding="utf-8")
    harness.signoff_division(ep_dir, "07_visual_direction", agent_id="render_01")
    assert harness.run_video_gate(ep_dir, offline_eval=True).passed_95 is True
    assert harness.record_independent_watch_qa(ep_dir, qa_agent_id="independent_qa_77").verdict == "PASS"
    harness.publish_drive(ep_dir, dry_run=True, release_agent_id="release_01")

    # 1) require_real_voice=True MUST BLOCK dry_run audio
    blocked = harness.audit_councils(ep_dir, strict_jev=False, require_real_voice=True)
    assert blocked.ship_ready is False
    voice_f = next(f for f in blocked.findings if f.scope == "gate:real_voice_cloning")
    assert voice_f.passed is False

    # 2) Switching voice_manifest to voxcpm2_local PASSES require_real_voice=True
    (ep_dir / "voice_manifest.json").write_text(
        json.dumps({"backend": "voxcpm2_local", "total_narration_sec": 24.5}),
        encoding="utf-8",
    )
    passed = harness.audit_councils(ep_dir, strict_jev=False, require_real_voice=True)
    assert passed.ship_ready is True

    # 3) Late manual injection of English-meme calque into episode.json MUST BLOCK council!
    plan_live = EpisodePlan.model_validate_json((ep_dir / "episode.json").read_text(encoding="utf-8"))
    plan_live.beats[-1].subtitle_text = "가로 물 천국 vs 세로 물 지옥"
    (ep_dir / "episode.json").write_text(plan_live.model_dump_json(indent=2), encoding="utf-8")

    calque_blocked = harness.audit_councils(ep_dir, strict_jev=False, require_real_voice=True)
    assert calque_blocked.ship_ready is False
    lint_f = next(f for f in calque_blocked.findings if f.scope == "gate:korean_localization_lint")
    assert lint_f.passed is False


def test_5stage_23_scorer_full_verdict_and_iteration_ledger(
    test_cfg: AppConfig,
    vertical_sample_video: Path,
) -> None:
    """All 5 Jev stages (23 diverse scorers) must execute, write iteration_log.json, increment rounds, and emit holistic '보고 싶다' verdict."""
    from shorts_v2.utils.media import run_ffmpeg

    cand, ep_dir = ingest_local_video(
        video_path=vertical_sample_video,
        cfg=test_cfg,
        title="Rookie outsmarts veteran crew with insane twist",
        author="clip_creator",
        subreddit="Unexpected",
    )
    plan = EpisodePlanner(test_cfg).create_plan(cand, ep_dir, mode="template")
    harness = StudioHarness(test_cfg)
    harness.init_episode(ep_dir, episode_id=cand.id)

    # Real 48kHz VoxCPM2 voice manifest (brisk 4.2s beats)
    segs = [
        {
            "beat_index": b.index,
            "wav_path": str(ep_dir / f"beat_{b.index:02d}.wav"),
            "duration_sec": 4.2,
            "text": b.narration_text,
            "style_prompt": "energetic humorous Korean narration",
        }
        for b in plan.beats
    ]
    (ep_dir / "voice_manifest.json").write_text(
        json.dumps(
            {
                "backend": "voxcpm2_local",
                "profile_name": "hifi",
                "cloning_mode": "hifi_combined",
                "sample_rate": 48000,
                "total_narration_sec": round(4.2 * len(segs), 2),
                "segments": segs,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    final_mp4 = ep_dir / f"{cand.id}_short.mp4"
    run_ffmpeg(
        [
            "-y",
            "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=14",
            "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=14",
            "-vf", "scale=1080:1920:flags=fast_bilinear",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(final_mp4),
        ]
    )
    qa_png = ep_dir / "qa_frames.png"
    Image.new("RGB", (1128, 1320), (20, 24, 30)).save(qa_png, format="PNG")
    rm = RenderArtifacts(
        episode_id=cand.id,
        output_mp4=str(final_mp4.resolve()),
        srt_path=str((ep_dir / "subtitles.srt").resolve()),
        upload_pack_md=str((ep_dir / "upload_pack.md").resolve()),
        qa_frames_png=str(qa_png.resolve()),
        duration_sec=14.0,
        width=1080,
        height=1920,
        fps=30.0,
        file_size_bytes=final_mp4.stat().st_size,
    )
    (ep_dir / "render_manifest.json").write_text(rm.model_dump_json(indent=2), encoding="utf-8")

    verdict = harness.run_all_jev_gates(ep_dir, offline_eval=True)
    assert verdict.stages_evaluated == 5
    assert verdict.stages_passed_95 == 5
    assert verdict.total_scorers_evaluated == 23
    assert verdict.all_passed_95 is True
    assert verdict.final_watch_verdict == "보고 싶다"
    assert (ep_dir / "keyframes" / "keyframes_sheet.jpg").exists()
    assert (ep_dir / "jev_audit" / "full_5stage_verdict.md").exists()

    # Running Gate 1B a second time must increment round_number -> 2 in iteration_log.json
    round2 = harness.run_script_gate(ep_dir, offline_eval=True)
    assert round2.round_number == 2
    assert len(round2.scorer_scores) == 6
    assert "cultural_trend_resonance_scorer" in round2.scorer_scores

    log_entries = json.loads((ep_dir / "jev_audit" / "iteration_log.json").read_text(encoding="utf-8"))
    assert len(log_entries) == 6
    assert sum(1 for e in log_entries if e["gate"] == "gate_1b_script") == 2


def test_gate_1c_voice_rejects_dry_run_or_dragging_beat_and_passes_real_voxcpm2(
    test_cfg: AppConfig,
    vertical_sample_video: Path,
) -> None:
    """Gate 1C must reject dry_run audio, dragging >7.2s beats, or TTS slang and pass brisk 48kHz VoxCPM2."""
    cand, ep_dir = ingest_local_video(vertical_sample_video, test_cfg, title="Voice pacing test")
    plan = EpisodePlanner(test_cfg).create_plan(cand, ep_dir, mode="template")
    harness = StudioHarness(test_cfg)
    harness.init_episode(ep_dir, episode_id=cand.id)

    # 1) dry_run + dragging beat + TTS slang -> REJECT & '보기 싫다'
    (ep_dir / "voice_manifest.json").write_text(
        json.dumps(
            {
                "backend": "dry_run",
                "sample_rate": 48000,
                "total_narration_sec": 26.0,
                "segments": [
                    {"beat_index": 1, "duration_sec": 8.4, "text": "너무 웃겨요 ㅋㅋ"},
                    {"beat_index": 2, "duration_sec": 5.0, "text": "두 번째 대사입니다."},
                    {"beat_index": 3, "duration_sec": 5.0, "text": "세 번째 대사입니다."},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    bad = harness.run_voice_gate(ep_dir, offline_eval=True)
    assert bad.passed_95 is False
    assert bad.watch_verdict_binary == "보기 싫다"
    assert len(bad.scorer_scores) == 4
    assert any("실음성" in f for f in bad.failures)
    assert any("너무 김" in f for f in bad.failures)

    # 2) Clean brisk voxcpm2_local -> PASS 95+ & '보고 싶다'
    (ep_dir / "voice_manifest.json").write_text(
        json.dumps(
            {
                "backend": "voxcpm2_local",
                "sample_rate": 48000,
                "total_narration_sec": round(4.1 * len(plan.beats), 2),
                "segments": [
                    {"beat_index": b.index, "duration_sec": 4.1, "text": b.narration_text}
                    for b in plan.beats
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    good = harness.run_voice_gate(ep_dir, offline_eval=True)
    assert good.passed_95 is True
    assert good.voice_jev_95_score >= 95.0
    assert good.watch_verdict_binary == "보고 싶다"
    assert good.round_number == 2


def test_gate_2_video_rejects_frozen_mp4_as_want_to_watch_false(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    """Gate 2 must fail frozen/static MP4s (<85% live motion) with '보기 싫다'."""
    from shorts_v2.harness.jev_gates import evaluate_video_gate_2
    from shorts_v2.models import EffectType, VisualEffect
    from shorts_v2.utils.media import run_ffmpeg

    ep_dir = tmp_path / "gate2_frozen"
    ep_dir.mkdir(parents=True, exist_ok=True)
    frozen_mp4 = ep_dir / "frozen.mp4"
    run_ffmpeg(
        [
            "-y",
            "-f", "lavfi", "-i", "color=c=navy:s=1080x1920:r=30:d=12",
            "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=12",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(frozen_mp4),
        ]
    )
    qa_png = ep_dir / "qa_frames.png"
    Image.new("RGB", (1128, 1320), (20, 24, 30)).save(qa_png, format="PNG")
    plan = EpisodePlan(
        episode_id="gate2_frozen",
        source_video_path=str(frozen_mp4),
        source_duration_sec=12.0,
        top_banner=TopBanner(line1="자신감 넘치던 형", line2="3초 만에 멘탈 붕괴"),
        beats=[
            Beat(
                index=i,
                phase=BeatPhase.HOOK if i == 1 else BeatPhase.CLIMAX,
                role=SpeakerRole.NARRATOR,
                source_start=0.0,
                source_end=3.0,
                narration_text="테스트 내레이션입니다!",
                subtitle_text="테스트 자막!",
                effects=[VisualEffect(type=EffectType.FREEZE_FRAME)] if i == 2 else [],
            )
            for i in range(1, 5)
        ],
        credit=CreditInfo(display_text="Source: Reddit / u/test"),
        youtube=YouTubeMetadata(title="테스트", description="설명"),
    )
    rep = evaluate_video_gate_2(plan, ep_dir, qa_png, frozen_mp4, cfg=test_cfg, offline_eval=True)
    assert rep.passed_95 is False
    assert rep.watch_verdict_binary == "보기 싫다"
    assert rep.live_motion_pct < 20.0
    assert len(rep.scorer_scores) == 5


def test_bilingual_japanese_5stage_gates_and_cliche_rejection(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    """Japanese comedy Short passes bilingual Gate 1A/1B/1C cleanly, while Japanese clichés/TTS slang are blocked."""
    from shorts_v2.harness.jev_gates import evaluate_voice_gate_1c
    from shorts_v2.models import EffectType, VisualEffect

    test_cfg.planning.default_language = "ja"
    ep_dir = tmp_path / "jp_ep"
    ep_dir.mkdir(parents=True, exist_ok=True)

    jp_plan = EpisodePlan(
        episode_id="jp_ep01",
        source_video_path="/tmp/jp.mp4",
        source_duration_sec=12.0,
        concept_summary="仮設トイレを運ぶトラックが低い橋に激突して無料逆洗車になる爆笑オチ",
        original_angle="日本の現場あるあると有給確定ツッコミで再構成したバラエティ解説",
        top_banner=TopBanner(line1="仮設トイレ運んだトラック", line2="低い橋で無料の逆洗車確定"),
        beats=[
            Beat(
                index=1,
                phase=BeatPhase.HOOK,
                role=SpeakerRole.NARRATOR,
                source_start=0.0,
                source_end=2.5,
                narration_text="ちょっと待って、あのトラック、かせつトイレを積んだまま低い橋に突っ込む気ですか！？",
                subtitle_text="ちょっと待って、その高さ絶対ヤバい！",
                effects=[VisualEffect(type=EffectType.CALLOUT_ARROW, label="高さアウト！")],
            ),
            Beat(
                index=2,
                phase=BeatPhase.BUILDUP,
                role=SpeakerRole.INNER_THOUGHT,
                source_start=2.5,
                source_end=5.0,
                narration_text="「まあギリいけるっしょ！」って自信満々でアクセル踏んだ瞬間、悲劇が始まります。",
                subtitle_text="（まあギリいけるっしょ！）",
                effects=[VisualEffect(type=EffectType.CALLOUT_CIRCLE, label="ここ注目！")],
            ),
            Beat(
                index=3,
                phase=BeatPhase.CLIMAX,
                role=SpeakerRole.PUNCHLINE,
                source_start=5.0,
                source_end=8.0,
                narration_text="ガツン！一撃でトイレが吹き飛んで、うしろの車にどろみずシャワー直撃！これはガチで絶望確定です！",
                subtitle_text="秒で無料の逆洗車確定www",
                effects=[VisualEffect(type=EffectType.FREEZE_FRAME, label="瞬間スロー再生！")],
            ),
            Beat(
                index=4,
                phase=BeatPhase.TAKEAWAY,
                role=SpeakerRole.CTA,
                source_start=8.0,
                source_end=12.0,
                narration_text="きょうの現場は強制有給確定ですね！みんなならこの状況どうする？コメントで教えてね！",
                subtitle_text="みんなならどうする？コメント欄へ！",
                effects=[VisualEffect(type=EffectType.REACTION_BADGE, label="有給確定")],
            ),
        ],
        credit=CreditInfo(display_text="出典: Reddit / u/jp_test"),
        youtube=YouTubeMetadata(title="仮設トイレ運んでたら低い橋で強制有給確定", description="海外バズ動画"),
    )

    hook_rep = evaluate_hook_gate_1a(jp_plan, ep_dir, test_cfg, offline_eval=True)
    assert hook_rep.target_language == "ja"
    assert hook_rep.passed_95 is True
    assert hook_rep.watch_verdict_binary == "보고 싶다"
    assert len(hook_rep.scorer_scores) == 4

    script_rep = evaluate_script_gate_1b(jp_plan, ep_dir, test_cfg, offline_eval=True)
    assert script_rep.target_language == "ja"
    assert script_rep.passed_95 is True
    assert script_rep.watch_verdict_binary == "보고 싶다"
    assert len(script_rep.scorer_scores) == 6
    assert len(script_rep.localization_lint_issues) == 0

    # Voice Gate 1C passes on clean Japanese VoxCPM2 manifest
    (ep_dir / "voice_manifest.json").write_text(
        json.dumps(
            {
                "backend": "voxcpm2_local",
                "sample_rate": 48000,
                "total_narration_sec": 17.6,
                "segments": [
                    {"beat_index": b.index, "duration_sec": 4.4, "text": b.narration_text}
                    for b in jp_plan.beats
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    voice_rep = evaluate_voice_gate_1c(jp_plan, ep_dir, test_cfg, offline_eval=True)
    assert voice_rep.passed_95 is True
    assert voice_rep.watch_verdict_binary == "보고 싶다"

    # Cliché Japanese intro + raw 'www' in TTS narration MUST be rejected
    bad_jp = jp_plan.model_copy(deep=True)
    bad_jp.beats[0].narration_text = "こんにちは！チャンネル登録お願いします！すごく笑えるwww"
    bad_rep = evaluate_script_gate_1b(bad_jp, ep_dir, test_cfg, offline_eval=True)
    assert bad_rep.passed_95 is False
    assert bad_rep.watch_verdict_binary == "보기 싫다"
    assert len(bad_rep.localization_lint_issues) >= 3


def test_japanese_native_3surface_qa_firewall_and_council_enforcement(
    test_cfg: AppConfig,
    tmp_path: Path,
) -> None:
    """3-surface Japanese Native QA passes clean native JP and blocks Hangul leaks, KR calques, TTS counter traps, single-w TTS, awkward line wraps, and Council without jp-qa."""
    from PIL import Image

    from shorts_v2.harness.council import CouncilAuditor
    from shorts_v2.harness.japanese_qa import evaluate_japanese_native_qa
    from shorts_v2.harness.korean_lint import lint_japanese_text, lint_script_localization
    from shorts_v2.models import EffectType, VisualEffect

    test_cfg.planning.default_language = "ja"
    ep_dir = tmp_path / "jp_qa_ep"
    ep_dir.mkdir(parents=True, exist_ok=True)
    qa_png = ep_dir / "qa_frames.png"
    Image.new("RGB", (1128, 1320), (13, 17, 32)).save(qa_png, format="PNG")

    clean_jp = EpisodePlan(
        episode_id="jp_qa_clean",
        source_video_path="/tmp/jp.mp4",
        source_duration_sec=14.0,
        concept_summary="飲食バイトがハンバーガー五つをまとめて運ぼうとしてゴミ箱に落とす爆笑ハプニング",
        original_angle="日本の飲食バイト・退職代行ツッコミで再構成したバラエティ解説",
        top_banner=TopBanner(line1="ドヤ顔で神業5皿運び", line2="1秒後に絶望顔で固まった理由"),
        beats=[
            Beat(
                index=1,
                phase=BeatPhase.HOOK,
                role=SpeakerRole.NARRATOR,
                source_start=0.0,
                source_end=3.5,
                narration_text="これ一気に行けるっしょってドヤ顔でハンバーガーを五つ持ち上げた瞬間、トレーの真下を見てください！",
                subtitle_text="ドヤ顔で神業5皿運び！\nでもトレーの真下ヤバい！",
                effects=[VisualEffect(type=EffectType.REACTION_BADGE, label="真下ゴミ箱!!")],
            ),
            Beat(
                index=2,
                phase=BeatPhase.CLIMAX,
                role=SpeakerRole.PUNCHLINE,
                source_start=3.5,
                source_end=7.5,
                narration_text="よりによってフタが開いたゴミ箱の上で持ち上げた瞬間、ハンバーガーが全部ドボンと全滅！",
                subtitle_text="開いたゴミ箱の上で\n5皿ぜんぶ直行ダイブ!!",
                effects=[VisualEffect(type=EffectType.REACTION_BADGE, label="5皿全滅!!")],
            ),
            Beat(
                index=3,
                phase=BeatPhase.REACTION,
                role=SpeakerRole.INNER_THOUGHT,
                source_start=7.5,
                source_end=11.0,
                narration_text="トレーまで吸い込まれて、ゴミ箱をじっと見つめたまま完全に魂が抜けちゃいました！",
                subtitle_text="「店長ごめん…今日の時給から\n引いといてください…」",
                effects=[VisualEffect(type=EffectType.FREEZE_FRAME, label="拡大スロー再生")],
            ),
            Beat(
                index=4,
                phase=BeatPhase.TAKEAWAY,
                role=SpeakerRole.CTA,
                source_start=11.0,
                source_end=14.0,
                narration_text="これバイト経験者なら胃が痛いですよね！みんなならこのまま辞める？作り直す？コメントで教えて！",
                subtitle_text="このままバックレる？\n泣きながら作り直す？",
                effects=[],
            ),
        ],
        credit=CreditInfo(display_text="出典：海外SNS"),
        youtube=YouTubeMetadata(
            title="ドヤ顔で神業5皿運びした飲食バイトww 1秒後に絶望顔で固まった理由 #shorts",
            description="ハニージャム爆笑オリジナルの日本語ツッコミ解説ショートです。",
            pinned_comment="みんなならこの瞬間どうする？コメントで教えて！",
        ),
    )

    # 1) Clean native JP passes deterministic lint & 3-surface per-line jp-qa
    assert lint_script_localization(clean_jp, language="ja").passed is True
    ok_rep = evaluate_japanese_native_qa(
        clean_jp, ep_dir, cfg=test_cfg, offline_eval=True, verify_audio_asr=False
    )
    assert ok_rep.passed_95 is True
    assert ok_rep.jp_native_qa_95_score >= 95.0
    assert len(ok_rep.deterministic_lint_issues) == 0
    assert len(ok_rep.line_audits) >= 10
    assert len(ok_rep.flagged_lines) == 0
    assert (ep_dir / "jev_audit" / "jp_native_qa_latest.md").exists()
    md_text = (ep_dir / "jev_audit" / "jp_native_qa_latest.md").read_text(encoding="utf-8")
    assert "일본어판 3중 원어민 검수 리포트" in md_text
    assert "전체 일본어 문장별 원어민 정밀 검수표" in md_text

    # 2) Deterministic firewall catches Hangul leaks, KR calques, single-'w' TTS, irregular counter traps, and bad wraps
    assert any(i.category == "hangul_leak" for i in lint_japanese_text("出典：해외 커뮤니티", "credit").issues)
    assert any(i.category == "translationese" for i in lint_japanese_text("強制年次で魂が家出した", "beat_01").issues)
    assert any(
        i.category == "tts_artifact"
        for i in lint_japanese_text("これマジでヤバいw", "beat_01.narration", check_tts_artifacts=True).issues
    )
    assert any(
        i.category == "tts_counter_trap"
        for i in lint_japanese_text("ハンバーガー5皿と2往復で詰んだ", "beat_01.narration", check_tts_artifacts=True).issues
    )
    assert any(
        i.category == "awkward_line_wrap"
        for i in lint_japanese_text("トレーを持ち上げた瞬間\n！大惨事", "beat_01.subtitle", check_line_breaks=True).issues
    )

    # 3) Plan with Hangul credit leak + TTS 5皿 trap MUST fail evaluate_japanese_native_qa and pinpoint flagged lines
    bad_jp = clean_jp.model_copy(deep=True)
    bad_jp.credit.display_text = "출처: 해외 커뮤니티"
    bad_jp.beats[0].narration_text = "ハンバーガー5皿を持ち上げてヤバいw"
    bad_rep = evaluate_japanese_native_qa(
        bad_jp, ep_dir, cfg=test_cfg, offline_eval=True, verify_audio_asr=False
    )
    assert bad_rep.passed_95 is False
    assert "수정 필요" in bad_rep.verdict
    assert len(bad_rep.deterministic_lint_issues) >= 3
    assert len(bad_rep.flagged_lines) >= 2
    assert any(fl.key == "credit" for fl in bad_rep.flagged_lines)
    assert any(fl.key == "b1_narr" for fl in bad_rep.flagged_lines)

    # 4) CouncilAuditor under strict_jev MUST block a Japanese episode missing jp_native_qa_latest.json
    ep_missing = tmp_path / "jp_missing_qa"
    ep_missing.mkdir(parents=True, exist_ok=True)
    (ep_missing / "episode.json").write_text(clean_jp.model_dump_json(indent=2), encoding="utf-8")
    c_rep = CouncilAuditor(test_cfg).audit(ep_missing, strict_jev=True)
    assert c_rep.ship_ready is False
    assert any(f.scope == "gate:jp_native_qa" and not f.passed for f in c_rep.findings)



