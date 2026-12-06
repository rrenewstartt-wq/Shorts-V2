"""Reddit sourcing, viral ranking, copyright risk screening, and media ingestion."""

from shorts_v2.sourcing.ingest import ingest_local_video
from shorts_v2.sourcing.reddit import RedditSourcer, compute_viral_score
from shorts_v2.sourcing.risk_guard import assess_candidate_risk, build_permission_message

__all__ = [
    "RedditSourcer",
    "assess_candidate_risk",
    "build_permission_message",
    "compute_viral_score",
    "ingest_local_video",
]
