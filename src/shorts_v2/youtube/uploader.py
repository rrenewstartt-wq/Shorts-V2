"""Resumable YouTube Data API v3 uploader with dry-run validation, scheduling, and comment queueing."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from shorts_v2.config import AppConfig
from shorts_v2.youtube.ledger import (
    YouTubeUploadLedger,
    YouTubeUploadRecord,
    load_ledger,
    save_ledger,
    sync_ledger_to_drive,
)
from shorts_v2.youtube.metadata import YouTubeUploadPackage
from shorts_v2.youtube.oauth import (
    AuthenticatedChannel,
    ChannelKey,
    fetch_authenticated_channel,
    get_channel_credential_status,
    get_channel_refresh_token,
    get_oauth_client_credentials,
    refresh_access_token,
    verify_channel_guard,
)

YOUTUBE_RESUMABLE_UPLOAD_URL = (
    "https://www.googleapis.com/upload/youtube/v3/videos"
    "?uploadType=resumable&part=snippet,status,paidProductPlacementDetails"
)
YOUTUBE_COMMENT_THREADS_URL = "https://www.googleapis.com/youtube/v3/commentThreads?part=snippet"
YOUTUBE_VIDEOS_STATUS_URL = "https://www.googleapis.com/youtube/v3/videos"

DEFAULT_CHUNK_BYTES = 8 * 1024 * 1024  # 8 MiB (multiple of 256 KiB required by YouTube API)
PrivacyStatus = Literal["private", "unlisted", "public"]


class UploadResult(BaseModel):
    episode_id: str
    channel: ChannelKey
    dry_run: bool
    status: str  # dry_run_ready | uploaded | skipped_duplicate
    youtube_video_id: str = ""
    youtube_url: str = ""
    privacy_status: str = "private"
    publish_at: str | None = None
    title: str = ""
    mp4_path: str = ""
    mp4_size_mb: float = 0.0
    mp4_sha256: str = ""
    comment_status: str = "none"
    comment_id: str = ""
    channel_id: str = ""
    channel_title: str = ""
    warnings: list[str] = Field(default_factory=list)


def validate_publish_at(publish_at: str | None, privacy_status: PrivacyStatus) -> tuple[PrivacyStatus, str | None]:
    """Ensure YouTube Data API v3 rule: scheduled `publishAt` MUST use `privacyStatus='private'`."""
    if not publish_at:
        return privacy_status, None
    raw = publish_at.strip()
    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError(f"`publish_at`에는 명시적 타임존 오프셋(예: +09:00 또는 Z)이 필요합니다: {raw}")
    if dt.astimezone(timezone.utc) <= datetime.now(timezone.utc):
        raise ValueError(f"`publish_at` 시각은 현재보다 미래여야 합니다: {raw}")
    return "private", dt.isoformat()


def build_video_insert_body(
    pkg: YouTubeUploadPackage,
    privacy_status: PrivacyStatus = "private",
    publish_at: str | None = None,
) -> dict[str, Any]:
    """Construct exact JSON payload for YouTube Data API v3 `videos.insert` with full compliance flags."""
    eff_privacy, eff_publish_at = validate_publish_at(publish_at, privacy_status)
    status_obj: dict[str, Any] = {
        "privacyStatus": eff_privacy,
        "selfDeclaredMadeForKids": pkg.made_for_kids,
        "containsSyntheticMedia": pkg.contains_synthetic_media,
    }
    if eff_publish_at:
        status_obj["publishAt"] = eff_publish_at

    snippet_obj: dict[str, Any] = {
        "title": pkg.title,
        "description": pkg.description,
        "categoryId": pkg.category_id,
        "defaultLanguage": pkg.default_language,
        "defaultAudioLanguage": pkg.default_audio_language,
    }
    if pkg.tags:
        snippet_obj["tags"] = pkg.tags

    paid_obj: dict[str, Any] = {
        "hasPaidProductPlacement": pkg.has_paid_product_placement,
    }

    return {
        "snippet": snippet_obj,
        "status": status_obj,
        "paidProductPlacementDetails": paid_obj,
    }


class YouTubeResumableUploader:
    """Chunked resumable YouTube Shorts uploader with anti-duplicate ledger & channel safety guard."""

    def __init__(
        self,
        cfg: AppConfig,
        ledger_path: Path | None = None,
        chunk_bytes: int = DEFAULT_CHUNK_BYTES,
        timeout_sec: float = 120.0,
    ) -> None:
        self.cfg = cfg
        self.ledger_path = (ledger_path or (cfg.workspace_dir / "youtube_upload_ledger.json")).resolve()
        self.chunk_bytes = max(256 * 1024, (chunk_bytes // (256 * 1024)) * (256 * 1024))
        self.timeout_sec = timeout_sec

    def _authenticate_channel(self, channel: ChannelKey) -> tuple[str, AuthenticatedChannel]:
        client_id, client_secret = get_oauth_client_credentials()
        env_override = (
            self.cfg.youtube.refresh_token_env_kr
            if channel == "kr"
            else self.cfg.youtube.refresh_token_env_jp
        )
        refresh_tok = get_channel_refresh_token(channel, env_var_override=env_override or None)
        access_tok = refresh_access_token(refresh_tok, client_id, client_secret)
        auth_ch = fetch_authenticated_channel(access_tok)
        expected_id = (
            self.cfg.youtube.kr_channel_id if channel == "kr" else self.cfg.youtube.jp_channel_id
        )
        expected_name = "허니잼유머" if channel == "kr" else "ハニージャム爆笑"
        verify_channel_guard(
            channel_key=channel,
            auth_channel=auth_ch,
            expected_channel_id=expected_id,
            expected_channel_name=expected_name,
        )
        return access_tok, auth_ch

    def upload_episode(
        self,
        pkg: YouTubeUploadPackage,
        privacy_status: PrivacyStatus = "private",
        publish_at: str | None = None,
        dry_run: bool = True,
        post_comment: bool = True,
        force_reupload: bool = False,
        drive_folder_id: str = "",
        sync_drive_ledger: bool = False,
        verify_live_channel_in_dry_run: bool = False,
    ) -> UploadResult:
        eff_privacy, eff_publish_at = validate_publish_at(publish_at, privacy_status)
        ledger = load_ledger(self.ledger_path)
        dup = ledger.find_duplicate(
            channel=pkg.channel,
            episode_id=pkg.episode_id,
            mp4_sha256=pkg.mp4_sha256,
        )
        if dup is not None and not force_reupload:
            return UploadResult(
                episode_id=pkg.episode_id,
                channel=pkg.channel,
                dry_run=dry_run,
                status="skipped_duplicate",
                youtube_video_id=dup.youtube_video_id,
                youtube_url=dup.youtube_url,
                privacy_status=dup.privacy_status,
                publish_at=dup.publish_at,
                title=dup.title,
                mp4_path=pkg.mp4_path,
                mp4_size_mb=round(pkg.mp4_size_bytes / (1024 * 1024), 2),
                mp4_sha256=pkg.mp4_sha256,
                comment_status=dup.comment_status,
                comment_id=dup.comment_id,
                channel_id=dup.channel_id,
                channel_title=dup.channel_title,
                warnings=[
                    f"이미 업로드된 에피소드입니다 (`{dup.episode_id}` -> {dup.youtube_url}). 중복 업로드를 건너뜁니다."
                ],
            )

        body = build_video_insert_body(pkg, privacy_status=eff_privacy, publish_at=eff_publish_at)
        warnings: list[str] = []
        mp4_path = Path(pkg.mp4_path)
        if not mp4_path.exists() or mp4_path.stat().st_size <= 0:
            raise FileNotFoundError(f"업로드할 MP4 파일이 존재하지 않거나 비어 있습니다: {mp4_path}")

        env_override = (
            self.cfg.youtube.refresh_token_env_kr
            if pkg.channel == "kr"
            else self.cfg.youtube.refresh_token_env_jp
        )
        cred_status = get_channel_credential_status(pkg.channel, env_var_override=env_override or None)

        if dry_run:
            ch_id, ch_title = "", ""
            if not cred_status.ready:
                warnings.append(
                    f"`{cred_status.refresh_token_env}` 미등록 상태 (dry-run 검증은 정상 완료; 실업로드 전 Refresh Token 등록 필요)"
                )
            elif verify_live_channel_in_dry_run:
                _, auth_ch = self._authenticate_channel(pkg.channel)
                ch_id, ch_title = auth_ch.channel_id, auth_ch.title

            comment_plan = "none"
            if post_comment and pkg.pinned_comment:
                comment_plan = "pending_publish" if eff_privacy == "private" else "will_post_immediately"

            return UploadResult(
                episode_id=pkg.episode_id,
                channel=pkg.channel,
                dry_run=True,
                status="dry_run_ready",
                privacy_status=eff_privacy,
                publish_at=eff_publish_at,
                title=body["snippet"]["title"],
                mp4_path=str(mp4_path),
                mp4_size_mb=round(pkg.mp4_size_bytes / (1024 * 1024), 2),
                mp4_sha256=pkg.mp4_sha256,
                comment_status=comment_plan,
                channel_id=ch_id,
                channel_title=ch_title,
                warnings=warnings,
            )

        # Live resumable upload
        access_tok, auth_ch = self._authenticate_channel(pkg.channel)
        video_id = self._execute_resumable_upload(
            access_token=access_tok,
            mp4_path=mp4_path,
            metadata_body=body,
        )
        yt_url = f"https://youtube.com/shorts/{video_id}"

        comment_status = "none"
        comment_id = ""
        if post_comment and pkg.pinned_comment:
            if eff_privacy == "private":
                # YouTube Data API rejects commentThreads.insert on private scheduled videos until published
                comment_status = "pending_publish"
            else:
                try:
                    comment_id = self._post_top_comment(access_tok, video_id, pkg.pinned_comment)
                    comment_status = "posted"
                except Exception as exc:
                    comment_status = "failed"
                    warnings.append(f"고정 댓글 자동 작성 실패(영상 업로드는 성공): {exc}")

        rec = YouTubeUploadRecord(
            episode_id=pkg.episode_id,
            channel=pkg.channel,
            mp4_sha256=pkg.mp4_sha256,
            youtube_video_id=video_id,
            youtube_url=yt_url,
            title=body["snippet"]["title"],
            privacy_status=eff_privacy,
            publish_at=eff_publish_at,
            drive_folder_id=drive_folder_id,
            pinned_comment_text=pkg.pinned_comment,
            comment_id=comment_id,
            comment_status=comment_status,
            channel_id=auth_ch.channel_id,
            channel_title=auth_ch.title,
        )
        ledger.upsert_record(rec)
        ledger_drive_root = self.cfg.youtube.kr_drive_root_folder_id or self.cfg.channel.drive_root_folder_id
        if sync_drive_ledger and ledger_drive_root:
            sync_ledger_to_drive(ledger, self.ledger_path, ledger_drive_root)
        else:
            save_ledger(ledger, self.ledger_path)

        return UploadResult(
            episode_id=pkg.episode_id,
            channel=pkg.channel,
            dry_run=False,
            status="uploaded",
            youtube_video_id=video_id,
            youtube_url=yt_url,
            privacy_status=eff_privacy,
            publish_at=eff_publish_at,
            title=body["snippet"]["title"],
            mp4_path=str(mp4_path),
            mp4_size_mb=round(pkg.mp4_size_bytes / (1024 * 1024), 2),
            mp4_sha256=pkg.mp4_sha256,
            comment_status=comment_status,
            comment_id=comment_id,
            channel_id=auth_ch.channel_id,
            channel_title=auth_ch.title,
            warnings=warnings,
        )

    def _execute_resumable_upload(
        self,
        access_token: str,
        mp4_path: Path,
        metadata_body: dict[str, Any],
    ) -> str:
        total_size = mp4_path.stat().st_size
        init_headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(total_size),
            "X-Upload-Content-Type": "video/mp4",
        }
        with httpx.Client(timeout=self.timeout_sec) as client:
            init_resp = client.post(
                YOUTUBE_RESUMABLE_UPLOAD_URL,
                headers=init_headers,
                json=metadata_body,
            )
            if init_resp.status_code not in (200, 201):
                raise RuntimeError(
                    f"YouTube Resumable 세션 시작 실패 (HTTP {init_resp.status_code}): "
                    f"{init_resp.text[:300]}"
                )
            upload_url = init_resp.headers.get("Location") or init_resp.headers.get("location")
            if not upload_url:
                raise RuntimeError("YouTube Resumable 세션 응답에 Location 헤더가 없습니다.")

            with mp4_path.open("rb") as fh:
                offset = 0
                while offset < total_size:
                    chunk = fh.read(self.chunk_bytes)
                    if not chunk:
                        break
                    end = offset + len(chunk) - 1
                    chunk_headers = {
                        "Authorization": f"Bearer {access_token}",
                        "Content-Length": str(len(chunk)),
                        "Content-Type": "video/mp4",
                        "Content-Range": f"bytes {offset}-{end}/{total_size}",
                    }
                    resp = self._put_chunk_with_retry(client, upload_url, chunk_headers, chunk)
                    if resp.status_code in (200, 201):
                        vid = str(resp.json().get("id", "")).strip()
                        if not vid:
                            raise RuntimeError("YouTube 업로드 완료 응답에 video id가 없습니다.")
                        return vid
                    if resp.status_code == 308:
                        offset = end + 1
                        continue
                    raise RuntimeError(
                        f"YouTube 청크 업로드 실패 (HTTP {resp.status_code}): {resp.text[:300]}"
                    )
        raise RuntimeError("YouTube Resumable 업로드가 video id 없이 종료되었습니다.")

    @staticmethod
    def _put_chunk_with_retry(
        client: httpx.Client,
        upload_url: str,
        headers: dict[str, str],
        chunk: bytes,
        max_attempts: int = 4,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                resp = client.put(upload_url, headers=headers, content=chunk)
                if resp.status_code in (200, 201, 308):
                    return resp
                if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_attempts:
                    time.sleep(min(8.0, 1.5**attempt))
                    continue
                return resp
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < max_attempts:
                    time.sleep(min(8.0, 1.5**attempt))
                    continue
                raise
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("Unexpected retry loop termination.")

    def _post_top_comment(self, access_token: str, video_id: str, text: str) -> str:
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        }
        body = {
            "snippet": {
                "videoId": video_id,
                "topLevelComment": {"snippet": {"textOriginal": text.strip()}},
            }
        }
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(YOUTUBE_COMMENT_THREADS_URL, headers=headers, json=body)
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:240]}")
        return str(resp.json().get("id", "")).strip()

    def _is_video_public(self, access_token: str, video_id: str) -> bool:
        headers = {"Authorization": f"Bearer {access_token}"}
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(
                YOUTUBE_VIDEOS_STATUS_URL,
                headers=headers,
                params={"part": "status", "id": video_id},
            )
        if resp.status_code >= 400:
            return False
        items = resp.json().get("items") or []
        if not items:
            return False
        status = items[0].get("status") or {}
        return status.get("privacyStatus") in ("public", "unlisted")

    def post_pending_comments(
        self,
        channel: ChannelKey | None = None,
        dry_run: bool = True,
        sync_drive_ledger: bool = False,
    ) -> list[dict[str, Any]]:
        """Post queued pinned comments for scheduled Shorts once their publishAt time has passed."""
        from shorts_v2.youtube.ledger import pull_ledger_from_drive

        ledger_drive_root = self.cfg.youtube.kr_drive_root_folder_id or self.cfg.channel.drive_root_folder_id
        if sync_drive_ledger and ledger_drive_root:
            ledger = pull_ledger_from_drive(self.ledger_path, ledger_drive_root)
        else:
            ledger = load_ledger(self.ledger_path)
        now_utc = datetime.now(timezone.utc)
        results: list[dict[str, Any]] = []
        tokens_cache: dict[ChannelKey, str] = {}
        changed = False

        for rec in ledger.records:
            if rec.comment_status != "pending_publish" or not rec.pinned_comment_text.strip():
                continue
            if channel is not None and rec.channel != channel:
                continue
            due = True
            if rec.publish_at:
                try:
                    dt = datetime.fromisoformat(rec.publish_at.replace("Z", "+00:00"))
                    due = dt.astimezone(timezone.utc) <= now_utc
                except ValueError:
                    due = True
            if not due:
                results.append(
                    {
                        "episode_id": rec.episode_id,
                        "channel": rec.channel,
                        "video_id": rec.youtube_video_id,
                        "status": "not_due_yet",
                        "publish_at": rec.publish_at,
                    }
                )
                continue

            if dry_run:
                results.append(
                    {
                        "episode_id": rec.episode_id,
                        "channel": rec.channel,
                        "video_id": rec.youtube_video_id,
                        "status": "dry_run_due",
                    }
                )
                continue

            if rec.channel not in tokens_cache:
                access_tok, _ = self._authenticate_channel(rec.channel)
                tokens_cache[rec.channel] = access_tok
            tok = tokens_cache[rec.channel]
            if not self._is_video_public(tok, rec.youtube_video_id):
                results.append(
                    {
                        "episode_id": rec.episode_id,
                        "channel": rec.channel,
                        "video_id": rec.youtube_video_id,
                        "status": "still_private",
                    }
                )
                continue

            cid = self._post_top_comment(tok, rec.youtube_video_id, rec.pinned_comment_text)
            rec.comment_id = cid
            rec.comment_status = "posted"
            changed = True
            results.append(
                {
                    "episode_id": rec.episode_id,
                    "channel": rec.channel,
                    "video_id": rec.youtube_video_id,
                    "status": "posted",
                    "comment_id": cid,
                }
            )

        if changed:
            if sync_drive_ledger and ledger_drive_root:
                sync_ledger_to_drive(ledger, self.ledger_path, ledger_drive_root)
            else:
                save_ledger(ledger, self.ledger_path)
        return results

    def update_video_compliance_and_tags(
        self,
        *,
        channel: ChannelKey,
        video_id: str,
        tags: list[str],
        made_for_kids: bool = False,
        has_paid_product_placement: bool = False,
        contains_synthetic_media: bool = True,
        access_token: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing scheduled/uploaded video's tags & compliance flags via YouTube Data API v3."""
        tok = access_token or self._authenticate_channel(channel)[0]
        headers = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
        cur_resp = httpx.get(
            YOUTUBE_VIDEOS_STATUS_URL,
            params={"part": "snippet,status,paidProductPlacementDetails", "id": video_id},
            headers={"Authorization": f"Bearer {tok}"},
            timeout=30.0,
        )
        if cur_resp.status_code != 200:
            raise RuntimeError(f"videos.list 실패 (HTTP {cur_resp.status_code}): {cur_resp.text[:300]}")
        items = cur_resp.json().get("items") or []
        if not items:
            raise RuntimeError(f"영상을 찾을 수 없습니다: {video_id}")
        item = items[0]
        snip = item.get("snippet") or {}
        stat = item.get("status") or {}

        lang = "ja" if channel == "jp" else "ko"
        new_snippet: dict[str, Any] = {
            "title": snip["title"],
            "description": snip.get("description", ""),
            "categoryId": snip.get("categoryId", "23"),
            "defaultLanguage": snip.get("defaultLanguage", lang),
            "defaultAudioLanguage": snip.get("defaultAudioLanguage", lang),
            "tags": tags,
        }
        new_status: dict[str, Any] = {
            "privacyStatus": stat.get("privacyStatus", "private"),
            "selfDeclaredMadeForKids": made_for_kids,
            "containsSyntheticMedia": contains_synthetic_media,
        }
        if stat.get("publishAt"):
            new_status["publishAt"] = stat["publishAt"]

        body = {
            "id": video_id,
            "snippet": new_snippet,
            "status": new_status,
            "paidProductPlacementDetails": {
                "hasPaidProductPlacement": has_paid_product_placement,
            },
        }
        upd = httpx.put(
            YOUTUBE_VIDEOS_STATUS_URL,
            params={"part": "snippet,status,paidProductPlacementDetails"},
            headers=headers,
            json=body,
            timeout=30.0,
        )
        if upd.status_code != 200:
            raise RuntimeError(f"videos.update 실패 (HTTP {upd.status_code}): {upd.text[:400]}")
        res = upd.json()
        return {
            "video_id": video_id,
            "channel": channel,
            "tags_count": len(res.get("snippet", {}).get("tags") or []),
            "tags": res.get("snippet", {}).get("tags") or [],
            "privacy_status": res.get("status", {}).get("privacyStatus"),
            "publish_at": res.get("status", {}).get("publishAt"),
            "made_for_kids": res.get("status", {}).get("selfDeclaredMadeForKids"),
            "has_paid_product_placement": res.get("paidProductPlacementDetails", {}).get("hasPaidProductPlacement"),
            "contains_synthetic_media_sent": contains_synthetic_media,
        }
