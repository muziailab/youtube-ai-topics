from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import shutil
import subprocess
from urllib.parse import urlparse


@dataclass(frozen=True)
class YtDlpVideo:
    video_id: str
    title: str
    channel_id: str
    channel_title: str
    published_at: str
    url: str
    description: str
    thumbnail_url: str
    duration_seconds: int
    subscriber_count: int
    views: int
    likes: int
    comments: int
    age_hours: float


def _published_at(upload_date: str) -> str:
    if not upload_date or len(upload_date) != 8:
        return ""
    try:
        dt = datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=timezone.utc)
        return dt.isoformat()
    except Exception:
        return ""


def _age_hours(published_at: str) -> float:
    if not published_at:
        return 999999.0
    try:
        dt = datetime.fromisoformat(published_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt.astimezone(timezone.utc)
        return max(0.0, delta.total_seconds() / 3600.0)
    except Exception:
        return 999999.0


def _run_json(cmd: list[str], *, timeout: int | None = None) -> dict:
    res = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout)
    return json.loads(res.stdout)


def _normalize_channel_videos_url(channel_url: str) -> str:
    parsed = urlparse(channel_url)
    path = (parsed.path or "").rstrip("/")
    if path.endswith("/videos"):
        return channel_url
    if path.startswith("/@") or path.startswith("/channel/") or path.startswith("/c/") or path.startswith("/user/"):
        new_path = f"{path}/videos"
        return parsed._replace(path=new_path).geturl()
    return channel_url


def fetch_recent_videos_via_ytdlp(
    channel_url: str,
    *,
    max_videos: int = 30,
    timeout_seconds: int | None = None,
) -> list[YtDlpVideo]:
    exe = shutil.which("yt-dlp")
    if not exe:
        raise RuntimeError("yt-dlp is not installed")

    channel_url = _normalize_channel_videos_url(channel_url)

    playlist = _run_json(
        [
            exe,
            "--flat-playlist",
            "--dump-single-json",
            "--playlist-end",
            str(max_videos),
            "--no-update",
            channel_url,
        ],
        timeout=timeout_seconds,
    )
    entries = playlist.get("entries") or []
    out: list[YtDlpVideo] = []

    for item in entries[:max_videos]:
        webpage_url = str(item.get("url") or item.get("webpage_url") or "")
        if webpage_url and not webpage_url.startswith("http"):
            webpage_url = f"https://www.youtube.com/watch?v={webpage_url}"
        if not webpage_url:
            continue

        detail = _run_json(
            [exe, "--dump-single-json", "--no-playlist", "--no-update", webpage_url],
            timeout=timeout_seconds,
        )
        published_at = _published_at(str(detail.get("upload_date") or ""))
        thumbnails = detail.get("thumbnails") or []
        thumb = str(thumbnails[-1].get("url")) if thumbnails else ""

        out.append(
            YtDlpVideo(
                video_id=str(detail.get("id") or webpage_url),
                title=str(detail.get("title") or ""),
                channel_id=str(detail.get("channel_id") or ""),
                channel_title=str(detail.get("channel") or detail.get("uploader") or ""),
                published_at=published_at,
                url=str(detail.get("webpage_url") or webpage_url),
                description=str(detail.get("description") or ""),
                thumbnail_url=thumb,
                duration_seconds=int(detail.get("duration") or 0),
                subscriber_count=int(detail.get("channel_follower_count") or 0),
                views=int(detail.get("view_count") or 0),
                likes=int(detail.get("like_count") or 0),
                comments=int(detail.get("comment_count") or 0),
                age_hours=_age_hours(published_at),
            )
        )
    return out
