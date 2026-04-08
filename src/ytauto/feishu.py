from __future__ import annotations

from datetime import date, datetime
import base64
import hashlib
import hmac
import json
from collections import defaultdict
import re
from typing import Any

import requests

from .scoring import ScoredVideo


def _today() -> str:
    return date.today().isoformat()


def _sign(timestamp: str, secret: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}"
    h = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256)
    signature = base64.b64encode(h.digest()).decode("utf-8")
    return signature


def _platform_of(video: ScoredVideo) -> str:
    if video.video_id.startswith("bilibili:") or "bilibili.com" in video.url:
        return "Bilibili"
    if video.video_id.startswith("wechat:") or "mp.weixin.qq.com" in video.url:
        return "微信公众号"
    return "YouTube"


def _format_views(video: ScoredVideo) -> str:
    if video.views <= 0:
        return "无播放数据"
    if video.views >= 1_000_000:
        return f"{video.views / 1_000_000:.1f}M views"
    if video.views >= 1_000:
        return f"{video.views / 1_000:.1f}K views"
    return f"{video.views} views"


def _format_published_at(value: str) -> str:
    if not value:
        return "未知时间"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return value


def _published_days_ago(video: ScoredVideo) -> str:
    days = max(0, int(video.age_hours // 24))
    return f"已发布 {days} 日"


def _ratio_heat(ratio: float) -> str:
    if ratio >= 1:
        return "🔥🔥🔥"
    if ratio >= 0.3:
        return "🔥🔥"
    if ratio >= 0.08:
        return "🔥"
    return ""


def _ratio_label(video: ScoredVideo) -> str:
    ratio = float(video.subscriber_view_ratio or 0)
    if ratio <= 0:
        return "暂无"
    heat = _ratio_heat(ratio)
    return f"{ratio:.2f}{(' ' + heat) if heat else ''}"


def _warnings_summary(warnings: list[str]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for warning in warnings:
        source, sep, detail = warning.partition(":")
        rows.append({"source": (source or "未知来源").strip(), "detail": (detail if sep else warning).strip()})
    return rows


def _natural_language_summary(videos: list[ScoredVideo], warnings: list[str]) -> list[str]:
    if not videos:
        lines = ["今天的有效样本不足，暂时不能形成稳定的选题结论。"]
        if warnings:
            lines.append(f"同时有 {len(warnings)} 个来源抓取失败或超时，建议优先排查数据链路。")
        return lines
    grouped: dict[str, list[ScoredVideo]] = defaultdict(list)
    for video in videos:
        grouped[_platform_of(video)].append(video)
    strongest_platform = max(grouped.items(), key=lambda x: sum(v.ohs for v in x[1]) / len(x[1]))[0] if grouped else "当前主平台"
    fastest = max(videos, key=lambda x: x.velocity_vph)
    lines = [
        f"今天最强的整体信号来自 {strongest_platform}，内容方向依然偏向强结果导向、具体工具点名和可落地工作流，这和木子AI研究所一贯的实操教程调性是对齐的。",
        f"起量最快的样本是 {fastest.channel_title} 的《{fastest.title[:28]}》，说明用户更愿意点进“看完就能拿去用”的内容，这类题也更适合你继续用零基础讲法来承接。",
    ]
    if warnings:
        failed = "、".join(item["source"] for item in _warnings_summary(warnings)[:4])
        lines.append(f"需要注意，今天有部分来源抓取失败或超时，主要包括 {failed}，所以这份日报更适合抓方向而不是做绝对排名。")
    return lines[:3]


def _topic_ideas(videos: list[ScoredVideo]) -> list[str]:
    if not videos:
        return []
    fastest = max(videos, key=lambda x: x.velocity_vph)
    overperformer = max(videos, key=lambda x: x.subscriber_view_ratio)
    return [
        f"选题想法 1：拆解《{fastest.title[:24]}》为什么起量快，再做一个“我实测后告诉你值不值得做”的版本。",
        f"选题想法 2：围绕 {overperformer.channel_title[:18]} 的超体量内容，做一期“普通人怎么复制这条思路”的案例分析。",
        "选题想法 3：把今天高频出现的工具/工作流内容，整理成一篇“小白少踩坑、能直接照做、最好还能变现”的实操教程。",
    ]


def _extract_hot_terms(videos: list[ScoredVideo], *, limit: int = 10) -> list[str]:
    stopwords = {
        "ai", "the", "and", "for", "with", "from", "this", "that", "how", "what", "you", "your",
        "一个", "这", "那", "了", "和", "的", "是", "在", "把", "用", "做", "让", "就", "都",
        "教程", "视频", "完整", "实操", "详细", "超详细",
    }
    counts: dict[str, int] = {}
    for video in videos:
        text = f"{video.title} {' '.join(video.content_tags)}"
        parts = re.findall(r"[A-Za-z][A-Za-z0-9\-\+]{2,}|[\u4e00-\u9fff]{2,8}", text)
        for part in parts:
            term = part.strip()
            if not term or term.lower() in stopwords:
                continue
            counts[term] = counts.get(term, 0) + 1
    return [term for term, _ in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:limit]]


def _today_conclusions(videos: list[ScoredVideo]) -> list[str]:
    if not videos:
        return ["- 当前可用样本不足，今天暂时不建议做强判断。"]
    tag_counts: dict[str, int] = {}
    for video in videos:
        for tag in video.content_tags:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
    top_tags = [tag for tag, _ in sorted(tag_counts.items(), key=lambda x: (-x[1], x[0]))[:5]]
    strongest = " / ".join(top_tags[:3]) if top_tags else "AI 教程 / 工具实操"
    second = "、".join(top_tags[3:5]) if len(top_tags) > 3 else "AI 工具测评、趋势解读"
    return [
        f"- 最强需求带：{strongest}",
        f"- 次强需求带：{second}",
        "- 最容易出点击的表达方式：从零到一、别再乱选、实测对比、保姆级、看完就能用",
        "- 内容判断：教程向内容仍是稳定流量池；测评内容要给出清晰对比维度；趋势内容必须绑定具体工具、岗位或赚钱场景。",
    ]


def _need_insights(videos: list[ScoredVideo]) -> list[str]:
    if not videos:
        return ["- 暂无足够样本生成需求洞察。"]
    return [
        "- 高频需求集中在：能不能直接复现、适不适合小白、工作流到底怎么搭。",
        "- 工具类内容里，用户更偏爱：对比 + 实测结果 + 踩坑总结。",
        "- 趋势类话题只有挂钩具体工具、赚钱场景或岗位变化，才更容易拉点击与停留。",
        "- 对木子AI研究所来说，最适合继续放大的仍是“零基础上手 + 中文场景 + 实操案例”组合。",
    ]


def _top_topic_ideas(videos: list[ScoredVideo]) -> list[str]:
    if not videos:
        return ["- 暂无足够样本生成选题建议。"]
    ranked = sorted(videos, key=lambda x: (x.ohs, x.velocity_vph), reverse=True)
    picks: list[tuple[str, str, ScoredVideo]] = []
    seen_markers: set[str] = set()
    for video in ranked:
        tags = set(video.content_tags[:3])
        marker = "default"
        title = ""
        reason = ""
        if ("教程/指南" in tags or "AI 工具" in tags) and "tutorial" not in seen_markers:
            marker = "tutorial"
            title = "做一条“从零到一”的工具实操大教程"
            reason = "高分样本持续说明，用户最买单的还是“看完就能照做”的完整教程型内容。"
        elif ("AI Agent" in tags or "开发者/技术人员" in tags) and "workflow" not in seen_markers:
            marker = "workflow"
            title = "做一条 AI Agent / 工作流落地实战"
            reason = "高位样本证明，工作流题材只有落到具体产出链路，点击和停留才会一起起来。"
        elif ("观点/评论" in tags or "行业新闻" in tags) and "trend" not in seen_markers:
            marker = "trend"
            title = "做一条“趋势 + 工具 + 赚钱场景”的落地分析"
            reason = "趋势内容单讲观点偏虚，把它绑定工具和变现场景后，才更适合你的频道受众。"
        elif video.subscriber_view_ratio > 0.05 and "case" not in seen_markers:
            marker = "case"
            title = "做一条“普通人也能复制”的黑马案例复盘"
            reason = "超体量样本适合拿来做案例拆解，你的优势是把高手玩法翻译成普通人可执行版本。"
        elif "compare" not in seen_markers:
            marker = "compare"
            title = "做一条工具横评或替代方案对比"
            reason = "测评题如果有明确对比维度和结论，很容易承接搜索流量和决策型点击。"
        if marker in seen_markers:
            continue
        seen_markers.add(marker)
        picks.append((title, reason, video))
        if len(picks) >= 5:
            break

    lines: list[str] = []
    for idx, (title, reason, video) in enumerate(picks, start=1):
        lines.append(
            f"{idx}. {title}\n"
            f"为什么做：{reason}\n"
            f"参考样本：[{video.title[:28]}]({video.url})"
        )
    return lines


def _sample_content_lines(videos: list[ScoredVideo], *, limit: int = 5) -> list[str]:
    grouped: dict[str, list[ScoredVideo]] = defaultdict(list)
    for video in videos:
        grouped[_platform_of(video)].append(video)

    blocks: list[str] = []
    for platform, items in sorted(grouped.items(), key=lambda x: len(x[1]), reverse=True):
        ranked = sorted(items, key=lambda x: (x.ohs, x.velocity_vph), reverse=True)[:limit]
        lines = [f"**{platform} TOP {len(ranked)}**"]
        for idx, v in enumerate(ranked, start=1):
            tags = " / ".join(v.content_tags[:3]) or "暂无标签"
            published = _format_published_at(v.published_at).split(" ")[0]
            lines.append(
                f"{idx}. [{v.title[:72]}]({v.url})\n"
                f"{v.channel_title[:24]} | {_format_views(v)} | 播放/粉丝比 {_ratio_label(v)}\n"
                f"OHS {v.ohs:.1f} | {tags} | {published} | {_published_days_ago(v)}"
            )
        blocks.append("\n\n".join(lines))
    return blocks or ["- 暂无样本"]


def _notes_lines(warnings: list[str], public_report_url: str, report_path: str) -> list[str]:
    lines = []
    if warnings:
        sources = "、".join(item["source"] for item in _warnings_summary(warnings)[:6])
        lines.append(f"- 本次自动采集存在失败或超时来源：{sources}。")
    else:
        lines.append("- 本次主要平台已返回可用样本，整体判断可信度相对更高。")
    lines.append("- OHS = 机会热度分，综合互动表现、内容新鲜度和相对热度。")
    if public_report_url:
        lines.append(f"- 可点击完整日报：{public_report_url}（若打不开，请先在 GitHub 仓库设置里启用 Pages 并等待发布生效）")
    else:
        lines.append(f"- HTML 完整版报告已生成到本地：{report_path}")
    return lines


def build_feishu_card(
    *,
    title_prefix: str,
    report_path: str,
    videos: list[ScoredVideo],
    warnings: list[str],
    public_report_url: str = "",
) -> dict[str, Any]:
    total_videos = len(videos)
    grouped: dict[str, list[ScoredVideo]] = defaultdict(list)
    for video in videos:
        grouped[_platform_of(video)].append(video)

    tag_scores: dict[str, list[float]] = {}
    for v in videos:
        for tag in v.content_tags:
            tag_scores.setdefault(tag, []).append(float(v.ohs))

    sorted_tags = sorted(
        (
            {"tag": tag, "avg_ohs": sum(vals) / len(vals), "n": len(vals)}
            for tag, vals in tag_scores.items()
        ),
        key=lambda x: x["avg_ohs"],
        reverse=True,
    )

    best_tag = sorted_tags[0] if sorted_tags else None
    second_tag = sorted_tags[1] if len(sorted_tags) > 1 else None

    summary_paragraph = "\n\n".join(_natural_language_summary(videos, warnings))
    today_lines = _today_conclusions(videos)
    hot_terms = _extract_hot_terms(videos)
    need_lines = _need_insights(videos)
    top_topic_lines = _top_topic_ideas(videos)
    sample_lines = _sample_content_lines(videos)
    notes_lines = _notes_lines(warnings, public_report_url, report_path)

    card = {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True, "enable_forward": True},
            "header": {
                "template": "blue",
                "title": {"tag": "plain_text", "content": f"{title_prefix} · {_today()}"},
            },
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"**整体总结**\n{summary_paragraph}",
                    },
                },
                {
                    "tag": "hr",
                },
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "**一、今日结论**\n" + "\n".join(today_lines),
                    },
                },
                {
                    "tag": "hr",
                },
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "**二、热词观察**\n" + (" / ".join(hot_terms) if hot_terms else "暂无热词"),
                    },
                },
                {
                    "tag": "hr",
                },
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "**三、需求洞察**\n" + "\n".join(need_lines),
                    },
                },
                {
                    "tag": "hr",
                },
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "**四、高潜选题 Top 5**\n" + "\n".join(top_topic_lines),
                    },
                },
                {
                    "tag": "hr",
                },
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "**五、样本内容**\n" + "\n\n".join(sample_lines),
                    },
                },
                {
                    "tag": "hr",
                },
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "**六、说明**\n" + "\n".join(notes_lines),
                    },
                },
                {
                    "tag": "note",
                    "elements": [
                        {
                            "tag": "plain_text",
                            "content": (
                                f"完整 HTML 报告已生成到本地：{report_path}。"
                                + (f" 公开访问链接：{public_report_url}。" if public_report_url else "")
                                + " 公众号样本更适合看选题方向，不建议和视频平台直接拼 OHS。"
                            ),
                        }
                    ],
                },
            ],
        },
    }
    if public_report_url:
        card["card"]["elements"].append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "点击查看完整日报"},
                        "type": "primary",
                        "url": public_report_url,
                    }
                ],
            }
        )
    return card


def post_to_feishu_webhook(*, webhook: str, payload: dict[str, Any], secret: str = "") -> dict[str, Any]:
    body = dict(payload)
    if secret:
        timestamp = str(int(datetime.now().timestamp()))
        body["timestamp"] = timestamp
        body["sign"] = _sign(timestamp, secret)

    resp = requests.post(webhook, json=body, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") not in (0, None):
        raise RuntimeError(f"Feishu webhook failed: {json.dumps(data, ensure_ascii=False)}")
    return data


def _read_tenant_access_token(app_id: str, app_secret: str) -> str:
    resp = requests.post(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 0 or not data.get("tenant_access_token"):
        raise RuntimeError(f"Feishu auth failed: {json.dumps(data, ensure_ascii=False)}")
    return str(data["tenant_access_token"])


def post_to_feishu_app(
    *,
    app_id: str,
    app_secret: str,
    receive_id_type: str,
    receive_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    token = _read_tenant_access_token(app_id, app_secret)
    body = {"receive_id": receive_id}
    if payload.get("msg_type") == "interactive" and "card" in payload:
        body["msg_type"] = "interactive"
        body["content"] = json.dumps(payload["card"], ensure_ascii=False)
    elif payload.get("msg_type") == "text":
        body["msg_type"] = "text"
        body["content"] = json.dumps(payload.get("content") or {}, ensure_ascii=False)
    else:
        raise RuntimeError(f"Unsupported Feishu app payload: {json.dumps(payload, ensure_ascii=False)}")

    resp = requests.post(
        f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type={receive_id_type}",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json=body,
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"Feishu app send failed: {json.dumps(data, ensure_ascii=False)}")
    return data
