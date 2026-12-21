"""Unit tests for dual-channel (KR + JP) YouTube Shorts auto-upload & scheduling subsystem."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from shorts_v2.config import load_config
from shorts_v2.youtube.drive_queue import parse_drive_ls_folders
from shorts_v2.youtube.ledger import (
    YouTubeUploadLedger,
    YouTubeUploadRecord,
    compute_next_publish_slots,
    load_ledger,
    save_ledger,
)
from shorts_v2.youtube.metadata import extract_upload_package
from shorts_v2.youtube.oauth import (
    AuthenticatedChannel,
    build_oauth_authorize_url,
    extract_auth_code,
    verify_channel_guard,
)
from shorts_v2.youtube.uploader import (
    YouTubeResumableUploader,
    build_video_insert_body,
    validate_publish_at,
)


def test_oauth_url_and_code_extraction() -> None:
    url = build_oauth_authorize_url(
        client_id="demo-client-id.apps.googleusercontent.com",
        redirect_uri="http://localhost",
        state="shorts_v2_kr",
    )
    assert "accounts.google.com/o/oauth2/v2/auth" in url
    assert "access_type=offline" in url
    assert "youtube.upload" in url
    assert "youtube.force-ssl" in url
    assert "state=shorts_v2_kr" in url

    assert extract_auth_code("4/0AbCdEf123") == "4/0AbCdEf123"
    assert (
        extract_auth_code("http://localhost/?state=shorts_v2_kr&code=4%2F0XYZ_code&scope=abc")
        == "4/0XYZ_code"
    )
    with pytest.raises(ValueError, match="access_denied"):
        extract_auth_code("http://localhost/?error=access_denied")


def test_channel_identity_guard_blocks_kr_jp_cross_upload() -> None:
    kr_ch = AuthenticatedChannel(channel_id="UC_KR_123", title="허니잼유머", custom_url="@honeyjam_kr")
    jp_ch = AuthenticatedChannel(channel_id="UC_JP_456", title="ハニージャム爆笑", custom_url="@honeyjam_jp")

    # Valid matches pass cleanly
    verify_channel_guard("kr", kr_ch, expected_channel_id="UC_KR_123", expected_channel_name="허니잼유머")
    verify_channel_guard("jp", jp_ch, expected_channel_id="UC_JP_456", expected_channel_name="ハニージャム爆笑")

    # Explicit ID mismatch blocked
    with pytest.raises(RuntimeError, match="채널 오업로드 차단"):
        verify_channel_guard("kr", jp_ch, expected_channel_id="UC_KR_123")

    # Implicit KR<->JP swap blocked even when expected_channel_id is unset
    with pytest.raises(RuntimeError, match="한·일 채널 교차 오업로드 차단"):
        verify_channel_guard("kr", jp_ch, expected_channel_name="허니잼유머")
    with pytest.raises(RuntimeError, match="한·일 채널 교차 오업로드 차단"):
        verify_channel_guard("jp", kr_ch, expected_channel_name="ハニージャム爆笑")


def test_extract_upload_package_from_drive_upload_pack_md(tmp_path: Path) -> None:
    ep_dir = tmp_path / "ep22_jp_bbq_fire_burn"
    ep_dir.mkdir()
    mp4 = ep_dir / "ep22_jp_bbq_fire_burn_short.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 2048)

    (ep_dir / "upload_pack.md").write_text(
        "# YouTube Shorts 업로드 패키지 — `ep22_jp_bbq_fire_burn`\n\n"
        "## 제목\n"
        "火柱が上がった直後の焼肉を冷まさず一口で食べた男の1秒後が面白すぎる\n\n"
        "## 설명\n"
        "```text\n"
        "焼肉の網の上で火柱を上げた男性の爆笑リアクション！\n\n"
        "Credit: 海外SNS / 権利・削除のお問い合わせ: contact@example.com\n\n"
        "#shorts #面白動画 #焼肉 #ハニージャム爆笑\n"
        "```\n\n"
        "## 고정 댓글\n"
        "みんなが一番ヤケドしそうになった熱々グルメは何ですか？コメントで教えてね！\n",
        encoding="utf-8",
    )

    pkg = extract_upload_package(ep_dir, channel="jp")
    assert pkg.episode_id == "ep22_jp_bbq_fire_burn"
    assert pkg.channel == "jp"
    assert pkg.title.endswith("#shorts")
    assert len(pkg.title) <= 100
    assert pkg.default_language == "ja"
    assert pkg.default_audio_language == "ja"
    assert "面白動画" in pkg.tags
    assert "ハニージャム爆笑" in pkg.tags
    assert "熱々グルメ" in pkg.pinned_comment
    assert len(pkg.mp4_sha256) == 64


def test_ledger_anti_duplicate_and_daily_1900_kst_slots(tmp_path: Path) -> None:
    ledger_path = tmp_path / "youtube_upload_ledger.json"
    ledger = YouTubeUploadLedger()
    ledger.upsert_record(
        YouTubeUploadRecord(
            episode_id="ep22_bbq_fire_burn",
            channel="kr",
            mp4_sha256="abc123",
            youtube_video_id="VID_KR_22",
            youtube_url="https://youtube.com/shorts/VID_KR_22",
            title="Test EP22",
            privacy_status="private",
            publish_at="2026-12-18T19:00:00+09:00",
        )
    )
    save_ledger(ledger, ledger_path)
    loaded = load_ledger(ledger_path)

    assert loaded.find_duplicate("kr", "ep22_bbq_fire_burn") is not None
    assert loaded.find_duplicate("kr", "other_id", mp4_sha256="abc123") is not None
    assert loaded.find_duplicate("jp", "ep22_bbq_fire_burn") is None

    # Now = 2026-12-18 10:00 KST (01:00 UTC); 2026-12-18 is occupied -> starts 2026-12-19, 2026-12-20
    now_utc = datetime(2026, 12, 18, 1, 0, 0, tzinfo=timezone.utc)
    slots = compute_next_publish_slots(
        loaded,
        count=2,
        publish_time="19:00",
        tz_name="Asia/Seoul",
        channels=("kr", "jp"),
        now_utc=now_utc,
    )
    assert slots == [
        "2026-12-19T19:00:00+09:00",
        "2026-12-20T19:00:00+09:00",
    ]


def test_parse_drive_ls_folders_and_pair_matching() -> None:
    kr_stdout = (
        "ID                                            Name                                      Type    Size\n"
        "--------------------------------------------  ----------------------------------------  ------  ----\n"
        "1AAA1111111111111111                          Shorts-V2_ep22_bbq_fire_burn              folder  0 B\n"
        "1BBB2222222222222222                          Shorts-V2_ep23_dachshund_tail             folder  0 B\n"
        "1CCC3333333333333333                          Shorts-V2_ep24_cat_kibble                 folder  0 B\n"
    )
    jp_stdout = (
        "1DDD1111111111111111                          Shorts-V2_ep22_jp_bbq_fire_burn           folder  0 B\n"
        "1EEE2222222222222222                          Shorts-V2_ep23_jp_dachshund_tail          folder  0 B\n"
    )
    kr_items = parse_drive_ls_folders(kr_stdout, "kr")
    jp_items = parse_drive_ls_folders(jp_stdout, "jp")
    assert [i.episode_num for i in kr_items] == [22, 23, 24]
    assert [i.episode_id for i in jp_items] == ["ep22_jp_bbq_fire_burn", "ep23_jp_dachshund_tail"]


def test_dry_run_and_mocked_resumable_upload_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config()
    cfg.workspace_dir = tmp_path
    cfg.youtube.kr_channel_id = "UC_KR_99"

    ep_dir = tmp_path / "ep99_test"
    ep_dir.mkdir()
    mp4 = ep_dir / "ep99_test_short.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"X" * 4096)
    (ep_dir / "upload_pack.md").write_text(
        "## 제목\n테스트 쇼츠 #shorts\n\n## 설명\n```text\n재밌는 테스트 설명\n#shorts #유머\n```\n\n## 고정 댓글\n댓글 남겨주세요!\n",
        encoding="utf-8",
    )

    pkg = extract_upload_package(ep_dir, channel="kr", cfg=cfg)
    future_iso = "2099-12-20T19:00:00+09:00"
    eff_priv, eff_pub = validate_publish_at(future_iso, "public")
    assert eff_priv == "private"
    assert eff_pub == future_iso

    body = build_video_insert_body(pkg, privacy_status="private", publish_at=future_iso)
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["publishAt"] == future_iso
    assert body["status"]["selfDeclaredMadeForKids"] is False

    # 1) Dry-run succeeds cleanly with zero network calls even without refresh token
    monkeypatch.delenv("YOUTUBE_KR_REFRESH_TOKEN", raising=False)
    uploader = YouTubeResumableUploader(cfg, ledger_path=tmp_path / "ledger.json")
    dry_res = uploader.upload_episode(pkg, privacy_status="private", publish_at=future_iso, dry_run=True)
    assert dry_res.status == "dry_run_ready"
    assert dry_res.dry_run is True
    assert dry_res.comment_status == "pending_publish"

    # 2) Mocked live resumable upload persists ledger & blocks duplicate re-upload
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "dummy-cid")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "dummy-csec")
    monkeypatch.setenv("YOUTUBE_KR_REFRESH_TOKEN", "dummy-rt")

    init_resp = MagicMock(status_code=200, headers={"Location": "https://upload.example/session1"})
    put_resp = MagicMock(status_code=200)
    put_resp.json.return_value = {"id": "YT_VID_99"}

    mock_client = MagicMock()
    mock_client.__enter__.return_value = mock_client
    mock_client.post.return_value = init_resp
    mock_client.put.return_value = put_resp

    with (
        patch("shorts_v2.youtube.uploader.refresh_access_token", return_value="access_tok_1"),
        patch(
            "shorts_v2.youtube.uploader.fetch_authenticated_channel",
            return_value=AuthenticatedChannel(channel_id="UC_KR_99", title="허니잼유머"),
        ),
        patch("shorts_v2.youtube.uploader.httpx.Client", return_value=mock_client),
    ):
        live_res = uploader.upload_episode(pkg, privacy_status="private", publish_at=future_iso, dry_run=False)
        assert live_res.status == "uploaded"
        assert live_res.youtube_video_id == "YT_VID_99"
        assert live_res.youtube_url == "https://youtube.com/shorts/YT_VID_99"
        assert live_res.comment_status == "pending_publish"

        # Second attempt is blocked as duplicate
        dup_res = uploader.upload_episode(pkg, privacy_status="private", publish_at=future_iso, dry_run=False)
        assert dup_res.status == "skipped_duplicate"
        assert dup_res.youtube_video_id == "YT_VID_99"


def test_multi_slot_twice_daily_scheduler_and_json_drive_parser() -> None:
    ledger = YouTubeUploadLedger()
    ledger.upsert_record(
        YouTubeUploadRecord(
            episode_id="ep16_fence_rice_fail",
            channel="kr",
            mp4_sha256="sha16",
            youtube_video_id="vid16",
            youtube_url="https://youtube.com/shorts/vid16",
            title="ep16",
            privacy_status="private",
            publish_at="2026-12-18T19:00:00+09:00",
        )
    )
    # 2026-12-18 09:00 KST (= 00:00 UTC): 07:30 today passed, 19:00 today occupied -> tomorrow 07:30, 19:00, next day 07:30
    now_utc = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)
    slots = compute_next_publish_slots(
        ledger=ledger,
        count=3,
        publish_time="07:30,19:00",
        tz_name="Asia/Seoul",
        channels=("kr",),
        now_utc=now_utc,
    )
    assert slots == [
        "2026-12-19T07:30:00+09:00",
        "2026-12-19T19:00:00+09:00",
        "2026-12-20T07:30:00+09:00",
    ]
    # JP channel has 19:00 today still open!
    jp_slots = compute_next_publish_slots(
        ledger=ledger,
        count=2,
        publish_time="07:30,19:00",
        tz_name="Asia/Tokyo",
        channels=("jp",),
        now_utc=now_utc,
    )
    assert jp_slots == [
        "2026-12-18T19:00:00+09:00",
        "2026-12-19T07:30:00+09:00",
    ]

    json_sample = (
        '[{"id":"1abcDEFghiJKLmnoPQR","mimeType":"application/vnd.google-apps.folder",'
        '"name":"Shorts-V2_ep14_jp_fermented_sauce_volcano"}]'
    )
    parsed = parse_drive_ls_folders(json_sample, channel="jp")
    assert len(parsed) == 1
    assert parsed[0].episode_num == 14
    assert parsed[0].episode_id == "ep14_jp_fermented_sauce_volcano"


def test_drive_rest_api_dual_backend_for_github_actions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from shorts_v2.youtube.drive_api import GoogleDriveApiClient, should_use_drive_rest_api
    from shorts_v2.youtube.drive_queue import list_drive_channel_folders
    from shorts_v2.youtube.ledger import pull_ledger_from_drive, sync_ledger_to_drive

    monkeypatch.setenv("SHORTS_V2_DRIVE_BACKEND", "api")
    monkeypatch.setenv("YOUTUBE_CLIENT_ID", "cid-test")
    monkeypatch.setenv("YOUTUBE_CLIENT_SECRET", "csec-test")
    monkeypatch.setenv("GDRIVE_REFRESH_TOKEN", "gdrive-rt-test")
    assert should_use_drive_rest_api() is True

    fake_files = [
        {
            "id": "1FolderEp20KR",
            "name": "Shorts-V2_ep20_river_bike_dive",
            "mimeType": "application/vnd.google-apps.folder",
        },
        {
            "id": "1LedgerFileId",
            "name": "youtube_upload_ledger.json",
            "mimeType": "application/json",
        },
    ]

    with (
        patch.object(GoogleDriveApiClient, "list_folder", return_value=fake_files),
        patch.object(GoogleDriveApiClient, "update_file", return_value="1LedgerFileId") as mock_upd,
    ):
        folders = list_drive_channel_folders("1RootKr", channel="kr")
        assert len(folders) == 1
        assert folders[0].episode_num == 20
        assert folders[0].episode_id == "ep20_river_bike_dive"

        ledger_path = tmp_path / "youtube_upload_ledger.json"
        ledger = YouTubeUploadLedger()
        fid = sync_ledger_to_drive(ledger, ledger_path, "1RootKr")
        assert fid == "1LedgerFileId"
        mock_upd.assert_called_once()

        def _fake_dl(_fid: str, out_p: Path) -> Path:
            out_p.write_text(ledger_path.read_text(encoding="utf-8"), encoding="utf-8")
            return out_p

        with patch.object(GoogleDriveApiClient, "download_file", side_effect=_fake_dl):
            pulled = pull_ledger_from_drive(ledger_path, "1RootKr")
            assert pulled.drive_ledger_file_id == "1LedgerFileId"


def test_video_insert_body_compliance_flags_and_strategic_tags(tmp_path: Path) -> None:
    from shorts_v2.youtube.metadata import build_strategic_youtube_tags

    ep_dir = tmp_path / "ep24_cat_kibble"
    ep_dir.mkdir()
    mp4 = ep_dir / "ep24_cat_kibble_short.mp4"
    mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 1024)
    (ep_dir / "upload_pack.md").write_text(
        "## 제목\n매일 밥 더 달라던 뚱냥이한테 사료 한 포대 쏟아줬더니 정색한 반응ㅋㅋ\n\n"
        "## 설명\n```text\n사료 폭탄 맞은 뚱냥이의 반전 반응!\n#shorts #고양이 #허니잼유머\n```\n\n"
        "## 고정 댓글\n집사님들 공감하시나요?\n",
        encoding="utf-8",
    )
    pkg = extract_upload_package(ep_dir, channel="kr")
    body = build_video_insert_body(pkg, privacy_status="private", publish_at="2026-12-30T19:00:00+09:00")
    assert body["status"]["selfDeclaredMadeForKids"] is False
    assert body["status"]["containsSyntheticMedia"] is True
    assert body["paidProductPlacementDetails"]["hasPaidProductPlacement"] is False
    assert "고양이" in body["snippet"]["tags"]
    assert "고기" not in body["snippet"]["tags"]
    assert len(body["snippet"]["tags"]) >= 15

    jp_tags = build_strategic_youtube_tags("jp", "毎日ご飯をねだる猫にカリカリを山盛りあげたらドン引き", "")
    assert "猫" in jp_tags
    assert "焼肉" not in jp_tags



