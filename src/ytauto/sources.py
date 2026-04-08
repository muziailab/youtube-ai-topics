from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class YouTubeSource:
    display_name: str
    url: str


@dataclass(frozen=True)
class BilibiliSource:
    display_name: str
    url: str


@dataclass(frozen=True)
class AccountsConfig:
    theme: str
    youtube: list[YouTubeSource]
    bilibili: list[BilibiliSource]
    wechat_accounts: list[str]
    raw: dict[str, Any]


def load_accounts_json(path: str | Path) -> AccountsConfig:
    p = Path(path)
    raw = json.loads(p.read_text(encoding="utf-8"))
    platforms = raw.get("platforms") or {}

    youtube_items: list[YouTubeSource] = []
    for item in platforms.get("youtube") or []:
        url = str((item or {}).get("url") or "").strip()
        if not url:
            continue
        youtube_items.append(
            YouTubeSource(
                display_name=str((item or {}).get("display_name") or "").strip(),
                url=url,
            )
        )

    bilibili_items: list[BilibiliSource] = []
    for item in platforms.get("bilibili") or []:
        url = str((item or {}).get("url") or "").strip()
        if not url:
            continue
        bilibili_items.append(
            BilibiliSource(
                display_name=str((item or {}).get("display_name") or "").strip(),
                url=url,
            )
        )

    wechat_accounts: list[str] = []
    for item in platforms.get("wechat_official_accounts") or []:
        display_name = str((item or {}).get("display_name") or "").strip()
        if display_name:
            wechat_accounts.append(display_name)

    return AccountsConfig(
        theme=str(raw.get("theme") or ""),
        youtube=youtube_items,
        bilibili=bilibili_items,
        wechat_accounts=wechat_accounts,
        raw=raw,
    )
