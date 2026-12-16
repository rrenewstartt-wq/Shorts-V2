"""Copyright agency, mega-influencer/celebrity, and broadcast-sports risk firewall for Shorts-V2.

Strict sourcing safety rules:
1. ZERO viral licensing agencies / claim aggregators (Jukin, ViralHog, Newsflare, Storyful, LADbible, etc.).
2. ZERO mega-influencers, celebrity creators, verified brand studios, or MCN channels (>= 100k followers).
3. ZERO TV broadcasts, news networks, or pro sports leagues (NBA, NFL, UFC, PSA Squash, NHK, KBS, etc.).
4. Prioritize everyday ordinary people's candid UGC moments (pets, family, everyday accidental comedy).
"""

from __future__ import annotations

import re

from shorts_v2.models import RedditCandidate, RiskAssessment

DEFAULT_AGENCY_BLOCKLIST: tuple[str, ...] = (
    "viralhog",
    "jukin",
    "jukinmedia",
    "newsflare",
    "storyful",
    "collab",
    "collabdrm",
    "ladbible",
    "unilad",
    "failarmy",
    "caters",
    "catersnews",
    "swns",
    "rumble",
    "rumbleviral",
    "afv",
    "bviral",
    "wooglobe",
    "videobible",
    "peopleareawesome",
    "thepetcollective",
    "jellysmack",
    "tmz",
    "daily_mail",
    "dailymail",
    "barcroft",
    "truly",
    "break",
    "rightster",
    "ttcreative",
    "viralpress",
    "lpe360",
    "jukinvideo",
    "licensing",
)

# Mega-influencers, global celebrity creators, MCNs, and huge media meme-farms to ALWAYS avoid
DEFAULT_MEGA_CREATOR_BLOCKLIST: tuple[str, ...] = (
    # Global / Western mega-creators & viral studios
    "mrbeast",
    "pewdiepie",
    "khabylame",
    "khaby.lame",
    "ishowspeed",
    "kaicenat",
    "loganpaul",
    "jakepaul",
    "zachking",
    "dudeperfect",
    "markrober",
    "jimmyfallon",
    "jimmykimmel",
    "stephencolbert",
    "ellen",
    "barstool",
    "barstoolsports",
    "houseofhighlights",
    "9gag",
    "pubity",
    "worldstar",
    "complex",
    "redbull",
    "gopro",
    "dodo",
    "thedodo",
    "buzzfeed",
    "insider",
    "complex",
    # Japanese mega-YouTubers / MCNs / major agencies
    "hikakin",
    "hikakintv",
    "seikin",
    "hajimesyacho",
    "fischers",
    "comdot",
    "tokaionair",
    "sushiramen",
    "issei0806",
    "junya1gou",
    "bayashi",
    "sagawa",
    "uuum",
    "vaz",
    "kiii",
    "yoshimoto",
    # Korean mega-YouTubers / comedy studios / streamers
    "chimchakman",
    "kwaktube",
    "panibottle",
    "tzuyang",
    "shortbox",
    "psickuniv",
    "workman",
    "ootb",
    "sandbox",
    "treasurehunter",
    "dia_tv",
    "woowakgood",
    "gamst",
    "ralo",
)

# Commercial TV networks, news agencies, stock footage libraries, and pro sports leagues
DEFAULT_BROADCAST_BLOCKLIST: tuple[str, ...] = (
    "nba",
    "nfl",
    "mlb",
    "nhl",
    "ufc",
    "wwe",
    "fifa",
    "uefa",
    "olympics",
    "espn",
    "foxsports",
    "skysports",
    "eurosport",
    "squashtv",
    "psasquash",
    "wimbledon",
    "atptour",
    "wtatour",
    "f1",
    "formula1",
    "motogp",
    "nhk",
    "fujitv",
    "tvasahi",
    "tbs_tv",
    "ntv",
    "tvtokyo",
    "abematv",
    "kbs",
    "mbc",
    "sbs",
    "jtbc",
    "tvn",
    "mnet",
    "cnn",
    "bbc",
    "nbc",
    "cbs",
    "abcnews",
    "foxnews",
    "reuters",
    "associatedpress",
    "gettyimages",
    "shutterstock",
    "afp",
    "netflix",
    "disney",
    "warnerbros",
    "paramount",
)

# Patterns signaling commercial studio/MCN accounts or celebrity repost channels
_STUDIO_HANDLE_RE = re.compile(
    r"(official(?:tv|channel|media|studio)?|studios?$|_mcn$|entertainment$|broadcasting|network$|newsroom|media_?group)",
    re.IGNORECASE,
)

# Subreddits/tags that frequently carry pro sports broadcasts or celebrity/TV clips
_HIGH_RISK_BROADCAST_SUBS = {
    "sports",
    "nba",
    "nfl",
    "soccer",
    "baseball",
    "hockey",
    "mma",
    "boxing",
    "formula1",
    "television",
    "movies",
    "livestreamfail",
}

RISKY_TITLE_KEYWORDS = (
    "compilation",
    "try not to laugh",
    "best of 20",
    "tiktok compilation",
    "fail compilation",
    "official trailer",
    "episode clip",
    "championship final",
    "world cup",
    "blood",
    "gore",
    "graphic",
    "nsfl",
    "copyright",
)


def _match_token_list(haystack: str, tokens: list[str] | tuple[str, ...]) -> list[str]:
    matched: list[str] = []
    for raw in tokens:
        tok = raw.strip().lower()
        if not tok:
            continue
        if len(tok) <= 3:
            # Short acronyms (nba, nfl, nhk, kbs, afv, tmz, f1) require strict word boundaries
            if re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", haystack):
                matched.append(raw)
        else:
            if re.search(rf"(?<![a-z0-9]){re.escape(tok)}(?![a-z0-9])", haystack) or tok in haystack:
                matched.append(raw)
    return sorted(set(matched))


def build_permission_message(
    author: str,
    title: str,
    permalink: str,
    channel_name: str,
    channel_handle: str,
    language: str = "en",
) -> str:
    """Generate a polite DM/message requesting permission from an original everyday uploader."""
    raw_handle = re.sub(r"^(?:u/|@)+", "", (author or "").strip())
    is_reddit = "reddit.com" in (permalink or "").lower()
    if raw_handle:
        display_author = f"u/{raw_handle}" if is_reddit else raw_handle
    else:
        display_author = "there"
    if language == "ja":
        return (
            f"{display_author}様、はじめまして！\n\n"
            f"ご投稿された動画「{title}」({permalink})がとても面白く拝見しました。\n"
            f"海外・国内の面白い日常ハプニングにオリジナルの日本語ツッコミ解説・編集を加えて紹介するショートチャンネル"
            f"（{channel_name} / {channel_handle}）を運営しております。\n\n"
            f"画面上および概要欄へ出典・クレジットを明記した上で、解説ショート動画としてご紹介してもよろしいでしょうか？\n"
            f"ご都合が悪い場合は遠慮なくお知らせください。よろしくお願いいたします！"
        )
    return (
        f"Hi {display_author}!\n\n"
        f"I loved your hilarious post \"{title}\" ({permalink}).\n"
        f"I run an original comedy commentary YouTube Shorts channel ({channel_name} / {channel_handle}) "
        f"where I add original storytelling, voiceover commentary, and visual editing.\n\n"
        f"Would it be okay if I feature a transformative commentary edit of your clip with full "
        f"on-screen & description credit to {display_author}? If you prefer not to be featured, no worries at all!\n\n"
        f"Thanks so much!"
    )


def assess_candidate_risk(
    candidate: RedditCandidate,
    agency_blocklist: list[str] | None = None,
    allow_nsfw: bool = False,
    channel_name: str = "MyChannel",
    channel_handle: str = "@mychannel",
    mega_creator_blocklist: list[str] | None = None,
    broadcast_blocklist: list[str] | None = None,
    max_creator_followers: int = 100_000,
) -> RiskAssessment:
    """Screen a candidate post for licensing agencies, mega-influencers, TV/sports broadcasts, and NSFW risks."""
    reasons: list[str] = []
    level = "low"
    approved = True
    rights_category: str = "ordinary_ugc"

    haystack = " ".join(
        [
            candidate.title or "",
            candidate.author or "",
            candidate.domain or "",
            candidate.url or "",
            candidate.permalink or "",
            candidate.source_community or "",
            candidate.subreddit or "",
        ]
    ).lower()

    # 1) Viral licensing agencies / claim aggregators
    eff_agencies = list(dict.fromkeys([*DEFAULT_AGENCY_BLOCKLIST, *(agency_blocklist or [])]))
    matched_agencies = _match_token_list(haystack, eff_agencies)
    if matched_agencies:
        level = "high"
        approved = False
        rights_category = "licensing_agency"
        reasons.append(
            f"Licensing agency / claim aggregator detected (HARD BLOCK): {', '.join(matched_agencies)}"
        )

    # 2) Mega-influencers, celebrity creators, MCNs, and studio handles
    eff_megas = list(dict.fromkeys([*DEFAULT_MEGA_CREATOR_BLOCKLIST, *(mega_creator_blocklist or [])]))
    matched_megas = _match_token_list(haystack, eff_megas)
    if _STUDIO_HANDLE_RE.search(candidate.author or ""):
        matched_megas = sorted(set([*matched_megas, f"studio_handle:{candidate.author}"]))
    if candidate.creator_tier in ("mega_influencer", "celebrity", "mcn_studio"):
        matched_megas = sorted(set([*matched_megas, f"tier:{candidate.creator_tier}"]))
    if (
        candidate.creator_followers is not None
        and max_creator_followers > 0
        and candidate.creator_followers >= max_creator_followers
    ):
        matched_megas = sorted(
            set([*matched_megas, f"followers:{candidate.creator_followers}>={max_creator_followers}"])
        )
    if matched_megas:
        level = "high"
        approved = False
        if rights_category == "ordinary_ugc":
            rights_category = "mega_creator"
        reasons.append(
            f"Mega-influencer / celebrity / MCN creator risk (HARD BLOCK): {', '.join(matched_megas)}"
        )

    # 3) Broadcast TV, news agencies, stock footage, and pro sports leagues
    eff_broadcasts = list(dict.fromkeys([*DEFAULT_BROADCAST_BLOCKLIST, *(broadcast_blocklist or [])]))
    matched_broadcasts = _match_token_list(haystack, eff_broadcasts)
    if candidate.creator_tier == "broadcast":
        matched_broadcasts = sorted(set([*matched_broadcasts, "tier:broadcast"]))
    if matched_broadcasts:
        level = "high"
        approved = False
        if rights_category == "ordinary_ugc":
            rights_category = "broadcast_sports_news"
        reasons.append(
            f"TV broadcast / pro sports league / news copyright risk (HARD BLOCK): {', '.join(matched_broadcasts)}"
        )

    # Sports / TV / streamer subreddits are elevated broadcast-copyright risk
    sub_low = (candidate.subreddit or "").strip().lower()
    if sub_low in _HIGH_RISK_BROADCAST_SUBS:
        if level == "low":
            level = "medium"
        if sub_low in ("nba", "nfl", "soccer", "mma", "formula1", "television", "movies", "livestreamfail"):
            level = "high"
            approved = False
            if rights_category == "ordinary_ugc":
                rights_category = "broadcast_sports_news"
            reasons.append(
                f"High-risk broadcast/streamer community ('{candidate.subreddit}') — avoid commercial TV/league/streamer clips"
            )
        else:
            reasons.append(
                f"Sports/media community ('{candidate.subreddit}') — verify clip is amateur UGC, NOT a pro league broadcast!"
            )

    # 4) NSFW / violent content
    if candidate.over_18 and not allow_nsfw:
        level = "high"
        approved = False
        rights_category = "nsfw_or_unsafe"
        reasons.append("Marked NSFW (over_18=True) — unsafe for YPP monetization")

    title_lower = (candidate.title or "").lower()
    for kw in RISKY_TITLE_KEYWORDS:
        if kw in title_lower:
            is_severe = kw in ("gore", "nsfl", "graphic", "blood", "official trailer", "championship final", "world cup")
            if is_severe:
                level = "high"
                approved = False
                if rights_category == "ordinary_ugc":
                    rights_category = "broadcast_sports_news" if kw in ("official trailer", "championship final", "world cup") else "nsfw_or_unsafe"
            elif level == "low":
                level = "medium"
            reasons.append(f"Risky keyword in title: '{kw}'")

    # 5) Missing/deleted author or external mirror host
    if candidate.author in ("", "[deleted]", "AutoModerator"):
        if level == "low":
            level = "medium"
        if rights_category == "ordinary_ugc":
            rights_category = "unverified_external"
        reasons.append("Original uploader handle missing/deleted — verify source ownership manually")

    safe_native_domains = {
        "v.redd.it",
        "reddit.com",
        "i.redd.it",
        "local",
        "lemmy.world",
        "feddit.org",
        "jlai.lu",
        "sh.itjust.works",
        "bsky.app",
        "video.bsky.app",
        "commons.wikimedia.org",
        "archive.org",
    }
    dom_low = (candidate.domain or "").strip().lower()
    if dom_low and dom_low not in safe_native_domains:
        if level == "low":
            level = "medium"
        if rights_category == "ordinary_ugc":
            rights_category = "unverified_external"
        reasons.append(
            f"External host domain ({candidate.domain}) — verify ordinary UGC origin and zero watermark/agency claim"
        )

    if not reasons:
        reasons.append("Clean ordinary UGC post; add original transformative commentary + on-screen credit")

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
        matched_agencies=matched_agencies,
        matched_mega_creators=matched_megas,
        matched_broadcasters=matched_broadcasts,
        rights_category=rights_category,  # type: ignore[arg-type]
        permission_message_en=permission_msg,
    )
