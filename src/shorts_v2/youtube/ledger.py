"""Idempotent anti-duplicate upload ledger and daily KST/JST publishAt scheduler."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from shorts_v2.youtube.oauth import ChannelKey


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class YouTubeUploadRecord(BaseModel):
    episode_id: str
    channel: ChannelKey
    mp4_sha256: str
    youtube_video_id: str
    youtube_url: str
    title: str
    privacy_status: str
    publish_at: str | None = None
    uploaded_at: str = Field(default_factory=_utc_now_iso)
    drive_folder_id: str = ""
    pinned_comment_text: str = ""
    comment_id: str = ""
    comment_status: str = "none"  # none | posted | pending_publish | failed
    channel_id: str = ""
    channel_title: str = ""


class YouTubeUploadLedger(BaseModel):
    schema_version: str = "1.0"
    updated_at: str = Field(default_factory=_utc_now_iso)
    drive_ledger_file_id: str = ""
    records: list[YouTubeUploadRecord] = Field(default_factory=list)

    def find_duplicate(
        self,
        channel: ChannelKey,
        episode_id: str,
        mp4_sha256: str = "",
    ) -> YouTubeUploadRecord | None:
        ep_norm = episode_id.strip().lower()
        sha_norm = mp4_sha256.strip().lower()
        for rec in self.records:
            if rec.channel != channel:
                continue
            if rec.episode_id.strip().lower() == ep_norm:
                return rec
            if sha_norm and rec.mp4_sha256.strip().lower() == sha_norm:
                return rec
        return None

    def occupied_dates(self, channels: tuple[ChannelKey, ...], tz_name: str = "Asia/Seoul") -> set[date]:
        tz = ZoneInfo(tz_name)
        dates: set[date] = set()
        for rec in self.records:
            if rec.channel not in channels or not rec.publish_at:
                continue
            try:
                dt = datetime.fromisoformat(rec.publish_at.replace("Z", "+00:00"))
                dates.add(dt.astimezone(tz).date())
            except ValueError:
                continue
        return dates

    def occupied_slots(
        self, channels: tuple[ChannelKey, ...], tz_name: str = "Asia/Seoul"
    ) -> set[tuple[date, int, int]]:
        """Return occupied `(date, hour, minute)` slots for `channels` in `tz_name`."""
        tz = ZoneInfo(tz_name)
        slots: set[tuple[date, int, int]] = set()
        for rec in self.records:
            if rec.channel not in channels or not rec.publish_at:
                continue
            try:
                dt = datetime.fromisoformat(rec.publish_at.replace("Z", "+00:00")).astimezone(tz)
                slots.add((dt.date(), dt.hour, dt.minute))
            except ValueError:
                continue
        return slots

    def upsert_record(self, rec: YouTubeUploadRecord) -> None:
        self.records = [
            r
            for r in self.records
            if not (r.channel == rec.channel and r.episode_id.lower() == rec.episode_id.lower())
        ]
        self.records.append(rec)
        self.updated_at = _utc_now_iso()


def load_ledger(ledger_path: Path) -> YouTubeUploadLedger:
    if not ledger_path.exists():
        return YouTubeUploadLedger()
    return YouTubeUploadLedger.model_validate_json(ledger_path.read_text(encoding="utf-8"))


def save_ledger(ledger: YouTubeUploadLedger, ledger_path: Path) -> Path:
    ledger.updated_at = _utc_now_iso()
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(
        json.dumps(ledger.model_dump(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return ledger_path


def _find_drive_ledger_file_id(parent_folder_id: str, filename: str) -> str:
    from shorts_v2.youtube.drive_api import GoogleDriveApiClient, should_use_drive_rest_api

    if should_use_drive_rest_api():
        client = GoogleDriveApiClient()
        for entry in client.list_folder(parent_folder_id):
            if isinstance(entry, dict) and str(entry.get("name", "")).strip() == filename:
                return str(entry.get("id", "")).strip()
        return ""

    ls_proc = subprocess.run(
        ["gdrive", "readonly", "ls", parent_folder_id, "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if ls_proc.returncode != 0:
        return ""
    raw = (ls_proc.stdout or "").strip()
    if raw.startswith("["):
        try:
            for entry in json.loads(raw):
                if isinstance(entry, dict) and str(entry.get("name", "")).strip() == filename:
                    return str(entry.get("id", "")).strip()
        except json.JSONDecodeError:
            return ""
    for line in raw.splitlines():
        if filename in line:
            m = re.match(r"^([A-Za-z0-9_-]{15,})\s+", line.strip())
            if m:
                return m.group(1)
    return ""


def pull_ledger_from_drive(
    ledger_path: Path,
    parent_folder_id: str,
) -> YouTubeUploadLedger:
    """Pull `youtube_upload_ledger.json` from Google Drive and merge with local ledger."""
    local_ledger = load_ledger(ledger_path)
    if not parent_folder_id.strip():
        return local_ledger
    file_id = local_ledger.drive_ledger_file_id.strip() or _find_drive_ledger_file_id(
        parent_folder_id.strip(), ledger_path.name
    )
    if not file_id:
        return local_ledger

    tmp_path = ledger_path.with_suffix(".drive_tmp.json")
    from shorts_v2.youtube.drive_api import GoogleDriveApiClient, should_use_drive_rest_api

    if should_use_drive_rest_api():
        try:
            GoogleDriveApiClient().download_file(file_id, tmp_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            return local_ledger
    else:
        dl = subprocess.run(
            ["gdrive", "readonly", "download", file_id, "-o", str(tmp_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if dl.returncode != 0 or not tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
            return local_ledger

    try:
        remote_ledger = load_ledger(tmp_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        return local_ledger
    finally:
        tmp_path.unlink(missing_ok=True)

    # Start from remote and merge any local records not yet in remote (prefer posted comments)
    merged = remote_ledger
    merged.drive_ledger_file_id = file_id
    for loc in local_ledger.records:
        existing = merged.find_duplicate(channel=loc.channel, episode_id=loc.episode_id)
        if existing is None:
            merged.upsert_record(loc)
        elif existing.comment_status != "posted" and loc.comment_status == "posted":
            merged.upsert_record(loc)
    save_ledger(merged, ledger_path)
    return merged


def sync_ledger_to_drive(
    ledger: YouTubeUploadLedger,
    ledger_path: Path,
    parent_folder_id: str,
) -> str:
    """Persist ledger in place on Google Drive (zero duplicates via API PATCH or gdrive mutate update)."""
    save_ledger(ledger, ledger_path)
    if not parent_folder_id.strip():
        return ledger.drive_ledger_file_id

    file_id = ledger.drive_ledger_file_id.strip() or _find_drive_ledger_file_id(
        parent_folder_id.strip(), ledger_path.name
    )

    from shorts_v2.youtube.drive_api import GoogleDriveApiClient, should_use_drive_rest_api

    if should_use_drive_rest_api():
        client = GoogleDriveApiClient()
        if file_id:
            updated_id = client.update_file(file_id, ledger_path)
            ledger.drive_ledger_file_id = updated_id or file_id
            save_ledger(ledger, ledger_path)
            return ledger.drive_ledger_file_id
        new_id = client.upload_file(ledger_path, parent_folder_id.strip())
        if new_id:
            ledger.drive_ledger_file_id = new_id
            save_ledger(ledger, ledger_path)
        return ledger.drive_ledger_file_id

    if file_id:
        upd = subprocess.run(
            ["gdrive", "mutate", "update", file_id, str(ledger_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if upd.returncode == 0:
            ledger.drive_ledger_file_id = file_id
            save_ledger(ledger, ledger_path)
            return file_id

    up = subprocess.run(
        ["gdrive", "mutate", "upload", str(ledger_path), "--parent", parent_folder_id],
        capture_output=True,
        text=True,
        check=False,
    )
    if up.returncode == 0:
        m = re.search(r"ID:\s*([A-Za-z0-9_-]+)", up.stdout)
        if m:
            ledger.drive_ledger_file_id = m.group(1)
            save_ledger(ledger, ledger_path)
            return ledger.drive_ledger_file_id
    return ledger.drive_ledger_file_id


def parse_hhmm(publish_time: str) -> time:
    m = re.match(r"^(\d{1,2}):(\d{2})$", (publish_time or "").strip())
    if not m:
        raise ValueError(f"시간 형식이 잘못되었습니다(`HH:MM` 필요): {publish_time}")
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise ValueError(f"유효하지 않은 시각입니다: {publish_time}")
    return time(hour=hh, minute=mm)


def parse_publish_times(publish_time: str | list[str] | tuple[str, ...]) -> list[time]:
    """Parse one or multiple comma-separated `HH:MM` publish times, sorted chronologically."""
    if isinstance(publish_time, str):
        raw_parts = [p.strip() for p in publish_time.split(",") if p.strip()]
    else:
        raw_parts = [str(p).strip() for p in publish_time if str(p).strip()]
    if not raw_parts:
        raise ValueError("최소 1개 이상의 예약 시각(`HH:MM`)이 필요합니다.")
    parsed = sorted({parse_hhmm(p) for p in raw_parts})
    return parsed


def compute_next_publish_slots(
    ledger: YouTubeUploadLedger,
    count: int,
    start_date: str | None = None,
    publish_time: str | list[str] | tuple[str, ...] = "07:30,19:00",
    tz_name: str = "Asia/Seoul",
    min_lead_minutes: int = 30,
    channels: tuple[ChannelKey, ...] = ("kr", "jp"),
    now_utc: datetime | None = None,
) -> list[str]:
    """Compute next `count` RFC 3339 publishAt slots (supports single or multiple daily HH:MM times).

    Skips any `(date, hour, minute)` slot already occupied by an uploaded scheduled video on
    `channels` and any slot less than `min_lead_minutes` in the future.
    """
    if count <= 0:
        return []
    tz = ZoneInfo(tz_name)
    time_objs = parse_publish_times(publish_time)
    now_dt = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    min_allowed = now_dt + timedelta(minutes=min_lead_minutes)

    if start_date:
        cursor = date.fromisoformat(start_date.strip())
    else:
        cursor = now_dt.date()

    occupied = ledger.occupied_slots(channels=channels, tz_name=tz_name)
    slots: list[str] = []
    guard = 0
    while len(slots) < count and guard < 3650:
        guard += 1
        for t_obj in time_objs:
            if len(slots) >= count:
                break
            candidate = datetime.combine(cursor, t_obj, tzinfo=tz)
            slot_key = (cursor, t_obj.hour, t_obj.minute)
            if candidate >= min_allowed and slot_key not in occupied:
                slots.append(candidate.isoformat())
                occupied.add(slot_key)
        cursor += timedelta(days=1)
    return slots
