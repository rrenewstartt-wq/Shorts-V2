"""Dual-channel (KR + JP) YouTube Shorts Data API v3 auto-upload & scheduling subsystem."""

from shorts_v2.youtube.drive_queue import DriveEpisodePair, DriveQueueItem, discover_drive_queue
from shorts_v2.youtube.ledger import (
    YouTubeUploadLedger,
    YouTubeUploadRecord,
    compute_next_publish_slots,
    load_ledger,
    save_ledger,
)
from shorts_v2.youtube.metadata import YouTubeUploadPackage, extract_upload_package
from shorts_v2.youtube.oauth import (
    YOUTUBE_SCOPES,
    AuthenticatedChannel,
    ChannelCredentialStatus,
    build_oauth_authorize_url,
    exchange_auth_code,
    extract_auth_code,
    fetch_authenticated_channel,
    get_channel_credential_status,
    refresh_access_token,
    verify_channel_guard,
)
from shorts_v2.youtube.uploader import UploadResult, YouTubeResumableUploader

__all__ = [
    "AuthenticatedChannel",
    "ChannelCredentialStatus",
    "DriveEpisodePair",
    "DriveQueueItem",
    "UploadResult",
    "YOUTUBE_SCOPES",
    "YouTubeResumableUploader",
    "YouTubeUploadLedger",
    "YouTubeUploadPackage",
    "YouTubeUploadRecord",
    "build_oauth_authorize_url",
    "compute_next_publish_slots",
    "discover_drive_queue",
    "exchange_auth_code",
    "extract_auth_code",
    "extract_upload_package",
    "fetch_authenticated_channel",
    "get_channel_credential_status",
    "load_ledger",
    "refresh_access_token",
    "save_ledger",
    "verify_channel_guard",
]
