"""Google Drive paired KR + JP episode discovery and staging for YouTube auto-upload."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from pydantic import BaseModel

from shorts_v2.youtube.ledger import YouTubeUploadLedger
from shorts_v2.youtube.oauth import ChannelKey

_FOLDER_LINE_RE = re.compile(r"^([A-Za-z0-9_-]{10,})\s+(Shorts-V2_[^\s]+)\s+folder\b", re.IGNORECASE)
_EP_NUM_RE = re.compile(r"^Shorts-V2_ep(\d+)(?:_jp)?_(.+)$", re.IGNORECASE)


class DriveQueueItem(BaseModel):
    episode_num: int
    episode_id: str
    channel: ChannelKey
    folder_id: str
    folder_name: str
    already_uploaded: bool = False
    youtube_url: str = ""
    publish_at: str = ""


class DriveEpisodePair(BaseModel):
    episode_num: int
    ep_code: str
    kr: DriveQueueItem | None = None
    jp: DriveQueueItem | None = None

    @property
    def is_complete_pair(self) -> bool:
        return self.kr is not None and self.jp is not None

    @property
    def has_pending(self) -> bool:
        return bool((self.kr and not self.kr.already_uploaded) or (self.jp and not self.jp.already_uploaded))


def parse_drive_ls_folders(stdout: str, channel: ChannelKey) -> list[DriveQueueItem]:
    """Parse `gdrive readonly ls <folder_id> --json` (or legacy table output) for `Shorts-V2_epNN_*` folders."""
    items: list[DriveQueueItem] = []
    seen_ep_ids: set[str] = set()
    raw = (stdout or "").strip()

    # Prefer exact untruncated JSON output from `gdrive readonly ls --json`
    if raw.startswith("["):
        try:
            entries = json.loads(raw)
        except json.JSONDecodeError:
            entries = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if entry.get("mimeType") != "application/vnd.google-apps.folder":
                continue
            folder_id = str(entry.get("id", "")).strip()
            folder_name = str(entry.get("name", "")).strip()
            ep_m = _EP_NUM_RE.match(folder_name)
            if not folder_id or not ep_m:
                continue
            ep_num = int(ep_m.group(1))
            episode_id = folder_name[len("Shorts-V2_") :]
            if episode_id.lower() in seen_ep_ids:
                continue
            seen_ep_ids.add(episode_id.lower())
            items.append(
                DriveQueueItem(
                    episode_num=ep_num,
                    episode_id=episode_id,
                    channel=channel,
                    folder_id=folder_id,
                    folder_name=folder_name,
                )
            )
        items.sort(key=lambda x: (x.episode_num, x.episode_id))
        return items

    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("ID ") or line.startswith("---"):
            continue
        m = _FOLDER_LINE_RE.match(line)
        if not m:
            continue
        folder_id, folder_name = m.group(1), m.group(2)
        ep_m = _EP_NUM_RE.match(folder_name)
        if not ep_m:
            continue
        ep_num = int(ep_m.group(1))
        episode_id = folder_name[len("Shorts-V2_") :]
        if episode_id.lower() in seen_ep_ids:
            continue
        seen_ep_ids.add(episode_id.lower())
        items.append(
            DriveQueueItem(
                episode_num=ep_num,
                episode_id=episode_id,
                channel=channel,
                folder_id=folder_id,
                folder_name=folder_name,
            )
        )
    items.sort(key=lambda x: (x.episode_num, x.episode_id))
    return items


def list_drive_channel_folders(root_folder_id: str, channel: ChannelKey) -> list[DriveQueueItem]:
    """List sorted episode folders via Google Drive REST API (in CI) or `gdrive readonly ls --json`."""
    if not root_folder_id.strip():
        return []
    from shorts_v2.youtube.drive_api import GoogleDriveApiClient, should_use_drive_rest_api

    if should_use_drive_rest_api():
        client = GoogleDriveApiClient()
        entries = client.list_folder(root_folder_id.strip())
        return parse_drive_ls_folders(json.dumps(entries, ensure_ascii=False), channel=channel)

    proc = subprocess.run(
        ["gdrive", "readonly", "ls", root_folder_id.strip(), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Google Drive 폴더 조회 실패({channel.upper()} / {root_folder_id}): "
            f"{(proc.stderr or proc.stdout).strip()[:240]}"
        )
    return parse_drive_ls_folders(proc.stdout, channel=channel)


def discover_drive_queue(
    kr_root_folder_id: str,
    jp_root_folder_id: str,
    ledger: YouTubeUploadLedger | None = None,
) -> list[DriveEpisodePair]:
    """Discover and pair all KR + JP episodes stored across the two Google Drive root folders."""
    kr_items = list_drive_channel_folders(kr_root_folder_id, channel="kr")
    jp_items = list_drive_channel_folders(jp_root_folder_id, channel="jp")

    if ledger is not None:
        for item in (*kr_items, *jp_items):
            dup = ledger.find_duplicate(channel=item.channel, episode_id=item.episode_id)
            if dup is not None:
                item.already_uploaded = True
                item.youtube_url = dup.youtube_url
                item.publish_at = dup.publish_at or ""

    pairs_by_num: dict[int, DriveEpisodePair] = {}
    for item in kr_items:
        pair = pairs_by_num.setdefault(
            item.episode_num,
            DriveEpisodePair(episode_num=item.episode_num, ep_code=f"EP{item.episode_num:02d}"),
        )
        pair.kr = item
    for item in jp_items:
        pair = pairs_by_num.setdefault(
            item.episode_num,
            DriveEpisodePair(episode_num=item.episode_num, ep_code=f"EP{item.episode_num:02d}"),
        )
        pair.jp = item

    return [pairs_by_num[k] for k in sorted(pairs_by_num)]


def stage_drive_episode(
    item: DriveQueueItem,
    staging_root: Path,
    local_workspace_episodes: Path | None = None,
) -> Path:
    """Resolve episode directory locally if present, otherwise download needed upload files from Drive."""
    if local_workspace_episodes is not None:
        local_dir = local_workspace_episodes / item.episode_id
        if local_dir.exists() and list(local_dir.glob("*_short.mp4")):
            return local_dir.resolve()

    dest_dir = (staging_root / item.episode_id).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    if list(dest_dir.glob("*_short.mp4")) and (
        (dest_dir / "upload_pack.md").exists() or (dest_dir / "youtube_seo.txt").exists()
    ):
        return dest_dir

    from shorts_v2.youtube.drive_api import GoogleDriveApiClient, should_use_drive_rest_api

    use_api = should_use_drive_rest_api()
    api_client = GoogleDriveApiClient() if use_api else None

    if api_client is not None:
        entries = api_client.list_folder(item.folder_id)
    else:
        ls_proc = subprocess.run(
            ["gdrive", "readonly", "ls", item.folder_id, "--json"],
            capture_output=True,
            text=True,
            check=True,
        )
        entries = json.loads(ls_proc.stdout or "[]")

    wanted_targets: list[tuple[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        fid = str(entry.get("id", "")).strip()
        fname = str(entry.get("name", "")).strip()
        if not fid or not fname:
            continue
        if fname.endswith("_short.mp4") or fname in ("upload_pack.md", "youtube_seo.txt", "episode.json"):
            wanted_targets.append((fid, fname))

    if not wanted_targets:
        raise FileNotFoundError(
            f"Drive 폴더 `{item.folder_name}`({item.folder_id})에서 MP4/메타데이터 파일을 찾지 못했습니다."
        )

    for fid, fname in wanted_targets:
        out_path = dest_dir / fname
        if out_path.exists() and out_path.stat().st_size > 0:
            continue
        if api_client is not None:
            api_client.download_file(fid, out_path)
        else:
            subprocess.run(
                ["gdrive", "readonly", "download", fid, "-o", str(out_path)],
                capture_output=True,
                text=True,
                check=True,
            )
    return dest_dir
