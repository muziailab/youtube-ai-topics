from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
from urllib.parse import urlparse
from typing import Any

import requests


YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"


@dataclass(frozen=True)
class YouTubeVideo:
    video_id: str
    title: str
    channel_id: str
    channel_title: str
    published_at: str  # RFC3339
    url: str
    description: str
    thumbnail_url: str
    duration_seconds: int
    subscriber_count: int
    views: int
    likes: int
    comments: int
    age_hours: float


@dataclass(frozen=True)
class YouTubeChannelRef:
    channel_id: str
    channel_title: str
    source_url: str


def _get(session: requests.Session, api_key: str, path: str, params: dict[str, Any]) -> dict[str, Any]:
    url = f"{YOUTUBE_API_BASE}/{path}"
    params = dict(params)
    params["key"] = api_key
    resp = session.get(url, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json()


def _parse_rfc3339(s: str) -> datetime:
    # YouTube uses Z suffix often, e.g. 2024-01-01T00:00:00Z
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


def _age_hours(published_at: str, now_utc: datetime) -> float:
    dt = _parse_rfc3339(published_at)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = now_utc - dt.astimezone(timezone.utc)
    return max(0.0, delta.total_seconds() / 3600.0)


def _parse_iso8601_duration_to_seconds(value: str) -> int:
    # Simple parser for YouTube duration strings like PT1H2M3S / PT45S / PT12M
    if not value:
        return 0
    m = re.fullmatch(r"P(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)", value)
    if not m:
        return 0
    hours = int(m.group(1) or 0)
    minutes = int(m.group(2) or 0)
    seconds = int(m.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def _best_thumbnail_url(thumbnails: dict[str, Any]) -> str:
    if not isinstance(thumbnails, dict):
        return ""
    for key in ("maxres", "standard", "high", "medium", "default"):
        item = thumbnails.get(key) or {}
        url = item.get("url")
        if url:
            return str(url)
    return ""


def _extract_channel_hint_from_url(url: str) -> tuple[str, str] | None:
    parsed = urlparse(url)
    path = (parsed.path or "").strip("/")
    if not path:
        return None

    if path.startswith("@"):
        handle = path[1:].split("/", 1)[0].strip()
        if handle:
            return ("handle", handle)
        return None

    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2 and parts[0] == "channel":
        return ("channel_id", parts[1])
    if len(parts) >= 2 and parts[0] == "user":
        return ("user", parts[1])
    if len(parts) >= 2 and parts[0] == "c":
        return ("custom", parts[1])
    return None


def resolve_channel_from_url(session: requests.Session, api_key: str, source_url: str) -> YouTubeChannelRef:
    hint = _extract_channel_hint_from_url(source_url)
    if not hint:
        raise ValueError(f"Unsupported YouTube URL format: {source_url}")

    kind, value = hint

    if kind == "channel_id":
        data = _get(session, api_key, "channels", {"part": "snippet", "id": value, "maxResults": 1})
    elif kind == "handle":
        data = _get(session, api_key, "channels", {"part": "snippet", "forHandle": value, "maxResults": 1})
    else:
        # Fallback for /user/ and /c/ URLs using search
        data = _get(
            session,
            api_key,
            "search",
            {"part": "snippet", "q": value, "type": "channel", "maxResults": 1},
        )
        items = data.get("items") or []
        if not items:
            raise ValueError(f"Unable to resolve YouTube channel from URL: {source_url}")
        channel_id = str((items[0].get("snippet") or {}).get("channelId") or "")
        channel_title = str((items[0].get("snippet") or {}).get("channelTitle") or "")
        if not channel_id:
            raise ValueError(f"Unable to resolve YouTube channel from URL: {source_url}")
        return YouTubeChannelRef(channel_id=channel_id, channel_title=channel_title, source_url=source_url)

    items = data.get("items") or []
    if not items:
        raise ValueError(f"Unable to resolve YouTube channel from URL: {source_url}")
    item = items[0]
    channel_id = str(item.get("id") or "")
    channel_title = str((item.get("snippet") or {}).get("title") or "")
    if not channel_id:
        raise ValueError(f"Unable to resolve YouTube channel from URL: {source_url}")
    return YouTubeChannelRef(channel_id=channel_id, channel_title=channel_title, source_url=source_url)


def get_uploads_playlist_id(session: requests.Session, api_key: str, channel_id: str) -> str:
    data = _get(
        session,
        api_key,
        "channels",
        {"part": "contentDetails", "id": channel_id, "maxResults": 1},
    )
    items = data.get("items") or []
    if not items:
        raise ValueError(f"Channel not found or no access: {channel_id}")
    cd = items[0].get("contentDetails") or {}
    related = cd.get("relatedPlaylists") or {}
    uploads = related.get("uploads")
    if not uploads:
        raise ValueError(f"Missing uploads playlist for channel: {channel_id}")
    return str(uploads)


def get_channel_statistics(
    session: requests.Session, api_key: str, channel_ids: list[str]
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(channel_ids), 50):
        chunk = channel_ids[i : i + 50]
        data = _get(
            session,
            api_key,
            "channels",
            {"part": "statistics,snippet", "id": ",".join(chunk), "maxResults": 50},
        )
        for it in data.get("items") or []:
            cid = str(it.get("id") or "")
            if not cid:
                continue
            out[cid] = {
                "statistics": it.get("statistics") or {},
                "snippet": it.get("snippet") or {},
            }
    return out


def list_recent_video_ids_from_playlist(
    session: requests.Session, api_key: str, playlist_id: str, max_results: int = 30
) -> list[dict[str, str]]:
    data = _get(
        session,
        api_key,
        "playlistItems",
        {
            "part": "snippet",
            "playlistId": playlist_id,
            "maxResults": min(max_results, 50),
        },
    )
    out: list[dict[str, str]] = []
    for it in data.get("items") or []:
        sn = it.get("snippet") or {}
        rid = (sn.get("resourceId") or {}).get("videoId")
        if not rid:
            continue
        out.append(
            {
                "video_id": str(rid),
                "title": str(sn.get("title") or ""),
                "channel_id": str(sn.get("channelId") or ""),
                "channel_title": str(sn.get("channelTitle") or ""),
                "published_at": str(sn.get("publishedAt") or ""),
            }
        )
    return out[:max_results]


def get_videos_statistics(
    session: requests.Session, api_key: str, ids: list[str]
) -> dict[str, dict[str, Any]]:
    # videos.list supports up to 50 ids per call
    stats: dict[str, dict[str, Any]] = {}
    for i in range(0, len(ids), 50):
        chunk = ids[i : i + 50]
        data = _get(
            session,
            api_key,
            "videos",
            {"part": "statistics,snippet,contentDetails", "id": ",".join(chunk), "maxResults": 50},
        )
        for it in data.get("items") or []:
            vid = str(it.get("id") or "")
            if not vid:
                continue
            statistics = it.get("statistics") or {}
            snippet = it.get("snippet") or {}
            content_details = it.get("contentDetails") or {}
            stats[vid] = {"statistics": statistics, "snippet": snippet, "contentDetails": content_details}
    return stats


def fetch_recent_videos_for_channel(
    session: requests.Session, api_key: str, channel_id: str, max_videos: int = 30
) -> list[YouTubeVideo]:
    playlist_id = get_uploads_playlist_id(session, api_key, channel_id)
    seed = list_recent_video_ids_from_playlist(session, api_key, playlist_id, max_results=max_videos)
    ids = [s["video_id"] for s in seed]
    if not ids:
        return []

    stats = get_videos_statistics(session, api_key, ids)
    channel_stats = get_channel_statistics(session, api_key, [channel_id])
    now = datetime.now(timezone.utc)

    out: list[YouTubeVideo] = []
    for s in seed:
        vid = s["video_id"]
        item = stats.get(vid) or {}
        st = item.get("statistics") or {}
        snippet = item.get("snippet") or {}
        content_details = item.get("contentDetails") or {}

        def _to_int(x: Any) -> int:
            try:
                return int(x)
            except Exception:
                return 0

        views = _to_int(st.get("viewCount"))
        likes = _to_int(st.get("likeCount"))
        comments = _to_int(st.get("commentCount"))

        published_at = s["published_at"] or snippet.get("publishedAt") or ""
        channel_title = s["channel_title"] or snippet.get("channelTitle") or ""
        title = s["title"] or snippet.get("title") or ""
        description = str(snippet.get("description") or "")
        thumbnail_url = _best_thumbnail_url(snippet.get("thumbnails") or {})
        duration_seconds = _parse_iso8601_duration_to_seconds(str(content_details.get("duration") or ""))
        ch_item = channel_stats.get(str(s["channel_id"] or channel_id)) or channel_stats.get(channel_id) or {}
        ch_st = ch_item.get("statistics") or {}
        subscriber_count = _to_int(ch_st.get("subscriberCount"))

        out.append(
            YouTubeVideo(
                video_id=vid,
                title=str(title),
                channel_id=str(s["channel_id"] or channel_id),
                channel_title=str(channel_title),
                published_at=str(published_at),
                url=f"https://www.youtube.com/watch?v={vid}",
                description=description,
                thumbnail_url=thumbnail_url,
                duration_seconds=duration_seconds,
                subscriber_count=subscriber_count,
                views=views,
                likes=likes,
                comments=comments,
                age_hours=_age_hours(str(published_at), now) if published_at else 999999.0,
            )
        )
    return out
