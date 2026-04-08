from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from urllib.parse import urlparse, urlunparse
import shutil
import subprocess


@dataclass(frozen=True)
class BilibiliVideo:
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


def _normalize_thumbnail_url(url: str) -> str:
    if not url:
        return ""
    try:
        parsed = urlparse(url)
        if parsed.scheme == "http":
            return urlunparse(parsed._replace(scheme="https"))
    except Exception:
        return url
    return url


def fetch_recent_bilibili_videos_via_ytdlp(
    space_url: str,
    *,
    max_videos: int = 3,
    timeout_seconds: int | None = None,
) -> list[BilibiliVideo]:
    exe = shutil.which("yt-dlp")
    if not exe:
        raise RuntimeError("yt-dlp is not installed")

    playlist = _run_json(
        [
            exe,
            "--cookies-from-browser",
            "chrome",
            "--flat-playlist",
            "--dump-single-json",
            "--playlist-end",
            str(max_videos),
            "--no-update",
            space_url,
        ],
        timeout=timeout_seconds,
    )
    entries = playlist.get("entries") or []
    out: list[BilibiliVideo] = []
    for item in entries[:max_videos]:
        webpage_url = str(item.get("url") or item.get("webpage_url") or "")
        if not webpage_url:
            continue
        detail = _run_json(
            [
                exe,
                "--cookies-from-browser",
                "chrome",
                "--dump-single-json",
                "--no-playlist",
                "--no-update",
                webpage_url,
            ],
            timeout=timeout_seconds,
        )
        published_at = _published_at(str(detail.get("upload_date") or ""))
        thumbnails = detail.get("thumbnails") or []
        thumb = _normalize_thumbnail_url(str(thumbnails[-1].get("url")) if thumbnails else "")
        out.append(
            BilibiliVideo(
                video_id=str(detail.get("id") or webpage_url),
                title=str(detail.get("title") or ""),
                channel_id=str(detail.get("uploader_id") or ""),
                channel_title=str(detail.get("uploader") or ""),
                published_at=published_at,
                url=str(detail.get("webpage_url") or webpage_url),
                description=str(detail.get("description") or ""),
                thumbnail_url=thumb,
                duration_seconds=int(float(detail.get("duration") or 0)),
                subscriber_count=0,
                views=int(detail.get("view_count") or 0),
                likes=int(detail.get("like_count") or 0),
                comments=int(detail.get("comment_count") or 0),
                age_hours=_age_hours(published_at),
            )
        )
    return out
