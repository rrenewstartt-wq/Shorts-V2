"""Harness state persistence, SHA-256 integrity hashing, and independent agent provenance records."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from shorts_v2.harness.registry import COUNCILS, DIVISIONS


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso_timestamp(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


def file_sha256(path: str | Path) -> str:
    p = Path(path)
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class AgentProvenance(BaseModel):
    agent_id: str
    role: str
    craft_cells: list[str] = Field(default_factory=list)
    completed_at: str = Field(default_factory=utc_now_iso)
    notes: str = ""


class DivisionSignoff(BaseModel):
    division_id: str
    status: Literal["pending", "completed", "rejected"] = "pending"
    provenance: AgentProvenance | None = None
    artifact_hashes: dict[str, str] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)


class CouncilSignoff(BaseModel):
    council_id: str
    status: Literal["pending", "approved", "rejected"] = "pending"
    signed_by_agent_id: str = ""
    signed_at: str = ""
    final_mp4_sha256: str = ""
    gate_summary: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""


class WatchListenQaReport(BaseModel):
    episode_id: str
    qa_agent_id: str
    inspected_at: str = Field(default_factory=utc_now_iso)
    final_mp4_path: str
    final_mp4_sha256: str
    final_mp4_mtime_utc: float
    duration_sec: float
    width: int
    height: int
    fps: float
    has_audio: bool
    live_motion_pct: float = 100.0
    max_static_streak_sec: float = 0.0
    qa_frames_png: str
    checklist: dict[str, bool] = Field(default_factory=dict)
    verdict: Literal["PASS", "FAIL"] = "PASS"
    notes: str = ""


class HarnessState(BaseModel):
    harness_version: str = "shorts-v2-harness-1.0"
    episode_id: str
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    divisions: dict[str, DivisionSignoff] = Field(default_factory=dict)
    councils: dict[str, CouncilSignoff] = Field(default_factory=dict)

    @classmethod
    def create_fresh(cls, episode_id: str) -> "HarnessState":
        return cls(
            episode_id=episode_id,
            divisions={d.id: DivisionSignoff(division_id=d.id) for d in DIVISIONS},
            councils={c.id: CouncilSignoff(council_id=c.id) for c in COUNCILS},
        )


def harness_dir(episode_dir: Path) -> Path:
    d = episode_dir / "harness"
    d.mkdir(parents=True, exist_ok=True)
    return d


def state_file(episode_dir: Path) -> Path:
    return harness_dir(episode_dir) / "state.json"


def load_or_init_state(episode_dir: Path, episode_id: str | None = None) -> HarnessState:
    sf = state_file(episode_dir)
    if sf.exists():
        state = HarnessState.model_validate_json(sf.read_text(encoding="utf-8"))
        # Backfill any newly added divisions/councils safely
        for d in DIVISIONS:
            state.divisions.setdefault(d.id, DivisionSignoff(division_id=d.id))
        for c in COUNCILS:
            state.councils.setdefault(c.id, CouncilSignoff(council_id=c.id))
        return state

    ep_id = episode_id or episode_dir.name
    state = HarnessState.create_fresh(ep_id)
    save_state(episode_dir, state)
    return state


def save_state(episode_dir: Path, state: HarnessState) -> Path:
    state.updated_at = utc_now_iso()
    sf = state_file(episode_dir)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps(state.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
    return sf
