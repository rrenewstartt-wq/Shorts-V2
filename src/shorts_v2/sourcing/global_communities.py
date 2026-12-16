"""Global Multi-Community UGC Sourcing & Anti-Concentration Diversity Guard for Shorts-V2.

Prevents single-platform bias (e.g. 100% Imgur/Reddit US) by discovering ordinary UGC clips
across worldwide communities (North America, Europe, Japan, Korea/Taiwan, Latin America,
Oceania/SE Asia) on open platforms (Lemmy/Fediverse, Bluesky public feeds, multi-region Reddit,
PeerTube/Wikimedia Commons) while strictly enforcing anti-mega-creator & diversity caps.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from shorts_v2.config import AppConfig
from shorts_v2.models import EpisodePlan, RedditCandidate
from shorts_v2.sourcing.risk_guard import assess_candidate_risk


@dataclass(frozen=True)
class CommunitySource:
    platform: str          # "Lemmy" | "Bluesky" | "Reddit" | "PeerTube" | "Wikimedia" | "Imgur" | "JP_UGC" | "KR_UGC"
    region: str            # "north_america" | "europe" | "east_asia_jp" | "east_asia_kr_tw" | "latin_america" | "oceania_se_asia" | "global"
    community: str         # e.g. "lemmy.world/c/funny", "feddit.org/c/ich_iel", "bsky:jp_pets", "r/CasualUK"
    endpoint_hint: str     # API host or search query
    language: str = "en"
    notes: str = ""


# Balanced worldwide directory of ordinary-people UGC communities (ZERO MCN / ZERO mega-creator feeds)
GLOBAL_COMMUNITY_CATALOG: tuple[CommunitySource, ...] = (
    # --- 1. Europe (UK / Germany / France / Nordic / Spain) ---
    CommunitySource("Lemmy", "europe", "feddit.org/c/lustig", "https://feddit.org", "de", "German Fediverse everyday humor UGC"),
    CommunitySource("Lemmy", "europe", "jlai.lu/c/humour", "https://jlai.lu", "fr", "French Fediverse humor & everyday moments"),
    CommunitySource("Lemmy", "europe", "sopuli.xyz/c/suomi", "https://sopuli.xyz", "fi", "Nordic everyday candid clips"),
    CommunitySource("Reddit", "europe", "r/CasualUK", "CasualUK", "en", "British everyday street & pet humor"),
    CommunitySource("Reddit", "europe", "r/de", "de", "de", "German community daily fails & pets"),
    CommunitySource("Reddit", "europe", "r/france", "france", "fr", "French community candid humor"),
    CommunitySource("Bluesky", "europe", "bsky:eu_pets_funny", "hund OR katze OR chien OR chat funny video", "de/fr", "European ordinary pet owner clips"),
    # --- 2. East Asia: Japan (ordinary pet & everyday UGC, zero MCN/TV) ---
    CommunitySource("Bluesky", "east_asia_jp", "bsky:jp_pets", "#猫のいる暮らし OR #犬のいる暮らし 動画", "ja", "Japanese ordinary pet owners' candid clips"),
    CommunitySource("Bluesky", "east_asia_jp", "bsky:jp_daily_funny", "ハプニング OR ドッキリ 猫 OR 犬", "ja", "Japanese everyday funny moments"),
    CommunitySource("Reddit", "east_asia_jp", "r/BakaNewsJP", "BakaNewsJP", "ja", "Japanese lighthearted oddball & funny community"),
    # --- 3. East Asia: Korea & Taiwan (ordinary UGC only — zero streamers/TV) ---
    CommunitySource("Bluesky", "east_asia_kr_tw", "bsky:kr_pets", "강아지 OR 고양이 웃긴 영상", "ko", "Korean everyday pet candid clips (non-MCN)"),
    CommunitySource("Bluesky", "east_asia_kr_tw", "bsky:tw_daily", "貓咪 OR 狗狗 搞笑", "zh-TW", "Taiwan everyday pet & candid clips"),
    CommunitySource("Reddit", "east_asia_kr_tw", "r/taiwan", "taiwan", "zh-TW", "Taiwan community moments"),
    # --- 4. Latin America & Iberia (MX / BR / AR / ES) ---
    CommunitySource("Bluesky", "latin_america", "bsky:es_funny_pets", "perro OR gato gracioso", "es", "Latin America & Spain ordinary pet comedy"),
    CommunitySource("Bluesky", "latin_america", "bsky:br_funny_pets", "cachorro OR gato engraçado", "pt", "Brazil everyday pet & street comedy"),
    CommunitySource("Reddit", "latin_america", "r/eu_nvr", "eu_nvr", "pt", "Brazilian relatable everyday comedy"),
    CommunitySource("Reddit", "latin_america", "r/memesmexico", "memesmexico", "es", "Mexican everyday humor community"),
    # --- 5. Oceania & Southeast Asia (AU / NZ / PH / SG / IN) ---
    CommunitySource("Reddit", "oceania_se_asia", "r/australia", "australia", "en", "Australian wildlife & everyday humor"),
    CommunitySource("Reddit", "oceania_se_asia", "r/newzealand", "newzealand", "en", "New Zealand candid everyday clips"),
    CommunitySource("Reddit", "oceania_se_asia", "r/Philippines", "Philippines", "en/tl", "Southeast Asian everyday humor"),
    CommunitySource("Bluesky", "oceania_se_asia", "bsky:au_wildlife", "kangaroo OR kookaburra OR dog funny australia", "en", "Oceania candid wildlife & pets"),
    # --- 6. North America & Global Open Fediverse (capped so it never dominates!) ---
    CommunitySource("Lemmy", "north_america", "lemmy.world/c/funny", "https://lemmy.world", "en", "Global Fediverse humor UGC"),
    CommunitySource("Lemmy", "north_america", "lemmy.world/c/aww", "https://lemmy.world", "en", "Global Fediverse cute/derpy pets UGC"),
    CommunitySource("Lemmy", "north_america", "sh.itjust.works/c/unexpected", "https://sh.itjust.works", "en", "Canadian Fediverse unexpected twists"),
    CommunitySource("Reddit", "north_america", "r/AnimalsBeingDerps", "AnimalsBeingDerps", "en", "Everyday pet derps"),
    CommunitySource("Reddit", "north_america", "r/ContagiousLaughter", "ContagiousLaughter", "en", "Candid everyday laughter"),
    CommunitySource("Reddit", "north_america", "r/Unexpected", "Unexpected", "en", "Short visual twists"),
    CommunitySource("Wikimedia", "global", "commons:candid_animals", "https://commons.wikimedia.org", "multi", "CC-licensed / Public Domain candid clips"),
)


class SourcingDiversityReport(BaseModel):
    total_episodes: int
    unique_sources: int
    passed: bool
    platform_counts: dict[str, int] = Field(default_factory=dict)
    platform_shares: dict[str, float] = Field(default_factory=dict)
    region_counts: dict[str, int] = Field(default_factory=dict)
    region_shares: dict[str, float] = Field(default_factory=dict)
    max_consecutive_same_platform: int = 0
    flagged_risky_episodes: list[str] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)
    recommended_next_platforms: list[str] = Field(default_factory=list)
    recommended_next_regions: list[str] = Field(default_factory=list)


def _infer_region(platform: str, subreddit: str, url: str) -> str:
    low = f"{platform} {subreddit} {url}".lower()
    if any(k in low for k in ("feddit", "jlai.lu", "sopuli", "casualuk", "/r/de", "/r/france", "/r/es")):
        return "europe"
    if any(k in low for k in ("bakanewsjp", "jp_pets", "jp_daily", "nicovideo", "yahoo.co.jp")):
        return "east_asia_jp"
    if any(k in low for k in ("kr_pets", "tw_daily", "taiwan", "hanguk", "clien", "ruliweb")):
        return "east_asia_kr_tw"
    if any(k in low for k in ("eu_nvr", "brasil", "mexico", "argentina", "es_funny", "br_funny")):
        return "latin_america"
    if any(k in low for k in ("australia", "newzealand", "philippines", "singapore", "au_wildlife")):
        return "oceania_se_asia"
    if any(k in low for k in ("imgur", "reddit", "lemmy.world", "sh.itjust.works")):
        return "north_america"
    return "global"


class SourcingDiversityGuard:
    """Audits platform & geographic diversity and blocks single-source concentration or mega-creator slips."""

    def __init__(
        self,
        max_platform_share: float = 0.35,
        max_region_share: float = 0.45,
        max_consecutive_same_platform: int = 2,
        min_slate_for_share_cap: int = 5,
    ) -> None:
        self.max_platform_share = max_platform_share
        self.max_region_share = max_region_share
        self.max_consecutive_same_platform = max_consecutive_same_platform
        self.min_slate_for_share_cap = min_slate_for_share_cap

    def audit_episode_plans(
        self,
        plans: list[EpisodePlan],
        cfg: AppConfig | None = None,
    ) -> SourcingDiversityReport:
        """Audit a chronological list of EpisodePlans (deduplicating KR/JP paired editions by source URL)."""
        seen_urls: set[str] = set()
        unique_records: list[tuple[str, str, str, EpisodePlan]] = []

        for plan in sorted(plans, key=lambda p: p.episode_id):
            src_url = (
                (plan.credit.source_url or "").strip()
                or (plan.candidate.permalink if plan.candidate else "")
                or plan.episode_id
            )
            # Deduplicate KR+JP paired episodes that share the same clip
            if src_url in seen_urls:
                continue
            seen_urls.add(src_url)

            plat = (
                (plan.candidate.platform if plan.candidate and plan.candidate.platform else "")
                or (plan.credit.platform or "")
                or "Unknown"
            ).strip()
            sub = (plan.candidate.subreddit if plan.candidate else "") or ""
            reg = (
                plan.candidate.source_region
                if plan.candidate and plan.candidate.source_region and plan.candidate.source_region != "global"
                else _infer_region(plat, sub, src_url)
            )
            unique_records.append((plan.episode_id, plat, reg, plan))

        n = len(unique_records)
        plat_counts = Counter(r[1] for r in unique_records)
        reg_counts = Counter(r[2] for r in unique_records)
        plat_shares = {k: round(v / max(1, n), 3) for k, v in plat_counts.items()}
        reg_shares = {k: round(v / max(1, n), 3) for k, v in reg_counts.items()}

        # Max consecutive episodes from the same platform
        max_streak = 0
        cur_streak = 0
        prev_plat = None
        for _, plat, _, _ in unique_records:
            if plat == prev_plat:
                cur_streak += 1
            else:
                cur_streak = 1
                prev_plat = plat
            max_streak = max(max_streak, cur_streak)

        violations: list[str] = []
        flagged_risky: list[str] = []

        if n >= self.min_slate_for_share_cap:
            for plat, share in plat_shares.items():
                if share > self.max_platform_share:
                    violations.append(
                        f"단일 플랫폼 편중 위반: '{plat}' 비중 {share:.0%} > 상한 {self.max_platform_share:.0%} "
                        f"({plat_counts[plat]}/{n}편) — Lemmy/Bluesky/다국가 커뮤니티로 분산 필요"
                    )
            for reg, share in reg_shares.items():
                if share > self.max_region_share:
                    violations.append(
                        f"단일 권역 편중 위반: '{reg}' 비중 {share:.0%} > 상한 {self.max_region_share:.0%} "
                        f"({reg_counts[reg]}/{n}편) — 유럽·일본·중남미·오세아니아 커뮤니티 분산 필요"
                    )

        if max_streak > self.max_consecutive_same_platform:
            violations.append(
                f"동일 플랫폼 연속 소싱 초과: 최대 {max_streak}편 연속 > 허용 {self.max_consecutive_same_platform}편"
            )

        # Re-screen every episode's candidate through the hardened mega-creator & broadcast firewall
        agencies = cfg.sourcing.agency_blocklist if cfg else []
        megas = getattr(cfg.sourcing, "mega_creator_blocklist", []) if cfg else []
        bcasts = getattr(cfg.sourcing, "broadcast_blocklist", []) if cfg else []
        max_fol = getattr(cfg.sourcing, "max_creator_followers", 100_000) if cfg else 100_000

        for ep_id, _, _, plan in unique_records:
            if plan.candidate is not None:
                res = assess_candidate_risk(
                    plan.candidate,
                    agency_blocklist=agencies,
                    mega_creator_blocklist=megas,
                    broadcast_blocklist=bcasts,
                    max_creator_followers=max_fol,
                )
                if not res.approved or res.level == "high":
                    flagged_risky.append(f"{ep_id} ({res.rights_category}): {'; '.join(res.reasons)}")
                elif res.level == "medium" and (plan.candidate.subreddit or "").lower() == "sports":
                    flagged_risky.append(
                        f"{ep_id} (sports_broadcast_caution): 프로 스포츠 중계 저작권 여부 재확인 필요"
                    )

        # Recommend least-used platforms & regions for the next episode
        all_platforms = ["Bluesky", "Lemmy", "Reddit", "Wikimedia", "Imgur"]
        all_regions = [
            "europe",
            "east_asia_jp",
            "east_asia_kr_tw",
            "latin_america",
            "oceania_se_asia",
            "north_america",
        ]
        rec_plats = sorted(all_platforms, key=lambda p: plat_counts.get(p, 0))[:3]
        rec_regs = sorted(all_regions, key=lambda r: reg_counts.get(r, 0))[:3]

        return SourcingDiversityReport(
            total_episodes=len(plans),
            unique_sources=n,
            passed=(len(violations) == 0 and len(flagged_risky) == 0),
            platform_counts=dict(plat_counts),
            platform_shares=plat_shares,
            region_counts=dict(reg_counts),
            region_shares=reg_shares,
            max_consecutive_same_platform=max_streak,
            flagged_risky_episodes=flagged_risky,
            violations=violations,
            recommended_next_platforms=rec_plats,
            recommended_next_regions=rec_regs,
        )

    def audit_workspace(self, episodes_dir: Path, cfg: AppConfig | None = None) -> SourcingDiversityReport:
        plans: list[EpisodePlan] = []
        if episodes_dir.exists():
            for ep_json in sorted(episodes_dir.glob("*/episode.json")):
                try:
                    plan = EpisodePlan.model_validate_json(ep_json.read_text(encoding="utf-8"))
                    if plan.candidate is None:
                        cand_json = ep_json.parent / "candidate.json"
                        if cand_json.exists():
                            plan.candidate = RedditCandidate.model_validate_json(
                                cand_json.read_text(encoding="utf-8")
                            )
                    plans.append(plan)
                except Exception:
                    continue
        return self.audit_episode_plans(plans, cfg=cfg)


class GlobalCommunitySourcer:
    """Multi-platform, multi-region UGC clip sourcer (Lemmy Fediverse + Bluesky Public API + Global Reddit).

    Automatically filters out mega-influencers, MCNs, licensing agencies, and TV/sports broadcasts,
    and prioritizes under-represented regions/platforms via SourcingDiversityGuard.
    """

    def __init__(self, cfg: AppConfig, timeout_sec: float = 12.0) -> None:
        self.cfg = cfg
        self.timeout_sec = timeout_sec
        self.user_agent = "ShortsV2/1.4 (Global Ordinary-UGC Diversity Sourcer)"
        self.diversity_guard = SourcingDiversityGuard(
            max_platform_share=cfg.sourcing.max_platform_share,
            max_region_share=cfg.sourcing.max_region_share,
            max_consecutive_same_platform=cfg.sourcing.max_consecutive_same_platform,
        )

    def _screen(self, cand: RedditCandidate) -> RedditCandidate:
        cand.risk = assess_candidate_risk(
            cand,
            agency_blocklist=self.cfg.sourcing.agency_blocklist,
            allow_nsfw=self.cfg.sourcing.allow_nsfw,
            channel_name=self.cfg.channel.name,
            channel_handle=self.cfg.channel.handle,
            mega_creator_blocklist=self.cfg.sourcing.mega_creator_blocklist,
            broadcast_blocklist=self.cfg.sourcing.broadcast_blocklist,
            max_creator_followers=self.cfg.sourcing.max_creator_followers,
        )
        return cand

    def fetch_lemmy_community(
        self,
        instance_url: str,
        community_name: str,
        region: str = "europe",
        limit: int = 15,
    ) -> list[RedditCandidate]:
        """Fetch public UGC video posts from any Lemmy/Fediverse community (no API key required)."""
        url = f"{instance_url.rstrip('/')}/api/v3/post/list"
        resp = httpx.get(
            url,
            params={"community_name": community_name, "sort": "TopWeek", "limit": limit},
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout_sec,
            follow_redirects=True,
        )
        resp.raise_for_status()
        data = resp.json()
        results: list[RedditCandidate] = []
        for item in data.get("posts", []):
            post = item.get("post") or {}
            creator = item.get("creator") or {}
            counts = item.get("counts") or {}
            media_url = str(post.get("url") or "")
            if not any(ext in media_url.lower() for ext in (".mp4", ".webm", ".mov", "video", "peertube", "streamable")):
                continue
            host = instance_url.replace("https://", "").replace("http://", "").strip("/")
            cand = RedditCandidate(
                id=f"lemmy_{host}_{post.get('id', '')}",
                subreddit=community_name,
                title=str(post.get("name") or "").strip(),
                author=str(creator.get("name") or ""),
                permalink=str(post.get("ap_id") or f"{instance_url}/post/{post.get('id', '')}"),
                url=media_url,
                video_url=media_url if media_url.lower().endswith((".mp4", ".webm")) else None,
                score=int(counts.get("score") or 0),
                num_comments=int(counts.get("comments") or 0),
                over_18=bool(post.get("nsfw", False)),
                domain=host,
                viral_score=round(min(98.0, 50.0 + int(counts.get("score") or 0) * 0.15), 2),
                platform="Lemmy",
                source_region=region,
                source_community=f"{host}/c/{community_name}",
                creator_tier="ordinary_ugc",
            )
            results.append(self._screen(cand))
        return results

    def fetch_bluesky_video_posts(
        self,
        query: str,
        region: str = "global",
        community_label: str = "bsky:global",
        limit: int = 20,
    ) -> list[RedditCandidate]:
        """Fetch public ordinary-UGC video posts from Bluesky's open public API (multi-language)."""
        url = "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts"
        resp = httpx.get(
            url,
            params={"q": query, "sort": "top", "limit": limit},
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout_sec,
            follow_redirects=True,
        )
        resp.raise_for_status()
        data = resp.json()
        results: list[RedditCandidate] = []
        for post in data.get("posts", []):
            embed = post.get("embed") or {}
            etype = str(embed.get("$type") or "")
            if "video" not in etype.lower():
                continue
            author_obj = post.get("author") or {}
            handle = str(author_obj.get("handle") or "")
            record = post.get("record") or {}
            text = str(record.get("text") or "").strip()
            uri = str(post.get("uri") or "")
            rkey = uri.rsplit("/", 1)[-1] if "/" in uri else ""
            permalink = f"https://bsky.app/profile/{handle}/post/{rkey}" if handle and rkey else uri
            likes = int(post.get("likeCount") or 0)
            replies = int(post.get("replyCount") or 0)
            playlist = str(embed.get("playlist") or "")
            cand = RedditCandidate(
                id=f"bsky_{rkey or abs(hash(uri))}",
                subreddit=community_label,
                title=text[:140],
                author=handle,
                permalink=permalink,
                url=permalink,
                video_url=playlist or None,
                score=likes,
                num_comments=replies,
                domain="bsky.app",
                viral_score=round(min(98.0, 52.0 + likes * 0.05), 2),
                platform="Bluesky",
                source_region=region,
                source_community=community_label,
                creator_tier="ordinary_ugc",
            )
            results.append(self._screen(cand))
        return results

    def recommend_sources_for_next_episode(self, episodes_dir: Path) -> list[CommunitySource]:
        """Return prioritized global communities from under-represented regions & platforms."""
        rep = self.diversity_guard.audit_workspace(episodes_dir, cfg=self.cfg)
        priority_regions = set(rep.recommended_next_regions[:3])
        priority_platforms = set(rep.recommended_next_platforms[:3])
        ranked = sorted(
            GLOBAL_COMMUNITY_CATALOG,
            key=lambda s: (
                0 if s.region in priority_regions else 1,
                0 if s.platform in priority_platforms else 1,
                rep.region_counts.get(s.region, 0),
                rep.platform_counts.get(s.platform, 0),
            ),
        )
        return ranked
