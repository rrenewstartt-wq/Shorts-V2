"""Copyright agency risk screening and creator permission message generator."""

from __future__ import annotations

import re

from shorts_v2.models import RedditCandidate, RiskAssessment

RISKY_TITLE_KEYWORDS = (
    "compilation",
    "try not to laugh",
    "best of 20",
    "tiktok compilation",
    "fail compilation",
    "blood",
    "gore",
    "graphic",
    "nsfl",
    "copyright",
)


def build_permission_message(
    author: str,
    title: str,
    permalink: str,
    channel_name: str,
    channel_handle: str,
) -> str:
    """Generate a polite English DM/message requesting permission from an original Reddit uploader."""
    clean_author = author.lstrip("u/") if author else "there"
    return (
        f"Hi u/{clean_author}!\n\n"
        f"I loved your hilarious post \"{title}\" ({permalink}).\n"
        f"I run a Korean comedy commentary YouTube Shorts channel ({channel_name} / {channel_handle}) "
        f"where I add original Korean storytelling, humorous voiceover commentary, and visual editing.\n\n"
        f"Would it be okay if I feature a transformative Korean commentary edit of your clip with full "
        f"on-screen & description credit to u/{clean_author}? If you prefer not to be featured, no worries at all!\n\n"
        f"Thanks so much!"
    )


def assess_candidate_risk(
    candidate: RedditCandidate,
    agency_blocklist: list[str],
    allow_nsfw: bool = False,
    channel_name: str = "MyChannel",
    channel_handle: str = "@mychannel",
) -> RiskAssessment:
    """Screen a candidate post for licensing agencies, NSFW content, and reupload risks."""
    reasons: list[str] = []
    matched_agencies: list[str] = []
    level = "low"
    approved = True

    haystack = " ".join(
        [
            candidate.title or "",
            candidate.author or "",
            candidate.domain or "",
            candidate.url or "",
            candidate.permalink or "",
        ]
    ).lower()

    for agency in agency_blocklist:
        token = agency.strip().lower()
        if not token:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", haystack) or token in haystack:
            matched_agencies.append(agency)

    if matched_agencies:
        level = "high"
        approved = False
        reasons.append(
            f"Licensing agency / claim aggregator detected: {', '.join(sorted(set(matched_agencies)))}"
        )

    if candidate.over_18 and not allow_nsfw:
        level = "high"
        approved = False
        reasons.append("Marked NSFW (over_18=True) — unsafe for YPP monetization")

    title_lower = (candidate.title or "").lower()
    for kw in RISKY_TITLE_KEYWORDS:
        if kw in title_lower:
            level = "high" if kw in ("gore", "nsfl", "graphic", "blood") else max(level, "medium")
            if kw in ("gore", "nsfl", "graphic", "blood"):
                approved = False
            reasons.append(f"Risky keyword in title: '{kw}'")

    if candidate.author in ("", "[deleted]", "AutoModerator"):
        if level == "low":
            level = "medium"
        reasons.append("Original uploader handle missing/deleted — verify source ownership manually")

    if candidate.domain and candidate.domain not in ("v.redd.it", "reddit.com", "i.redd.it", "local"):
        if level == "low":
            level = "medium"
        reasons.append(
            f"External host domain ({candidate.domain}) — verify no third-party watermark or agency claim"
        )

    if not reasons:
        reasons.append("Clean native post; add original Korean commentary + on-screen credit")

    permission_msg = build_permission_message(
        author=candidate.author,
        title=candidate.title,
        permalink=candidate.permalink,
        channel_name=channel_name,
        channel_handle=channel_handle,
    )

    return RiskAssessment(
        level=level,  # type: ignore[arg-type]
        approved=approved,
        reasons=reasons,
        matched_agencies=sorted(set(matched_agencies)),
        permission_message_en=permission_msg,
    )
