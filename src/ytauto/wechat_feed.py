from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import email.utils
import xml.etree.ElementTree as ET
from typing import Any

import requests


@dataclass(frozen=True)
class WechatFeedEntry:
    account_name: str
    title: str
    url: str
    description: str
    published_at: str
    age_hours: float


def _strip(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _find_text(node: ET.Element, names: tuple[str, ...]) -> str:
    for child in list(node):
        if _strip(child.tag) in names:
            return (child.text or "").strip()
    return ""


def _parse_pub_date(value: str) -> str:
    if not value:
        return ""
    try:
        dt = email.utils.parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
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


def fetch_wechat_feed_entries(
    session: requests.Session, account_name: str, feed_url: str, *, limit: int = 10
) -> list[WechatFeedEntry]:
    resp = session.get(
        feed_url,
        timeout=30,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0 Safari/537.36"
        },
    )
    resp.raise_for_status()
    root = ET.fromstring(resp.text)

    out: list[WechatFeedEntry] = []
    channel = root.find("channel")
    items: list[ET.Element]
    if channel is not None:
        items = channel.findall("item")
    else:
        # Atom fallback
        items = [n for n in list(root) if _strip(n.tag) == "entry"]

    for item in items[:limit]:
        title = _find_text(item, ("title",))
        url = _find_text(item, ("link", "id"))
        description = _find_text(item, ("description", "summary", "content"))
        published_at = _parse_pub_date(_find_text(item, ("pubDate", "updated", "published")))
        out.append(
            WechatFeedEntry(
                account_name=account_name,
                title=title,
                url=url,
                description=description,
                published_at=published_at,
                age_hours=_age_hours(published_at),
            )
        )
    return out


def fetch_wechat_feed_entries_safe(
    session: requests.Session, account_name: str, feed_url: str, *, limit: int = 10
) -> tuple[list[WechatFeedEntry], str | None]:
    try:
        return fetch_wechat_feed_entries(session, account_name, feed_url, limit=limit), None
    except Exception as e:
        return [], f"{account_name}: {e}"
