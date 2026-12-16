"""Global ordinary-UGC clip sourcing, anti-mega-creator copyright firewall, and diversity guard."""

from shorts_v2.sourcing.global_communities import (
    GLOBAL_COMMUNITY_CATALOG,
    CommunitySource,
    GlobalCommunitySourcer,
    SourcingDiversityGuard,
    SourcingDiversityReport,
)
from shorts_v2.sourcing.ingest import ingest_local_video
from shorts_v2.sourcing.reddit import HistoryLedger, RedditSourcer
from shorts_v2.sourcing.risk_guard import (
    DEFAULT_AGENCY_BLOCKLIST,
    DEFAULT_BROADCAST_BLOCKLIST,
    DEFAULT_MEGA_CREATOR_BLOCKLIST,
    assess_candidate_risk,
    build_permission_message,
)

__all__ = [
    "CommunitySource",
    "DEFAULT_AGENCY_BLOCKLIST",
    "DEFAULT_BROADCAST_BLOCKLIST",
    "DEFAULT_MEGA_CREATOR_BLOCKLIST",
    "GLOBAL_COMMUNITY_CATALOG",
    "GlobalCommunitySourcer",
    "HistoryLedger",
    "RedditSourcer",
    "SourcingDiversityGuard",
    "SourcingDiversityReport",
    "assess_candidate_risk",
    "build_permission_message",
    "ingest_local_video",
]
