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
