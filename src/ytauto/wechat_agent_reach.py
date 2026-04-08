from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess


@dataclass(frozen=True)
class WechatArticle:
    account_name: str
    title: str
    url: str
    description: str
    published_at: str
    age_hours: float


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


def search_wechat_articles_via_agent_reach(
    query: str,
    *,
    limit: int = 5,
    timeout_seconds: int | None = None,
) -> list[WechatArticle]:
    agent_reach_python = Path("/Users/wujiaqi/.local/pipx/venvs/agent-reach/bin/python")
    if not agent_reach_python.exists():
        raise RuntimeError(f"Agent-Reach python not found: {agent_reach_python}")

    certifi_code = "import certifi; print(certifi.where())"
    certifi_res = subprocess.run(
        [str(agent_reach_python), "-c", certifi_code],
        check=True,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    certifi_path = certifi_res.stdout.strip()

    code = f"""
import asyncio, json
from miku_ai import get_wexin_article

async def s():
    items = await get_wexin_article({query!r}, {limit})
    out = []
    for a in items:
        raw = a if isinstance(a, dict) else getattr(a, "__dict__", {{}})
        out.append({{
            "title": raw.get("title", ""),
            "url": raw.get("url", ""),
            "description": raw.get("digest", "") or raw.get("summary", "") or "",
            "published_at": raw.get("publish_time", "") or raw.get("datetime", "") or "",
        }})
    print(json.dumps(out, ensure_ascii=False))

asyncio.run(s())
"""
    env = os.environ.copy()
    if certifi_path:
        env["SSL_CERT_FILE"] = certifi_path
        env["REQUESTS_CA_BUNDLE"] = certifi_path
        env["CURL_CA_BUNDLE"] = certifi_path

    res = subprocess.run(
        [str(agent_reach_python), "-c", code],
        check=True,
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout_seconds,
    )
    data = json.loads(res.stdout.strip() or "[]")
    out: list[WechatArticle] = []
    for item in data:
        published_at = str(item.get("published_at") or "")
        out.append(
            WechatArticle(
                account_name=query,
                title=str(item.get("title") or ""),
                url=str(item.get("url") or ""),
                description=str(item.get("description") or ""),
                published_at=published_at,
                age_hours=_age_hours(published_at),
            )
        )
    return out


def search_wechat_articles_via_agent_reach_safe(
    query: str,
    *,
    limit: int = 5,
    timeout_seconds: int | None = None,
) -> tuple[list[WechatArticle], str | None]:
    try:
        return search_wechat_articles_via_agent_reach(query, limit=limit, timeout_seconds=timeout_seconds), None
    except Exception as e:
        return [], f"{query}: {e}"
