"""OAuth 2.0 token lifecycle and strict channel identity guard for YouTube Data API v3.

Never prints or logs client secrets or refresh/access tokens.
"""

from __future__ import annotations

import os
from typing import Literal
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from pydantic import BaseModel

GOOGLE_OAUTH_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
YOUTUBE_CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"

YOUTUBE_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube.readonly",
)

ChannelKey = Literal["kr", "jp"]

CHANNEL_REFRESH_ENV_MAP: dict[str, str] = {
    "kr": "YOUTUBE_KR_REFRESH_TOKEN",
    "jp": "YOUTUBE_JP_REFRESH_TOKEN",
}


class AuthenticatedChannel(BaseModel):
    channel_id: str
    title: str
    custom_url: str = ""


class ChannelCredentialStatus(BaseModel):
    channel: ChannelKey
    client_id_set: bool
    client_secret_set: bool
    refresh_token_env: str
    refresh_token_set: bool
    ready: bool


def get_oauth_client_credentials() -> tuple[str, str]:
    """Read OAuth 2.0 client ID and client secret from environment variables."""
    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise RuntimeError(
            "YOUTUBE_CLIENT_ID 또는 YOUTUBE_CLIENT_SECRET 환경변수가 설정되어 있지 않습니다."
        )
    return client_id, client_secret


def get_channel_refresh_token(channel: ChannelKey, env_var_override: str | None = None) -> str:
    """Read channel-specific refresh token strictly separated between KR and JP channels."""
    env_name = (env_var_override or CHANNEL_REFRESH_ENV_MAP[channel]).strip()
    token = os.environ.get(env_name, "").strip()
    if not token:
        raise RuntimeError(
            f"{channel.upper()} 채널용 Refresh Token 환경변수(`{env_name}`)가 설정되어 있지 않습니다. "
            f"OAuth 2.0 승인 후 `{env_name}`을 등록하세요."
        )
    return token


def get_channel_credential_status(
    channel: ChannelKey, env_var_override: str | None = None
) -> ChannelCredentialStatus:
    """Return boolean-only credential readiness status (never reveals secret values)."""
    env_name = (env_var_override or CHANNEL_REFRESH_ENV_MAP[channel]).strip()
    cid_ok = bool(os.environ.get("YOUTUBE_CLIENT_ID", "").strip())
    csec_ok = bool(os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip())
    rt_ok = bool(os.environ.get(env_name, "").strip())
    return ChannelCredentialStatus(
        channel=channel,
        client_id_set=cid_ok,
        client_secret_set=csec_ok,
        refresh_token_env=env_name,
        refresh_token_set=rt_ok,
        ready=cid_ok and csec_ok and rt_ok,
    )


def build_oauth_authorize_url(
    client_id: str,
    redirect_uri: str = "http://localhost",
    scopes: tuple[str, ...] = YOUTUBE_SCOPES,
    state: str = "",
) -> str:
    """Build official Google OAuth 2.0 authorization URL requesting an offline refresh_token."""
    params = {
        "client_id": client_id.strip(),
        "redirect_uri": redirect_uri.strip(),
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "consent select_account",
        "include_granted_scopes": "true",
    }
    if state:
        params["state"] = state
    return f"{GOOGLE_OAUTH_AUTH_URL}?{urlencode(params)}"


def extract_auth_code(code_or_url: str) -> str:
    """Accept either a raw OAuth authorization code or a full redirected callback URL."""
    raw = (code_or_url or "").strip()
    if not raw:
        raise ValueError("인증 코드 또는 리디렉션 URL이 비어 있습니다.")
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urlparse(raw)
        qs = parse_qs(parsed.query)
        if "error" in qs:
            raise ValueError(f"Google OAuth 승인 거부/오류: {qs['error'][0]}")
        codes = qs.get("code")
        if not codes or not codes[0].strip():
            raise ValueError("리디렉션 URL에서 `code` 파라미터를 찾을 수 없습니다.")
        return codes[0].strip()
    return raw


def exchange_auth_code(
    code_or_url: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str = "http://localhost",
    timeout_sec: float = 30.0,
) -> dict[str, str]:
    """Exchange a one-time OAuth authorization code for access_token + refresh_token."""
    code = extract_auth_code(code_or_url)
    payload = {
        "code": code,
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
        "redirect_uri": redirect_uri.strip(),
        "grant_type": "authorization_code",
    }
    with httpx.Client(timeout=timeout_sec) as client:
        resp = client.post(GOOGLE_OAUTH_TOKEN_URL, data=payload)
    if resp.status_code >= 400:
        err_desc = _safe_oauth_error(resp)
        raise RuntimeError(f"OAuth 코드 교환 실패 (HTTP {resp.status_code}): {err_desc}")
    data = resp.json()
    access_token = str(data.get("access_token", "")).strip()
    refresh_token = str(data.get("refresh_token", "")).strip()
    if not access_token:
        raise RuntimeError("OAuth 응답에 access_token이 누락되었습니다.")
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "scope": str(data.get("scope", "")),
        "token_type": str(data.get("token_type", "Bearer")),
    }


def refresh_access_token(
    refresh_token: str,
    client_id: str,
    client_secret: str,
    timeout_sec: float = 30.0,
) -> str:
    """Mint a short-lived YouTube API access_token using a long-lived refresh_token."""
    payload = {
        "client_id": client_id.strip(),
        "client_secret": client_secret.strip(),
        "refresh_token": refresh_token.strip(),
        "grant_type": "refresh_token",
    }
    with httpx.Client(timeout=timeout_sec) as client:
        resp = client.post(GOOGLE_OAUTH_TOKEN_URL, data=payload)
    if resp.status_code >= 400:
        err_desc = _safe_oauth_error(resp)
        raise RuntimeError(f"YouTube OAuth 토큰 갱신 실패 (HTTP {resp.status_code}): {err_desc}")
    token = str(resp.json().get("access_token", "")).strip()
    if not token:
        raise RuntimeError("YouTube OAuth 토큰 갱신 응답에 access_token이 없습니다.")
    return token


def fetch_authenticated_channel(
    access_token: str,
    timeout_sec: float = 30.0,
) -> AuthenticatedChannel:
    """Verify which YouTube channel owns the active OAuth access_token."""
    headers = {"Authorization": f"Bearer {access_token}"}
    params = {"part": "snippet", "mine": "true"}
    with httpx.Client(timeout=timeout_sec) as client:
        resp = client.get(YOUTUBE_CHANNELS_URL, headers=headers, params=params)
    if resp.status_code >= 400:
        err_desc = _safe_oauth_error(resp)
        raise RuntimeError(f"인증된 YouTube 채널 조회 실패 (HTTP {resp.status_code}): {err_desc}")
    items = resp.json().get("items") or []
    if not items:
        raise RuntimeError(
            "해당 Google 계정에 연결된 YouTube 채널이 없습니다. 브랜드 계정 선택을 확인하세요."
        )
    item = items[0]
    snippet = item.get("snippet") or {}
    return AuthenticatedChannel(
        channel_id=str(item.get("id", "")).strip(),
        title=str(snippet.get("title", "")).strip(),
        custom_url=str(snippet.get("customUrl", "")).strip(),
    )


def verify_channel_guard(
    channel_key: ChannelKey,
    auth_channel: AuthenticatedChannel,
    expected_channel_id: str = "",
    expected_channel_name: str = "",
) -> None:
    """Prevent accidental KR<->JP cross-channel uploads by validating channel ID/name."""
    exp_id = expected_channel_id.strip()
    if exp_id and auth_channel.channel_id != exp_id:
        raise RuntimeError(
            f"[채널 오업로드 차단] `{channel_key.upper()}` 설정 채널 ID(`{exp_id}`)와 "
            f"실제 OAuth 인증 채널(`{auth_channel.title}` / `{auth_channel.channel_id}`)이 일치하지 않습니다!"
        )

    exp_name = expected_channel_name.strip()
    if not exp_id and exp_name:
        norm_auth = auth_channel.title.replace(" ", "").lower()
        norm_exp = exp_name.replace(" ", "").lower()
        if norm_exp not in norm_auth and norm_auth not in norm_exp:
            # Guard specifically against KR/JP channel swap
            opposite_hints = ("ハニー", "爆笑", "jp", "japan") if channel_key == "kr" else ("허니잼", "유머", "한국")
            if any(h in norm_auth for h in opposite_hints):
                raise RuntimeError(
                    f"[한·일 채널 교차 오업로드 차단] 대상은 `{channel_key.upper()}`(`{exp_name}`)인데 "
                    f"실제 인증된 채널은 `{auth_channel.title}`(`{auth_channel.channel_id}`)입니다!"
                )


def _safe_oauth_error(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict):
            err = body.get("error")
            desc = body.get("error_description") or (
                err.get("message") if isinstance(err, dict) else ""
            )
            return f"{err}: {desc}".strip(": ")
    except Exception:
        pass
    return (resp.text or "")[:240]
