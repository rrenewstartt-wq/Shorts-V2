"""Reddit viral humor sourcing client (OAuth + Public JSON + RSS fallback) and downloader."""

from __future__ import annotations

import json
import math
import os
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx

from shorts_v2.config import AppConfig
from shorts_v2.models import RedditCandidate
from shorts_v2.sourcing.risk_guard import assess_candidate_risk
from shorts_v2.utils.media import probe_media, run_ffmpeg

COMEDY_SUBREDDIT_BONUS: dict[str, float] = {
    "unexpected": 1.18,
    "contagiouslaughter": 1.16,
    "watchpeopledieinside": 1.15,
    "instant_regret": 1.12,
    "funny": 1.10,
    "whatcouldgowrong": 1.10,
    "nonononoyes": 1.08,
    "yesyesyesno": 1.10,
    "animalsbeingderps": 1.06,
    "mademesmile": 1.04,
}


def compute_viral_score(
    score: int,
    upvote_ratio: float,
    num_comments: int,
    created_utc: float,
    duration_sec: float,
    subreddit: str,
    now_utc: float | None = None,
) -> float:
    """Rank humor clips by engagement velocity, ratio, comment buzz, and Shorts duration fit."""
    now = now_utc if now_utc is not None else time.time()
    age_hours = max(1.0, (now - created_utc) / 3600.0) if created_utc > 0 else 24.0
    velocity = score / (age_hours**0.65)
    base_pop = math.log10(max(10, score)) * 18.0
    vel_score = math.log10(max(1.0, velocity + 1.0)) * 22.0
    ratio_score = max(0.0, upvote_ratio - 0.5) * 35.0
    comment_score = min(15.0, math.log10(max(1, num_comments + 1)) * 4.5)

    # Optimal Shorts source length: 12-38s (tight setup + twist)
    if 12.0 <= duration_sec <= 38.0:
        dur_bonus = 10.0
    elif 7.0 <= duration_sec <= 55.0:
        dur_bonus = 5.0
    else:
        dur_bonus = -10.0

    sub_mult = COMEDY_SUBREDDIT_BONUS.get(subreddit.lower(), 1.0)
    total = (base_pop + vel_score + ratio_score + comment_score + dur_bonus) * sub_mult
    return round(total, 2)


def _extract_reddit_video(post: dict[str, Any]) -> tuple[str | None, str | None, float, bool]:
    """Extract video URL, fallback audio URL, duration, and audio flag from Reddit JSON post."""
    media = post.get("secure_media") or post.get("media") or {}
    rv = media.get("reddit_video") if isinstance(media, dict) else None

    # Check crosspost parent if main post has no direct reddit_video
    if not rv and post.get("crosspost_parent_list"):
        parent = post["crosspost_parent_list"][0]
        p_media = parent.get("secure_media") or parent.get("media") or {}
        rv = p_media.get("reddit_video") if isinstance(p_media, dict) else None

    if not rv or not isinstance(rv, dict):
        return None, None, 0.0, False

    fallback_url = rv.get("fallback_url")
    duration = float(rv.get("duration") or 0.0)
    has_audio = bool(rv.get("has_audio", True))
    audio_url = None
    if fallback_url and "DASH_" in fallback_url:
        base = fallback_url.rsplit("/", 1)[0]
        audio_url = f"{base}/DASH_AUDIO_128.mp4"
    return fallback_url, audio_url, duration, has_audio


def parse_reddit_listing_json(
    payload: dict[str, Any],
    cfg: AppConfig,
    now_utc: float | None = None,
) -> list[RedditCandidate]:
    """Parse a Reddit listing JSON response into scored & risk-screened RedditCandidate items."""
    children = payload.get("data", {}).get("children", [])
    results: list[RedditCandidate] = []
    for item in children:
        post = item.get("data", {})
        if not post or post.get("stickied") or post.get("promoted"):
            continue
        video_url, audio_url, duration, has_audio = _extract_reddit_video(post)
        if not video_url:
            continue

        score = int(post.get("score") or 0)
        upvote_ratio = float(post.get("upvote_ratio") or 0.0)
        num_comments = int(post.get("num_comments") or 0)
        created_utc = float(post.get("created_utc") or 0.0)
        subreddit = str(post.get("subreddit") or "")
        permalink = f"https://www.reddit.com{post.get('permalink', '')}"

        cand = RedditCandidate(
            id=str(post.get("id", "")),
            subreddit=subreddit,
            title=str(post.get("title", "")).strip(),
            author=str(post.get("author", "")),
            permalink=permalink,
            url=str(post.get("url") or permalink),
            video_url=video_url,
            audio_url=audio_url,
            thumbnail_url=post.get("thumbnail")
            if str(post.get("thumbnail", "")).startswith("http")
            else None,
            score=score,
            upvote_ratio=upvote_ratio,
            num_comments=num_comments,
            created_utc=created_utc,
            duration_sec=duration,
            over_18=bool(post.get("over_18", False)),
            has_audio=has_audio,
            domain=str(post.get("domain") or ""),
            viral_score=compute_viral_score(
                score=score,
                upvote_ratio=upvote_ratio,
                num_comments=num_comments,
                created_utc=created_utc,
                duration_sec=duration,
                subreddit=subreddit,
                now_utc=now_utc,
            ),
        )
        cand.risk = assess_candidate_risk(
            cand,
            agency_blocklist=cfg.sourcing.agency_blocklist,
            allow_nsfw=cfg.sourcing.allow_nsfw,
            channel_name=cfg.channel.name,
            channel_handle=cfg.channel.handle,
            mega_creator_blocklist=cfg.sourcing.mega_creator_blocklist,
            broadcast_blocklist=cfg.sourcing.broadcast_blocklist,
            max_creator_followers=cfg.sourcing.max_creator_followers,
        )
        results.append(cand)
    return results


def parse_reddit_rss(xml_text: str, subreddit: str, cfg: AppConfig) -> list[RedditCandidate]:
    """Fallback parser for Reddit Atom/RSS feeds when unauthenticated JSON is rate-limited."""
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(xml_text)
    items: list[RedditCandidate] = []
    for entry in root.findall("atom:entry", ns):
        entry_id = (entry.findtext("atom:id", default="", namespaces=ns) or "").replace("t3_", "")
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        link_el = entry.find("atom:link", ns)
        permalink = link_el.attrib.get("href", "") if link_el is not None else ""
        author_el = entry.find("atom:author/atom:name", ns)
        author = (author_el.text or "").replace("/u/", "") if author_el is not None else ""
        if not entry_id or not permalink:
            continue
        cand = RedditCandidate(
            id=entry_id,
            subreddit=subreddit,
            title=title,
            author=author,
            permalink=permalink,
            url=permalink,
            viral_score=50.0,
        )
        cand.risk = assess_candidate_risk(
            cand,
            agency_blocklist=cfg.sourcing.agency_blocklist,
            allow_nsfw=cfg.sourcing.allow_nsfw,
            channel_name=cfg.channel.name,
            channel_handle=cfg.channel.handle,
            mega_creator_blocklist=cfg.sourcing.mega_creator_blocklist,
            broadcast_blocklist=cfg.sourcing.broadcast_blocklist,
            max_creator_followers=cfg.sourcing.max_creator_followers,
        )
        items.append(cand)
    return items


class HistoryLedger:
    """Tracks already-processed Reddit post IDs to prevent duplicate Shorts."""

    def __init__(self, ledger_path: Path) -> None:
        self.path = ledger_path
        self._ids: set[str] = set()
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._ids = set(data.get("processed_ids", []))
            except Exception:
                self._ids = set()

    def contains(self, post_id: str) -> bool:
        return post_id in self._ids

    def mark_processed(self, post_id: str) -> None:
        self._ids.add(post_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"processed_ids": sorted(self._ids)}, indent=2),
            encoding="utf-8",
        )


class RedditSourcer:
    """Fetches, filters, ranks, and downloads viral comedy clips from Reddit."""

    def __init__(self, cfg: AppConfig, timeout_sec: float = 15.0) -> None:
        self.cfg = cfg
        self.timeout_sec = timeout_sec
        self.user_agent = os.getenv(
            "REDDIT_USER_AGENT",
            "ShortsV2/0.1 (Korean Commentary Shorts Pipeline)",
        )
        self.ledger = HistoryLedger(cfg.workspace_dir / "history.json")
        self._oauth_token: str | None = None

    def _get_oauth_token(self) -> str | None:
        if self._oauth_token:
            return self._oauth_token
        client_id = os.getenv("REDDIT_CLIENT_ID", "").strip()
        client_secret = os.getenv("REDDIT_CLIENT_SECRET", "").strip()
        if not client_id or not client_secret:
            return None
        resp = httpx.post(
            "https://www.reddit.com/api/v1/access_token",
            auth=(client_id, client_secret),
            data={"grant_type": "client_credentials"},
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout_sec,
        )
        resp.raise_for_status()
        self._oauth_token = resp.json().get("access_token")
        return self._oauth_token

    def fetch_subreddit(
        self,
        subreddit: str,
        sort: str | None = None,
        time_filter: str | None = None,
        limit: int | None = None,
    ) -> list[RedditCandidate]:
        sort = sort or self.cfg.sourcing.sort
        time_filter = time_filter or self.cfg.sourcing.time_filter
        limit = limit or self.cfg.sourcing.limit_per_subreddit

        token = self._get_oauth_token()
        params: dict[str, Any] = {"limit": limit, "raw_json": 1}
        if sort == "top":
            params["t"] = time_filter

        if token:
            url = f"https://oauth.reddit.com/r/{subreddit}/{sort}.json"
            headers = {
                "Authorization": f"Bearer {token}",
                "User-Agent": self.user_agent,
            }
        else:
            url = f"https://www.reddit.com/r/{subreddit}/{sort}.json"
            headers = {"User-Agent": self.user_agent}

        resp = httpx.get(url, params=params, headers=headers, timeout=self.timeout_sec, follow_redirects=True)
        if resp.status_code == 200:
            return parse_reddit_listing_json(resp.json(), self.cfg)

        # Fallback to Atom RSS if public JSON returns 403/429
        rss_url = f"https://www.reddit.com/r/{subreddit}/{sort}/.rss"
        rss_resp = httpx.get(
            rss_url,
            params={"t": time_filter} if sort == "top" else None,
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout_sec,
            follow_redirects=True,
        )
        if rss_resp.status_code == 200:
            return parse_reddit_rss(rss_resp.text, subreddit, self.cfg)

        raise RuntimeError(
            f"Reddit fetch failed for r/{subreddit} (JSON HTTP {resp.status_code}, RSS HTTP {rss_resp.status_code}). "
            "Set REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET in .env for authenticated OAuth access."
        )

    def discover(
        self,
        subreddits: list[str] | None = None,
        top_n: int = 10,
        skip_processed: bool = True,
        approved_only: bool = True,
    ) -> list[RedditCandidate]:
        subs = subreddits or self.cfg.sourcing.subreddits
        all_candidates: list[RedditCandidate] = []
        errors: list[str] = []

        for sub in subs:
            try:
                batch = self.fetch_subreddit(sub)
                all_candidates.extend(batch)
            except Exception as exc:
                errors.append(f"r/{sub}: {exc}")

        if not all_candidates and errors:
            raise RuntimeError("All subreddit fetches failed:\n" + "\n".join(errors))

        filtered: list[RedditCandidate] = []
        seen_ids: set[str] = set()
        for c in all_candidates:
            if c.id in seen_ids:
                continue
            seen_ids.add(c.id)
            if skip_processed and self.ledger.contains(c.id):
                continue
            if approved_only and not c.risk.approved:
                continue
            if c.score and c.score < self.cfg.sourcing.min_upvotes:
                continue
            if c.upvote_ratio and c.upvote_ratio < self.cfg.sourcing.min_upvote_ratio:
                continue
            if c.duration_sec > 0 and not (
                self.cfg.sourcing.min_duration_sec
                <= c.duration_sec
                <= self.cfg.sourcing.max_duration_sec
            ):
                continue
            if self.cfg.sourcing.require_audio and not c.has_audio:
                continue
            filtered.append(c)

        filtered.sort(key=lambda c: c.viral_score, reverse=True)
        return filtered[:top_n]

    def download_candidate(
        self,
        candidate: RedditCandidate,
        dest_dir: Path,
    ) -> Path:
        """Download Reddit clip with audio using yt-dlp, falling back to direct DASH muxing."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        output_mp4 = dest_dir / f"{candidate.id}_source.mp4"

        # 1) Primary: yt-dlp (automatically handles v.redd.it DASH video + audio merge)
        target_url = candidate.permalink or candidate.url
        ytdlp_cmd = [
            "yt-dlp",
            "--no-playlist",
            "-f",
            "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/best",
            "--merge-output-format",
            "mp4",
            "-o",
            str(output_mp4),
            target_url,
        ]
        proc = subprocess.run(ytdlp_cmd, capture_output=True, text=True)
        if proc.returncode == 0 and output_mp4.exists():
            probe = probe_media(output_mp4)
            candidate.duration_sec = probe.duration_sec
            candidate.has_audio = probe.has_audio
            candidate.local_video_path = str(output_mp4.resolve())
            return output_mp4

        # 2) Fallback: direct Reddit DASH video + audio stream download & FFmpeg mux
        if not candidate.video_url:
            raise RuntimeError(
                f"yt-dlp failed ({proc.stderr.strip()}) and no fallback video_url available for {candidate.id}"
            )

        raw_v = dest_dir / f"{candidate.id}_video.mp4"
        raw_a = dest_dir / f"{candidate.id}_audio.mp4"
        with httpx.Client(headers={"User-Agent": self.user_agent}, follow_redirects=True, timeout=30.0) as client:
            v_resp = client.get(candidate.video_url)
            v_resp.raise_for_status()
            raw_v.write_bytes(v_resp.content)

            has_audio = False
            if candidate.audio_url:
                for audio_candidate_url in (
                    candidate.audio_url,
                    candidate.audio_url.replace("DASH_AUDIO_128.mp4", "DASH_audio.mp4"),
                    candidate.audio_url.replace("DASH_AUDIO_128.mp4", "DASH_AUDIO_64.mp4"),
                ):
                    a_resp = client.get(audio_candidate_url)
                    if a_resp.status_code == 200 and len(a_resp.content) > 1024:
                        raw_a.write_bytes(a_resp.content)
                        has_audio = True
                        break

        if has_audio and raw_a.exists():
            run_ffmpeg(
                [
                    "-y",
                    "-i",
                    str(raw_v),
                    "-i",
                    str(raw_a),
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(output_mp4),
                ]
            )
            raw_v.unlink(missing_ok=True)
            raw_a.unlink(missing_ok=True)
        else:
            raw_v.rename(output_mp4)

        probe = probe_media(output_mp4)
        candidate.duration_sec = probe.duration_sec
        candidate.has_audio = probe.has_audio
        candidate.local_video_path = str(output_mp4.resolve())
        return output_mp4
