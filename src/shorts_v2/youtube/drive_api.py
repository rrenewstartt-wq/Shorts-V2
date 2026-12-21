"""Lightweight Google Drive REST API v3 client for headless/CI environments (e.g. GitHub Actions).

Used automatically when `GDRIVE_REFRESH_TOKEN` is configured and `gdrive` CLI is unavailable
(or `SHORTS_V2_DRIVE_BACKEND=api`). Never prints or logs OAuth secrets or tokens.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

import httpx

from shorts_v2.youtube.oauth import GOOGLE_OAUTH_TOKEN_URL, get_oauth_client_credentials

GOOGLE_DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
GOOGLE_DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"

GDRIVE_SCOPE = "https://www.googleapis.com/auth/drive"


def should_use_drive_rest_api() -> bool:
    """Return True when headless Google Drive REST API v3 should be used instead of `gdrive` CLI."""
    forced = os.environ.get("SHORTS_V2_DRIVE_BACKEND", "").strip().lower()
    if forced == "api":
        return True
    if forced == "cli":
        return False
    has_refresh = bool(os.environ.get("GDRIVE_REFRESH_TOKEN", "").strip())
    has_cli = shutil.which("gdrive") is not None
    return has_refresh and not has_cli


def get_drive_oauth_credentials() -> tuple[str, str, str]:
    """Return `(client_id, client_secret, refresh_token)` for Google Drive REST API v3."""
    cid = os.environ.get("GDRIVE_CLIENT_ID", "").strip()
    csec = os.environ.get("GDRIVE_CLIENT_SECRET", "").strip()
    if not cid or not csec:
        cid, csec = get_oauth_client_credentials()
    rtok = os.environ.get("GDRIVE_REFRESH_TOKEN", "").strip()
    if not rtok:
        raise RuntimeError(
            "Google Drive REST API 사용에 필요한 `GDRIVE_REFRESH_TOKEN` 환경변수가 설정되어 있지 않습니다."
        )
    return cid, csec, rtok


class GoogleDriveApiClient:
    """Minimal OAuth 2.0 Google Drive API v3 client (list, download, in-place update, upload)."""

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        refresh_token: str | None = None,
        timeout_sec: float = 120.0,
    ) -> None:
        if client_id and client_secret and refresh_token:
            self._client_id = client_id
            self._client_secret = client_secret
            self._refresh_token = refresh_token
        else:
            self._client_id, self._client_secret, self._refresh_token = get_drive_oauth_credentials()
        self._timeout = timeout_sec
        self._access_token: str = ""

    def _get_access_token(self) -> str:
        if self._access_token:
            return self._access_token
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                GOOGLE_OAUTH_TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": self._refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        if resp.status_code >= 400:
            try:
                err = resp.json().get("error_description") or resp.json().get("error") or resp.text[:200]
            except Exception:
                err = resp.text[:200]
            raise RuntimeError(f"Google Drive OAuth 토큰 갱신 실패 (HTTP {resp.status_code}): {err}")
        tok = str(resp.json().get("access_token", "")).strip()
        if not tok:
            raise RuntimeError("Google Drive OAuth 응답에 access_token이 없습니다.")
        self._access_token = tok
        return tok

    def _auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._get_access_token()}"}

    def list_folder(self, folder_id: str) -> list[dict[str, Any]]:
        """List all non-trashed direct children inside `folder_id` (paginated)."""
        fid = folder_id.strip()
        if not fid:
            return []
        files: list[dict[str, Any]] = []
        page_token: str | None = None
        with httpx.Client(timeout=self._timeout) as client:
            while True:
                params: dict[str, Any] = {
                    "q": f"'{fid}' in parents and trashed = false",
                    "fields": "nextPageToken,files(id,name,mimeType,modifiedTime)",
                    "pageSize": 1000,
                    "supportsAllDrives": "true",
                    "includeItemsFromAllDrives": "true",
                }
                if page_token:
                    params["pageToken"] = page_token
                resp = client.get(GOOGLE_DRIVE_FILES_URL, headers=self._auth_headers(), params=params)
                if resp.status_code >= 400:
                    raise RuntimeError(
                        f"Google Drive 폴더 조회 실패 ({fid}, HTTP {resp.status_code}): {resp.text[:240]}"
                    )
                data = resp.json()
                files.extend(data.get("files") or [])
                page_token = data.get("nextPageToken")
                if not page_token:
                    break
        return files

    def download_file(self, file_id: str, out_path: Path) -> Path:
        """Stream-download `file_id` from Google Drive to `out_path`."""
        out_path.parent.mkdir(parents=True, exist_ok=True)
        url = f"{GOOGLE_DRIVE_FILES_URL}/{file_id.strip()}"
        with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
            with client.stream(
                "GET",
                url,
                headers=self._auth_headers(),
                params={"alt": "media", "supportsAllDrives": "true"},
            ) as resp:
                if resp.status_code >= 400:
                    body = resp.read().decode("utf-8", errors="replace")[:240]
                    raise RuntimeError(
                        f"Google Drive 파일 다운로드 실패 ({file_id}, HTTP {resp.status_code}): {body}"
                    )
                with out_path.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                        if chunk:
                            fh.write(chunk)
        return out_path

    def update_file(self, file_id: str, local_path: Path, mime_type: str = "application/json") -> str:
        """Update an existing Drive file's binary content in place (zero duplicates)."""
        url = f"{GOOGLE_DRIVE_UPLOAD_URL}/{file_id.strip()}"
        headers = {
            **self._auth_headers(),
            "Content-Type": mime_type,
        }
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.patch(
                url,
                headers=headers,
                params={"uploadType": "media", "supportsAllDrives": "true"},
                content=local_path.read_bytes(),
            )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Google Drive 파일 인플레이스 업데이트 실패 ({file_id}, HTTP {resp.status_code}): {resp.text[:240]}"
            )
        return str(resp.json().get("id", file_id)).strip()

    def create_folder(self, folder_name: str, parent_folder_id: str) -> str:
        """Create or reuse an existing subfolder `folder_name` directly inside `parent_folder_id`."""
        target_name = folder_name.strip()
        parent_id = parent_folder_id.strip()
        for entry in self.list_folder(parent_id):
            if (
                isinstance(entry, dict)
                and entry.get("mimeType") == "application/vnd.google-apps.folder"
                and str(entry.get("name", "")).strip() == target_name
            ):
                existing_id = str(entry.get("id", "")).strip()
                if existing_id:
                    return existing_id

        payload = {
            "name": target_name,
            "mimeType": "application/vnd.google-apps.folder",
            "parents": [parent_id],
        }
        headers = {
            **self._auth_headers(),
            "Content-Type": "application/json; charset=UTF-8",
        }
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                GOOGLE_DRIVE_FILES_URL,
                headers=headers,
                params={"supportsAllDrives": "true"},
                json=payload,
            )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Google Drive 폴더 생성 실패 ({target_name}, HTTP {resp.status_code}): {resp.text[:240]}"
            )
        fid = str(resp.json().get("id", "")).strip()
        if not fid:
            raise RuntimeError(f"Google Drive 폴더 생성 응답에 id가 없습니다 ({target_name}).")
        return fid

    def upload_file(
        self,
        local_path: Path,
        parent_folder_id: str,
        mime_type: str = "application/octet-stream",
    ) -> str:
        """Upload a new file into `parent_folder_id` using multipart upload and return its Drive file ID."""
        boundary = "shorts_v2_drive_boundary_7f9a2c"
        meta_json = json.dumps(
            {"name": local_path.name, "parents": [parent_folder_id.strip()]},
            ensure_ascii=False,
        ).encode("utf-8")
        file_bytes = local_path.read_bytes()
        body = (
            f"--{boundary}\r\n"
            f"Content-Type: application/json; charset=UTF-8\r\n\r\n"
        ).encode("utf-8") + meta_json + (
            f"\r\n--{boundary}\r\n"
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8") + file_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

        headers = {
            **self._auth_headers(),
            "Content-Type": f"multipart/related; boundary={boundary}",
        }
        with httpx.Client(timeout=max(self._timeout, 300.0)) as client:
            resp = client.post(
                GOOGLE_DRIVE_UPLOAD_URL,
                headers=headers,
                params={"uploadType": "multipart", "supportsAllDrives": "true"},
                content=body,
            )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Google Drive 파일 업로드 실패 ({local_path.name}, HTTP {resp.status_code}): {resp.text[:240]}"
            )
        return str(resp.json().get("id", "")).strip()

    def upsert_file(
        self,
        local_path: Path,
        parent_folder_id: str,
        mime_type: str = "application/octet-stream",
    ) -> str:
        """Upload `local_path` into `parent_folder_id`, updating in place if a file with the same name exists."""
        for entry in self.list_folder(parent_folder_id):
            if isinstance(entry, dict) and str(entry.get("name", "")).strip() == local_path.name:
                existing_id = str(entry.get("id", "")).strip()
                if existing_id:
                    return self.update_file(existing_id, local_path, mime_type=mime_type)
        return self.upload_file(local_path, parent_folder_id, mime_type=mime_type)
