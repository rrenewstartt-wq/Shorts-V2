"""Tests for Reddit JSON/RSS sourcing, viral velocity scoring, agency blocklist, and dedup ledger."""

from __future__ import annotations

from pathlib import Path

from shorts_v2.config import AppConfig
from shorts_v2.models import RedditCandidate
from shorts_v2.sourcing.reddit import (
    HistoryLedger,
    compute_viral_score,
    parse_reddit_listing_json,
    parse_reddit_rss,
)
from shorts_v2.sourcing.risk_guard import assess_candidate_risk


def test_viral_score_prefers_high_velocity_optimal_duration() -> None:
    now = 1_750_000_000.0
    strong = compute_viral_score(
        score=28_000,
        upvote_ratio=0.96,
        num_comments=1_200,
        created_utc=now - 3600 * 6,
        duration_sec=22.0,
        subreddit="Unexpected",
        now_utc=now,
    )
    weak = compute_viral_score(
        score=1_600,
        upvote_ratio=0.81,
        num_comments=25,
        created_utc=now - 3600 * 120,
        duration_sec=75.0,
        subreddit="videos",
        now_utc=now,
    )
    assert strong > weak + 35.0


def test_risk_guard_blocks_licensing_agencies_and_nsfw(test_cfg: AppConfig) -> None:
    agency_cand = RedditCandidate(
        id="vh1",
        subreddit="Unexpected",
        title="Crazy prank clip via ViralHog",
        author="viralhog_official",
        permalink="https://www.reddit.com/r/Unexpected/comments/vh1/",
        url="https://v.redd.it/abc",
        domain="v.redd.it",
    )
    res = assess_candidate_risk(agency_cand, test_cfg.sourcing.agency_blocklist)
    assert not res.approved
    assert res.level == "high"
    assert "viralhog" in res.matched_agencies

    nsfw_cand = RedditCandidate(
        id="nsfw1",
        subreddit="funny",
        title="Wild party trick",
        author="normal_user",
        permalink="https://www.reddit.com/r/funny/comments/nsfw1/",
        url="https://v.redd.it/xyz",
        over_18=True,
    )
    nsfw_res = assess_candidate_risk(nsfw_cand, test_cfg.sourcing.agency_blocklist, allow_nsfw=False)
    assert not nsfw_res.approved
    assert nsfw_res.level == "high"


def test_parse_reddit_listing_json_extracts_video_and_permission_dm(test_cfg: AppConfig) -> None:
    now = 1_750_000_000.0
    payload = {
        "data": {
            "children": [
                {
                    "data": {
                        "id": "abc123",
                        "subreddit": "Unexpected",
                        "title": "Rookie carpenter shocks veteran crew",
                        "author": "woodworker_dan",
                        "permalink": "/r/Unexpected/comments/abc123/rookie/",
                        "url": "https://v.redd.it/abc123",
                        "domain": "v.redd.it",
                        "score": 19500,
                        "upvote_ratio": 0.95,
                        "num_comments": 540,
                        "created_utc": now - 7200,
                        "over_18": False,
                        "secure_media": {
                            "reddit_video": {
                                "fallback_url": "https://v.redd.it/abc123/DASH_720.mp4",
                                "duration": 24,
                                "has_audio": True,
                            }
                        },
                    }
                },
                {
                    "data": {
                        "id": "jukin99",
                        "subreddit": "funny",
                        "title": "Licensed by JukinMedia fail",
                        "author": "clip_reposter",
                        "permalink": "/r/funny/comments/jukin99/fail/",
                        "url": "https://v.redd.it/jukin99",
                        "domain": "v.redd.it",
                        "score": 40000,
                        "upvote_ratio": 0.92,
                        "num_comments": 300,
                        "created_utc": now - 3600,
                        "secure_media": {
                            "reddit_video": {
                                "fallback_url": "https://v.redd.it/jukin99/DASH_720.mp4",
                                "duration": 18,
                                "has_audio": True,
                            }
                        },
                    }
                },
            ]
        }
    }

    items = parse_reddit_listing_json(payload, test_cfg, now_utc=now)
    assert len(items) == 2
    good = next(i for i in items if i.id == "abc123")
    bad = next(i for i in items if i.id == "jukin99")

    assert good.risk.approved is True
    assert good.audio_url == "https://v.redd.it/abc123/DASH_AUDIO_128.mp4"
    assert "u/woodworker_dan" in good.risk.permission_message_en
    assert bad.risk.approved is False


def test_parse_reddit_rss_fallback(test_cfg: AppConfig) -> None:
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>t3_rss777</id>
        <title>Cat defeats automatic feeder</title>
        <link href="https://www.reddit.com/r/Unexpected/comments/rss777/cat/" />
        <author><name>/u/cat_owner</name></author>
      </entry>
    </feed>"""
    items = parse_reddit_rss(xml, "Unexpected", test_cfg)
    assert len(items) == 1
    assert items[0].id == "rss777"
    assert items[0].author == "cat_owner"


def test_history_ledger_deduplicates(tmp_path: Path) -> None:
    ledger = HistoryLedger(tmp_path / "history.json")
    assert not ledger.contains("post_1")
    ledger.mark_processed("post_1")
    reloaded = HistoryLedger(tmp_path / "history.json")
    assert reloaded.contains("post_1")
