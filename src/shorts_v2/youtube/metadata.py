"""Universal YouTube Shorts metadata extractor for both local episodes and Drive deliverables."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from pydantic import BaseModel, Field

from shorts_v2.config import AppConfig
from shorts_v2.models import EpisodePlan
from shorts_v2.youtube.oauth import ChannelKey

MAX_TITLE_CHARS = 100
MAX_DESCRIPTION_CHARS = 5000
MAX_TAGS_TOTAL_CHARS = 480


class YouTubeUploadPackage(BaseModel):
    episode_id: str
    channel: ChannelKey
    mp4_path: str
    mp4_sha256: str
    mp4_size_bytes: int
    title: str
    description: str
    tags: list[str] = Field(default_factory=list)
    pinned_comment: str = ""
    category_id: str = "23"
    default_language: str = "ko"
    default_audio_language: str = "ko"
    made_for_kids: bool = False
    source_metadata_path: str = ""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_short_mp4(episode_dir: Path) -> Path:
    preferred = sorted(episode_dir.glob("*_short.mp4"))
    if preferred:
        return preferred[0].resolve()
    mp4s = [p for p in sorted(episode_dir.glob("*.mp4")) if p.name != "source.mp4"]
    if mp4s:
        return mp4s[0].resolve()
    raise FileNotFoundError(f"최종 쇼츠 MP4(`*_short.mp4`)를 찾을 수 없습니다: {episode_dir}")


def _sanitize_title(raw_title: str) -> str:
    title = re.sub(r"\s+", " ", (raw_title or "").strip())
    if not title:
        raise ValueError("YouTube 제목이 비어 있습니다.")
    if "#shorts" not in title.lower():
        if len(title) + len(" #shorts") <= MAX_TITLE_CHARS:
            title = f"{title} #shorts"
    if len(title) > MAX_TITLE_CHARS:
        # Preserve #shorts suffix if present
        suffix = " #shorts" if "#shorts" in title.lower() else ""
        cut = MAX_TITLE_CHARS - len(suffix) - 1
        title = title[: max(10, cut)].rstrip() + "…" + suffix
    return title


def _sanitize_tags(hashtags: list[str], fallback_text: str = "") -> list[str]:
    candidates: list[str] = list(hashtags)
    if fallback_text:
        candidates.extend(re.findall(r"#([^\s#]+)", fallback_text))
    cleaned: list[str] = []
    seen: set[str] = set()
    total_chars = 0
    for raw in candidates:
        tag = raw.strip().lstrip("#").replace(",", "").strip()
        if not tag or len(tag) > 60:
            continue
        key = tag.lower()
        if key in seen:
            continue
        cost = len(tag) + (1 if cleaned else 0)
        if total_chars + cost > MAX_TAGS_TOTAL_CHARS:
            break
        seen.add(key)
        cleaned.append(tag)
        total_chars += cost
    return cleaned


def _compose_description(description: str, hashtags: list[str]) -> str:
    desc = (description or "").strip()
    missing_tags = [
        (t if t.startswith("#") else f"#{t}")
        for t in hashtags
        if t.strip() and (t.lstrip("#").lower() not in desc.lower())
    ]
    if missing_tags:
        desc = f"{desc}\n\n{' '.join(missing_tags)}".strip()
    if len(desc) > MAX_DESCRIPTION_CHARS:
        desc = desc[: MAX_DESCRIPTION_CHARS - 1].rstrip() + "…"
    return desc


def _parse_upload_pack_md(path: Path) -> tuple[str, str, list[str], str]:
    text = path.read_text(encoding="utf-8")

    def _section(keyword_regex: str) -> str:
        m = re.search(
            rf"^##\s+(?:\d+\.\s*)?[^\n]*(?:{keyword_regex})[^\n]*\n(.*?)(?=^##\s+|\Z)",
            text,
            flags=re.MULTILINE | re.DOTALL | re.IGNORECASE,
        )
        return m.group(1).strip() if m else ""

    title_raw = _section(r"쇼츠\s*제목|제목|Title|タイトル")
    title = ""
    for line in title_raw.splitlines():
        s = line.strip().strip("`")
        if s and not s.startswith("# "):
            title = s
            break

    desc_sec = _section(r"설명란|설명|Description|概要")
    code_m = re.search(r"```(?:text|txt)?\s*\n(.*?)```", desc_sec, flags=re.DOTALL)
    description = (code_m.group(1).strip() if code_m else desc_sec).strip()

    hashtags = re.findall(r"#[^\s#]+", description)
    comment_sec = _section(r"고정\s*댓글|Pinned\s*Comment|固定コメント")
    pinned_comment = "\n".join(
        ln.strip() for ln in comment_sec.splitlines() if ln.strip() and not ln.strip().startswith("```")
    ).strip()

    return title, description, hashtags, pinned_comment


def _parse_youtube_seo_txt(path: Path) -> tuple[str, str, list[str], str]:
    text = path.read_text(encoding="utf-8")
    title = ""
    description_lines: list[str] = []
    pinned_comment = ""
    mode = ""
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"^\[?(?:제목|Title|タイトル)\]?\s*[:：]?", s, re.IGNORECASE):
            mode = "title"
            after = re.sub(r"^\[?(?:제목|Title|タイトル)\]?\s*[:：]?\s*", "", s, flags=re.IGNORECASE)
            if after:
                title = after.strip()
            continue
        if re.match(r"^\[?(?:설명|Description|概要)\]?\s*[:：]?", s, re.IGNORECASE):
            mode = "desc"
            after = re.sub(r"^\[?(?:설명|Description|概要)\]?\s*[:：]?\s*", "", s, flags=re.IGNORECASE)
            if after:
                description_lines.append(after)
            continue
        if re.match(r"^\[?(?:고정\s*댓글|Pinned\s*Comment|固定コメント)\]?\s*[:：]?", s, re.IGNORECASE):
            mode = "comment"
            after = re.sub(
                r"^\[?(?:고정\s*댓글|Pinned\s*Comment|固定コメント)\]?\s*[:：]?\s*",
                "",
                s,
                flags=re.IGNORECASE,
            )
            if after:
                pinned_comment = after.strip()
            continue
        if mode == "title" and s and not title:
            title = s
        elif mode == "desc":
            description_lines.append(line)
        elif mode == "comment" and s:
            pinned_comment = f"{pinned_comment} {s}".strip() if pinned_comment else s

    description = "\n".join(description_lines).strip()
    hashtags = re.findall(r"#[^\s#]+", f"{title} {description}")
    return title, description, hashtags, pinned_comment


def extract_upload_package(
    episode_dir: Path,
    channel: ChannelKey,
    cfg: AppConfig | None = None,
    episode_id_override: str | None = None,
) -> YouTubeUploadPackage:
    """Build a validated YouTubeUploadPackage from either local `episode.json` or Drive deliverables."""
    ep_dir = episode_dir.resolve()
    mp4_path = _find_short_mp4(ep_dir)
    mp4_sha256 = _sha256_file(mp4_path)
    mp4_size = mp4_path.stat().st_size

    episode_id = (episode_id_override or "").strip()
    if not episode_id:
        stem = mp4_path.stem
        episode_id = stem[:-6] if stem.endswith("_short") else ep_dir.name

    ep_json = ep_dir / "episode.json"
    upload_pack = ep_dir / "upload_pack.md"
    seo_txt = ep_dir / "youtube_seo.txt"

    title = ""
    description = ""
    hashtags: list[str] = []
    pinned_comment = ""
    meta_src = ""

    if ep_json.exists():
        plan = EpisodePlan.model_validate_json(ep_json.read_text(encoding="utf-8"))
        episode_id = episode_id_override or plan.episode_id
        title = plan.youtube.title
        description = plan.youtube.description
        hashtags = list(plan.youtube.hashtags)
        pinned_comment = plan.youtube.pinned_comment
        meta_src = str(ep_json)
    elif upload_pack.exists():
        title, description, hashtags, pinned_comment = _parse_upload_pack_md(upload_pack)
        meta_src = str(upload_pack)
    elif seo_txt.exists():
        title, description, hashtags, pinned_comment = _parse_youtube_seo_txt(seo_txt)
        meta_src = str(seo_txt)
    else:
        raise FileNotFoundError(
            f"메타데이터 파일(`episode.json`, `upload_pack.md`, `youtube_seo.txt`)을 찾을 수 없습니다: {ep_dir}"
        )

    # Supplement missing fields from youtube_seo.txt if upload_pack lacked any section
    if (not title or not description) and seo_txt.exists() and meta_src != str(seo_txt):
        t2, d2, h2, c2 = _parse_youtube_seo_txt(seo_txt)
        title = title or t2
        description = description or d2
        hashtags = hashtags or h2
        pinned_comment = pinned_comment or c2

    lang = "ja" if channel == "jp" else "ko"
    category_id = cfg.youtube.category_id if cfg is not None else "23"
    made_for_kids = cfg.youtube.made_for_kids if cfg is not None else False

    final_title = _sanitize_title(title)
    final_desc = _compose_description(description, hashtags)
    final_tags = _sanitize_tags(hashtags, fallback_text=f"{final_title} {final_desc}")

    return YouTubeUploadPackage(
        episode_id=episode_id,
        channel=channel,
        mp4_path=str(mp4_path),
        mp4_sha256=mp4_sha256,
        mp4_size_bytes=mp4_size,
        title=final_title,
        description=final_desc,
        tags=final_tags,
        pinned_comment=pinned_comment.strip(),
        category_id=str(category_id),
        default_language=lang,
        default_audio_language=lang,
        made_for_kids=bool(made_for_kids),
        source_metadata_path=meta_src,
    )
