"""Unit tests for autonomous KR+JP production factory, buffer guard, Gemini routing, and headless Drive publish."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from shorts_v2.automation.factory import compute_buffer_days_remaining, run_auto_produce
from shorts_v2.config import load_config
from shorts_v2.harness.publish import publish_episode_to_gdrive
from shorts_v2.models import RenderArtifacts
from shorts_v2.planning.planner import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    GEMINI_OPENAI_BASE_URL,
    OPENROUTER_OPENAI_BASE_URL,
    EpisodePlanner,
    _extract_json_block,
    is_local_ollama_url,
    resolve_llm_connection,
)
from shorts_v2.youtube.drive_api import GoogleDriveApiClient
from shorts_v2.youtube.ledger import YouTubeUploadLedger, YouTubeUploadRecord


def test_buffer_days_remaining_and_skip_when_full(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc)  # 09:00 KST
    ledger = YouTubeUploadLedger(
        records=[
            YouTubeUploadRecord(
                episode_id="ep24_cat_kibble",
                channel="kr",
                mp4_sha256="a",
                youtube_video_id="v1",
                youtube_url="https://youtube.com/shorts/v1",
                title="kr",
                privacy_status="private",
                publish_at="2026-12-27T07:30:00+09:00",  # ~6 days ahead
            ),
            YouTubeUploadRecord(
                episode_id="ep24_jp_cat_kibble",
                channel="jp",
                mp4_sha256="b",
                youtube_video_id="v2",
                youtube_url="https://youtube.com/shorts/v2",
                title="jp",
                privacy_status="private",
                publish_at="2026-12-28T19:00:00+09:00",  # ~7.5 days ahead
            ),
        ]
    )
    buf = compute_buffer_days_remaining(ledger, now_utc=now)
    assert buf["kr_days"] >= 5.5
    assert buf["jp_days"] >= 7.0
    assert buf["min_days"] == buf["kr_days"]

    with patch("shorts_v2.automation.factory.pull_ledger_from_drive", return_value=ledger):
        res = run_auto_produce(count=1, max_buffer_days=5.0, dry_run=True)
    assert len(res) == 1
    assert res[0].status == "skipped_buffer_full"


def test_resolve_llm_connection_local_ollama_and_cloud_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config()
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    # Local Ollama works with zero API key AND never gets hijacked by an AQ. key
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("LLM_BASE_URL", DEFAULT_OLLAMA_BASE_URL)
    key_ol, base_ol, model_ol = resolve_llm_connection(cfg)
    assert key_ol == "ollama"
    assert base_ol == DEFAULT_OLLAMA_BASE_URL
    assert model_ol == DEFAULT_OLLAMA_MODEL
    assert is_local_ollama_url(base_ol)

    monkeypatch.setenv("LLM_API_KEY", "AQ.OldBlockedKey")
    monkeypatch.setenv("LLM_MODEL", "gemma4:e4b")
    key_ol2, base_ol2, model_ol2 = resolve_llm_connection(cfg)
    assert base_ol2 == DEFAULT_OLLAMA_BASE_URL
    assert model_ol2 == "gemma4:e4b"

    # Without LLM_BASE_URL, cloud keys auto-route cleanly
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("LLM_API_KEY", "AIzaSyDummyGeminiKey123")
    key, base_url, model = resolve_llm_connection(cfg)
    assert key == "AIzaSyDummyGeminiKey123"
    assert base_url == GEMINI_OPENAI_BASE_URL
    assert "gemini" in model

    monkeypatch.setenv("LLM_API_KEY", "sk-or-v1-dummy-openrouter")
    key_or, base_or, model_or = resolve_llm_connection(cfg)
    assert key_or == "sk-or-v1-dummy-openrouter"
    assert base_or == OPENROUTER_OPENAI_BASE_URL
    assert ":free" in model_or

    monkeypatch.setenv("LLM_API_KEY", "sk-dummy-openai-key")
    key2, base_url2, model2 = resolve_llm_connection(cfg)
    assert key2 == "sk-dummy-openai-key"
    assert "openai.com" in base_url2
    assert model2 == cfg.planning.model


def test_local_llm_json_thought_stripping_and_enum_coercion() -> None:
    raw = '<|channel>thought\nplanning...\n<channel|>```json\n{"approved": true, "comedy_score": 88}\n```'
    parsed = _extract_json_block(raw)
    assert parsed["approved"] is True
    assert parsed["comedy_score"] == 88

    assert EpisodePlanner._coerce_phase("build_up", 2) == "buildup"
    assert EpisodePlanner._coerce_phase("reveal", 3) == "climax"
    assert EpisodePlanner._coerce_role("narration", 1) == "narrator"
    assert EpisodePlanner._coerce_sfx("boom_hit") == "punchline_hit"
    assert EpisodePlanner._coerce_effect_type("zoom") == "zoom_in"
    assert EpisodePlanner._coerce_effect_type("unknown_fx") is None


def test_headless_drive_api_publish_creates_folder_and_upserts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SHORTS_V2_DRIVE_BACKEND", "api")
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "cid")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "csec")
    monkeypatch.setenv("GDRIVE_REFRESH_TOKEN", "rt")

    ep_dir = tmp_path / "ep25_test"
    ep_dir.mkdir()
    mp4 = ep_dir / "ep25_test_short.mp4"
    mp4.write_bytes(b"mp4bytes")
    qa_png = ep_dir / "qa_frames.png"
    qa_png.write_bytes(b"pngbytes")
    pack = ep_dir / "upload_pack.md"
    pack.write_text("# pack", encoding="utf-8")
    srt = ep_dir / "subtitles.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    rm = RenderArtifacts(
        episode_id="ep25_test",
        output_mp4=str(mp4),
        srt_path=str(srt),
        upload_pack_md=str(pack),
        qa_frames_png=str(qa_png),
        duration_sec=18.5,
        width=1080,
        height=1920,
        fps=30.0,
        file_size_bytes=8,
    )
    (ep_dir / "render_manifest.json").write_text(rm.model_dump_json(indent=2), encoding="utf-8")

    with (
        patch.object(GoogleDriveApiClient, "create_folder", return_value="1NewFolderEp25") as mock_mk,
        patch.object(GoogleDriveApiClient, "upsert_file", return_value="1FileIdOk") as mock_up,
    ):
        receipt = publish_episode_to_gdrive(ep_dir, parent_folder_id="1RootKr", dry_run=False)
    mock_mk.assert_called_once_with("Shorts-V2_ep25_test", "1RootKr")
    assert mock_up.call_count == 4
    assert receipt["folder_id"] == "1NewFolderEp25"
    assert len(receipt["artifacts"]) == 4


def test_run_auto_produce_end_to_end_dry_run_with_mocked_local_ollama(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess
    from shorts_v2.models import RedditCandidate

    # Create a tiny real 10s 720x1280 MP4 clip with audio so ffmpeg render/loudnorm run for real
    clip_path = tmp_path / "sample_dog.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=10:size=480x640:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=10",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(clip_path),
        ],
        check=True,
        capture_output=True,
    )

    cfg_kr = load_config("config/default.yaml")
    cfg_jp = load_config("config/jp.yaml")
    cfg_kr.workspace_dir = tmp_path / "ws"
    cfg_jp.workspace_dir = tmp_path / "ws"
    cfg_kr.youtube.kr_drive_root_folder_id = ""
    cfg_kr.youtube.jp_drive_root_folder_id = ""
    cfg_jp.youtube.kr_drive_root_folder_id = ""
    cfg_jp.youtube.jp_drive_root_folder_id = ""

    monkeypatch.setenv("LLM_BASE_URL", DEFAULT_OLLAMA_BASE_URL)
    monkeypatch.setenv("LLM_MODEL", "gemma3:4b")
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)

    cand = RedditCandidate(
        id="reddit_dog_test",
        subreddit="AnimalsBeingDerps",
        title="Dog reacts dramatically to fake karate chop",
        author="ordinary_user",
        permalink="https://www.reddit.com/r/AnimalsBeingDerps/comments/dog_test/",
        url=str(clip_path),
        video_url=str(clip_path),
        score=2400,
        duration_sec=10.0,
        platform="Reddit",
        source_community="r/AnimalsBeingDerps",
        creator_tier="ordinary_ugc",
    )

    def fake_chat(self, *, api_key, base_url, model_name, messages, temperature=0.5):
        text = str(messages[-1]["content"])
        if "Comedy & Copyright Safety Screener" in text:
            return {
                "approved": True,
                "comedy_score": 88,
                "slug": "dog_karate_reaction",
                "reason": "A cute dog dramatically freezes after a playful fake karate chop.",
            }
        if "broadcast QA reviewer" in text:
            return {"verdict": "PASS", "issues": [], "fix_instructions": ""}
        is_jp = (self.cfg.planning.default_language or "ko").startswith("ja")
        if is_jp:
            return {
                "slug": "dog_karate_reaction",
                "concept_summary": "飼い主の冗談チョップに大げさに驚く犬のコント解説",
                "original_angle": "ハニ笑オリジナルのツッコミ解説",
                "top_banner": {"line1": "冗談チョップされた犬", "line2": "1秒後のリアクションが最高"},
                "blur_zones": [],
                "beats": [
                    {
                        "index": 1,
                        "phase": "hook",
                        "role": "narrator",
                        "source_start": 0.0,
                        "source_end": 2.5,
                        "narration_text": "飼い主がふざけてチョップした瞬間、この犬の反応が天才すぎたんです。",
                        "subtitle_chunks": ["冗談チョップした瞬間", "この犬の反応が天才?!"],
                        "sfx": "whoosh",
                        "effects": [{"type": "callout_arrow", "target_x": 0.5, "target_y": 0.45, "label": "ここ注目!!"}],
                    },
                    {
                        "index": 2,
                        "phase": "buildup",
                        "role": "inner_thought",
                        "source_start": 2.5,
                        "source_end": 5.0,
                        "narration_text": "えっ今の本気でやったの？って顔で飼い主をじっと見つめ返します。",
                        "subtitle_chunks": ["今の本気なの?!", "無言の圧力がすごい"],
                        "sfx": "pop",
                        "effects": [{"type": "reaction_badge", "target_x": 0.76, "target_y": 0.08, "label": "まさかの圧"}],
                    },
                    {
                        "index": 3,
                        "phase": "climax",
                        "role": "punchline",
                        "source_start": 5.0,
                        "source_end": 7.5,
                        "narration_text": "そして次の瞬間、まるでドラマの主役みたいにピタッと固まりました。",
                        "subtitle_chunks": ["ドラマ主役レベルの", "完璧なフリーズ芸!!"],
                        "keep_source_audio": True,
                        "sfx": "punchline_hit",
                        "effects": [{"type": "zoom_in", "target_x": 0.5, "target_y": 0.5, "zoom_factor": 1.25}],
                    },
                    {
                        "index": 4,
                        "phase": "takeaway",
                        "role": "cta",
                        "source_start": 7.5,
                        "source_end": 10.0,
                        "narration_text": "この演技力に何点つけますか？ぜひコメント欄で教えてくださいね！",
                        "subtitle_chunks": ["この演技力は何点?!", "コメントで教えてね！"],
                        "sfx": "pop",
                        "effects": [{"type": "reaction_badge", "target_x": 0.24, "target_y": 0.08, "label": "演技大賞"}],
                    },
                ],
                "youtube": {
                    "title": "冗談チョップされた犬の演技力がプロすぎる #shorts",
                    "description": "海外で話題の犬のリアクション動画です。",
                    "hashtags": ["#shorts", "#面白動画", "#犬", "#ハニ笑"],
                    "pinned_comment": "この犬の演技力、100点満点で何点ですか？",
                },
            }
        return {
            "slug": "dog_karate_reaction",
            "concept_summary": "장난 춉에 과장되게 얼어붙은 강아지 코미디 해설",
            "original_angle": "허니잼유머만의 한국식 상황극 속마음 해설",
            "top_banner": {"line1": "장난 춉 맞은 강아지", "line2": "1초 뒤 연기력이 레전드"},
            "blur_zones": [],
            "beats": [
                {
                    "index": 1,
                    "phase": "hook",
                    "role": "narrator",
                    "source_start": 0.0,
                    "source_end": 2.5,
                    "narration_text": "주인이 장난으로 손날을 톡 쳤는데, 강아지 반응이 완전 배우급입니다.",
                    "subtitle_chunks": ["장난으로 톡 쳤는데", "강아지 반응이 배우급?!"],
                    "sfx": "whoosh",
                    "effects": [{"type": "callout_arrow", "target_x": 0.5, "target_y": 0.45, "label": "표정 포착!!"}],
                },
                {
                    "index": 2,
                    "phase": "buildup",
                    "role": "inner_thought",
                    "source_start": 2.5,
                    "source_end": 5.0,
                    "narration_text": "방금 나 때린 거 맞지? 눈빛 하나로 주인 기강을 확 잡아버립니다.",
                    "subtitle_chunks": ["방금 나 때렸어?!", "눈빛으로 기강 잡기ㅋㅋ"],
                    "sfx": "pop",
                    "effects": [{"type": "reaction_badge", "target_x": 0.76, "target_y": 0.08, "label": "기강 잡기"}],
                },
                {
                    "index": 3,
                    "phase": "climax",
                    "role": "punchline",
                    "source_start": 5.0,
                    "source_end": 7.5,
                    "narration_text": "바로 다음 순간, 드라마 주인공처럼 그대로 얼음처럼 굳어버렸습니다.",
                    "subtitle_chunks": ["드라마 주인공급", "완벽한 얼음 연기!!"],
                    "keep_source_audio": True,
                    "sfx": "punchline_hit",
                    "effects": [{"type": "zoom_in", "target_x": 0.5, "target_y": 0.5, "zoom_factor": 1.25}],
                },
                {
                    "index": 4,
                    "phase": "takeaway",
                    "role": "cta",
                    "source_start": 7.5,
                    "source_end": 10.0,
                    "narration_text": "이 강아지 연기력에 몇 점 주실 건가요? 댓글로 편하게 남겨주세요!",
                    "subtitle_chunks": ["강아지 연기력 몇 점?!", "댓글로 남겨주세요!"],
                    "sfx": "pop",
                    "effects": [{"type": "reaction_badge", "target_x": 0.24, "target_y": 0.08, "label": "연기 대상"}],
                },
            ],
            "youtube": {
                "title": "장난 춉 맞은 강아지 연기력이 레전드인 이유 #shorts",
                "description": "해외 화제 강아지 리액션 영상 해설입니다.",
                "hashtags": ["#shorts", "#유머", "#강아지", "#허니잼유머"],
                "pinned_comment": "이 강아지 연기력 100점 만점에 몇 점 주실래요?",
            },
        }

    with (
        patch("shorts_v2.automation.factory.load_config", side_effect=[cfg_kr, cfg_jp]),
        patch("shorts_v2.automation.factory.pull_ledger_from_drive", return_value=YouTubeUploadLedger()),
        patch("shorts_v2.automation.factory.discover_drive_queue", return_value=[]),
        patch("shorts_v2.automation.factory._gather_diverse_candidates", return_value=[cand]),
        patch("shorts_v2.automation.factory._download_candidate_mp4", return_value=clip_path),
        patch("shorts_v2.automation.factory.unload_local_ollama_model"),
        patch.object(EpisodePlanner, "_chat_completion_json", fake_chat),
    ):
        results = run_auto_produce(count=1, max_buffer_days=0.0, upload_youtube=True, dry_run=True)

    assert len(results) == 1
    assert results[0].status == "produced", results[0].notes
    assert results[0].kr_episode_id == "ep01_dog_karate_reaction"
    assert results[0].jp_episode_id == "ep01_jp_dog_karate_reaction"
    assert results[0].kr_publish_at
    assert results[0].jp_publish_at
