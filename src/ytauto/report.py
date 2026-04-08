from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, timezone
import html
import json
from pathlib import Path
import re
import shutil
from typing import Any
from urllib.parse import urlparse, urlunparse

from .scoring import ScoredVideo


def _today_str() -> str:
    return date.today().isoformat()


def _format_duration(seconds: int) -> str:
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _format_compact(n: float) -> str:
    value = float(n)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}K"
    return f"{value:.0f}"


def _secure_asset_url(url: str) -> str:
    if not url:
        return ""
    try:
        parsed = urlparse(url)
        if parsed.scheme == "http":
            return urlunparse(parsed._replace(scheme="https"))
    except Exception:
        return url
    return url


def _platform_of(video: ScoredVideo) -> str:
    if video.video_id.startswith("bilibili:") or "bilibili.com" in video.url:
        return "Bilibili"
    if video.video_id.startswith("wechat:") or "mp.weixin.qq.com" in video.url:
        return "微信公众号"
    return "YouTube"


def _warnings_summary(warnings: list[str]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for warning in warnings:
        source, sep, detail = warning.partition(":")
        rows.append({"source": (source or "未知来源").strip(), "detail": (detail if sep else warning).strip()})
    return rows


def _format_published_at(value: str) -> str:
    if not value:
        return "未知时间"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return value


def _published_bucket(video: ScoredVideo) -> str:
    if video.age_hours <= 24:
        return "24h内"
    if video.age_hours <= 72:
        return "24-72h"
    return "72h以上"


def _infer_content_form(video: ScoredVideo) -> str:
    text = f"{video.title} {video.description}".lower()
    rules = [
        ("教程/实操", [r"教程", r"上手", r"实战", r"教学", r"how to", r"step", r"工作流", r"搭建"]),
        ("案例/复盘", [r"案例", r"复盘", r"拆解", r"实测", r"review", r"体验", r"翻车"]),
        ("清单/合集", [r"合集", r"清单", r"推荐", r"汇总", r"盘点", r"模板", r"prompt"]),
        ("资讯/热点", [r"发布", r"更新", r"新闻", r"热点", r"趋势", r"breaking", r"最新"]),
        ("观点/分析", [r"分析", r"判断", r"为什么", r"思考", r"预测", r"对比", r"深度"]),
    ]
    for label, patterns in rules:
        if any(re.search(p, text) for p in patterns):
            return label
    if 0 < video.duration_seconds <= 180:
        return "短内容快报"
    return "通用内容"


def _extract_title_patterns(videos: list[ScoredVideo], *, limit: int = 6) -> list[dict[str, Any]]:
    patterns = {
        "数字开头": re.compile(r"^\s*\d+"),
        "问句标题": re.compile(r"[?？]"),
        "对比型": re.compile(r"(vs|对比|还是|PK)", re.I),
        "工具/产品点名": re.compile(r"(chatgpt|claude|gemini|cursor|midjourney|notion|copilot|agent)", re.I),
        "收益结果导向": re.compile(r"(提升|效率|赚钱|增长|自动化|省时|提效|爆款)"),
        "教程动作导向": re.compile(r"(教你|如何|上手|搭建|实现|制作|写一个|做一个)"),
    }
    rows: list[dict[str, Any]] = []
    total = max(1, len(videos))
    for label, rule in patterns.items():
        matched = [v for v in videos if rule.search(v.title or "")]
        if not matched:
            continue
        rows.append(
            {
                "pattern": label,
                "count": len(matched),
                "coverage": len(matched) / total,
                "avg_ohs": sum(float(v.ohs) for v in matched) / len(matched),
            }
        )
    rows.sort(key=lambda x: (x["avg_ohs"], x["count"]), reverse=True)
    return rows[:limit]


def _aggregate_by_platform(videos: list[ScoredVideo]) -> list[dict[str, Any]]:
    grouped: dict[str, list[ScoredVideo]] = {}
    for video in videos:
        grouped.setdefault(_platform_of(video), []).append(video)

    rows: list[dict[str, Any]] = []
    for platform, items in grouped.items():
        views_items = [v for v in items if v.views > 0]
        avg_views = sum(v.views for v in views_items) / len(views_items) if views_items else 0.0
        avg_velocity = sum(float(v.velocity_vph) for v in items) / len(items)
        avg_ohs = sum(float(v.ohs) for v in items) / len(items)
        avg_sub_ratio = sum(float(v.subscriber_view_ratio) for v in items) / len(items)
        top_video = max(items, key=lambda x: x.ohs)
        top_author_counts: dict[str, int] = {}
        top_tag_counts: dict[str, int] = {}
        bucket_counts = {"24h内": 0, "24-72h": 0, "72h以上": 0}
        for v in items:
            top_author_counts[v.channel_title or "未知作者"] = top_author_counts.get(v.channel_title or "未知作者", 0) + 1
            bucket_counts[_published_bucket(v)] += 1
            for tag in v.content_tags:
                top_tag_counts[tag] = top_tag_counts.get(tag, 0) + 1
        rows.append(
            {
                "platform": platform,
                "sample_count": len(items),
                "avg_views": avg_views,
                "avg_velocity_vph": avg_velocity,
                "avg_ohs": avg_ohs,
                "avg_sub_ratio": avg_sub_ratio,
                "top_video_title": top_video.title,
                "top_video_author": top_video.channel_title,
                "top_video_views": top_video.views,
                "top_video_published_at": _format_published_at(top_video.published_at),
                "top_author": max(top_author_counts.items(), key=lambda x: x[1])[0] if top_author_counts else "暂无",
                "top_tag": max(top_tag_counts.items(), key=lambda x: x[1])[0] if top_tag_counts else "暂无",
                "fresh_24h": bucket_counts["24h内"],
                "fresh_72h": bucket_counts["24-72h"],
                "older": bucket_counts["72h以上"],
            }
        )
    rows.sort(key=lambda x: x["sample_count"], reverse=True)
    return rows


def _aggregate_by_tag(videos: list[ScoredVideo]) -> list[dict[str, Any]]:
    acc: dict[str, dict[str, Any]] = {}
    for v in videos:
        for t in v.content_tags:
            a = acc.setdefault(
                t,
                {
                    "tag": t,
                    "n": 0,
                    "ohs_sum": 0.0,
                    "vi_sum": 0.0,
                    "rb_sum": 0.0,
                    "velocity_sum": 0.0,
                },
            )
            a["n"] += 1
            a["ohs_sum"] += float(v.ohs)
            a["vi_sum"] += float(v.vi)
            a["rb_sum"] += float(v.rb)
            a["velocity_sum"] += float(v.velocity_vph)

    out: list[dict[str, Any]] = []
    for t, a in acc.items():
        n = max(1, int(a["n"]))
        out.append(
            {
                "tag": t,
                "n": int(a["n"]),
                "avg_ohs": float(a["ohs_sum"]) / n,
                "avg_vi": float(a["vi_sum"]) / n,
                "avg_rb": float(a["rb_sum"]) / n,
                "avg_velocity_vph": float(a["velocity_sum"]) / n,
            }
        )
    out.sort(key=lambda x: x["avg_ohs"], reverse=True)
    return out


def _platform_top_videos(videos: list[ScoredVideo], *, limit: int = 5) -> list[dict[str, Any]]:
    grouped: dict[str, list[ScoredVideo]] = {}
    for video in videos:
        grouped.setdefault(_platform_of(video), []).append(video)
    result: list[dict[str, Any]] = []
    for platform, items in grouped.items():
        ranked = sorted(items, key=lambda x: x.ohs, reverse=True)[:limit]
        result.append(
            {
                "platform": platform,
                "items": [
                    {
                        "rank": idx + 1,
                        "title": v.title,
                        "author": v.channel_title,
                        "views": v.views,
                        "published_at": _format_published_at(v.published_at),
                        "url": v.url,
                        "description": v.description,
                        "thumbnail_url": _secure_asset_url(v.thumbnail_url),
                        "duration": _format_duration(v.duration_seconds),
                        "velocity_vph": float(v.velocity_vph),
                        "subscriber_view_ratio": float(v.subscriber_view_ratio),
                        "ohs": float(v.ohs),
                        "content_tags": v.content_tags,
                        "platform": platform,
                    }
                    for idx, v in enumerate(ranked)
                ],
            }
        )
    result.sort(key=lambda x: len(x["items"]), reverse=True)
    return result


def _top_insights(tag_stats: list[dict[str, Any]], videos: list[ScoredVideo]) -> list[dict[str, str]]:
    cards: list[dict[str, str]] = []
    platform_stats = _aggregate_by_platform(videos)
    if tag_stats:
        best_ohs = tag_stats[0]
        cards.append({"k": "平均 OHS 最高标签", "v": f"{best_ohs['tag']} ({best_ohs['avg_ohs']:.1f})"})
        fastest = max(tag_stats, key=lambda x: x["avg_velocity_vph"])
        cards.append({"k": "起量最快标签", "v": f"{fastest['tag']} ({fastest['avg_velocity_vph']:.0f} views/h)"})
    if videos:
        breakout = max(videos, key=lambda x: x.velocity_vph)
        cards.append({"k": "起量最快视频", "v": f"{breakout.title} | {breakout.channel_title}"})
        cards.append({"k": "样本规模", "v": f"{len(videos)} 条视频 / {len({v.channel_id for v in videos})} 个频道"})
    if platform_stats:
        strongest = max(platform_stats, key=lambda x: x["avg_ohs"])
        cards.append({"k": "今日最强平台", "v": f"{strongest['platform']} (平均 OHS {strongest['avg_ohs']:.1f})"})
    return cards[:4]


def _natural_language_summary(
    videos: list[ScoredVideo],
    platform_stats: list[dict[str, Any]],
    tag_stats: list[dict[str, Any]],
    warnings: list[str],
) -> list[str]:
    if not videos:
        lines = ["今天可用样本不足，暂时无法形成稳定的选题判断。"]
        if warnings:
            lines.append(f"当前有 {len(warnings)} 个平台或账号抓取失败，建议优先排查数据源稳定性。")
        return lines

    strongest_platform = max(platform_stats, key=lambda x: x["avg_ohs"]) if platform_stats else None
    freshest_platform = max(platform_stats, key=lambda x: x["fresh_24h"]) if platform_stats else None
    best_tag = tag_stats[0]["tag"] if tag_stats else "暂无"
    fastest = max(videos, key=lambda x: x.velocity_vph)
    lines = [
        f"今天的整体信号更偏向 {strongest_platform['platform'] if strongest_platform else '当前主平台'}，而“{best_tag}”是最值得优先观察的高表现标签。对木子AI研究所来说，这类题更适合被改写成小白可执行、结果明确的教程型内容。",
        f"从起量速度看，{fastest.channel_title} 的《{fastest.title}》最值得重点研究，它说明市场仍然偏好结果导向、工具点名和明确场景的表达方式，这和你频道擅长的“实测后告诉你值不值得做”非常契合。",
    ]
    if freshest_platform and freshest_platform["fresh_24h"] > 0:
        lines.append(
            f"近 24 小时里，{freshest_platform['platform']} 提供了最多的新样本，适合作为今天快反选题的主观察池。"
        )
    if warnings:
        failed = "、".join(item["source"] for item in _warnings_summary(warnings)[:5])
        lines.append(f"今天仍有部分来源抓取失败或超时，主要包括 {failed}，所以这份日报更适合看方向，不适合做过度精确的横向比较。")
    return lines[:4]


def _recommendations(tag_stats: list[dict[str, Any]], videos: list[ScoredVideo]) -> list[str]:
    if not tag_stats or not videos:
        return ["暂无足够数据生成建议。"]

    vi_median = sorted(t["avg_vi"] for t in tag_stats)[len(tag_stats) // 2]
    rb_median = sorted(t["avg_rb"] for t in tag_stats)[len(tag_stats) // 2]

    def quadrant(t: dict[str, Any]) -> str:
        hi_vi = t["avg_vi"] >= vi_median
        hi_rb = t["avg_rb"] >= rb_median
        if hi_vi and hi_rb:
            return "黄金选题"
        if hi_vi and not hi_rb:
            return "常青利器"
        if not hi_vi and hi_rb:
            return "行业权威"
        return "待观察区"

    tops = tag_stats[:8]
    grouped: dict[str, list[str]] = {"黄金选题": [], "常青利器": [], "行业权威": [], "待观察区": []}
    for t in tops:
        grouped[quadrant(t)].append(t["tag"])

    platform_stats = _aggregate_by_platform(videos)
    strongest_platform = max(platform_stats, key=lambda x: x["avg_ohs"]) if platform_stats else None
    freshest_platform = max(platform_stats, key=lambda x: x["fresh_24h"]) if platform_stats else None
    title_patterns = _extract_title_patterns(videos, limit=3)

    recs: list[str] = []
    if grouped["黄金选题"]:
        recs.append(f"今日快反题优先看 {', '.join(grouped['黄金选题'][:3])}，更适合做成“一个视频讲清楚”“小白也能上手”的强结果导向内容。")
    if grouped["常青利器"]:
        recs.append(f"把 {', '.join(grouped['常青利器'][:3])} 做成系列教程、工具清单或工作流拆解，这类题和你频道的实操教学调性更匹配，也更容易积累长尾流量。")
    if grouped["行业权威"]:
        recs.append(f"用 {', '.join(grouped['行业权威'][:3])} 做观点、复盘或框架总结，但建议一定搭配具体工具演示，否则会偏离你频道一贯的“看完就能用”风格。")
    if strongest_platform:
        recs.append(
            f"今天 {strongest_platform['platform']} 的平均 OHS 最高，优先借鉴它的标题包装方式，尤其是“低门槛 + 明确收益 + 真实实测”的表达。"
        )
    if freshest_platform and freshest_platform["fresh_24h"] > 0:
        recs.append(
            f"{freshest_platform['platform']} 在近 24 小时的新样本最多，适合作为今天快反选题的主要观察池，建议优先挑那些能直接落到副业、效率或实际项目里的题。"
        )
    if title_patterns:
        best_pattern = title_patterns[0]
        recs.append(
            f"高表现标题模式偏向“{best_pattern['pattern']}”，覆盖 {best_pattern['count']} 条样本，平均 OHS {best_pattern['avg_ohs']:.1f}。"
        )
    while len(recs) < 3:
        recs.append("标题建议优先写清受众、收益点和具体场景，避免过泛的 AI 大词。")
    return recs[:5]


def _signal_watchlist(videos: list[ScoredVideo]) -> list[dict[str, str]]:
    if not videos:
        return []
    hottest = max(videos, key=lambda x: x.velocity_vph)
    overperformer = max(videos, key=lambda x: x.subscriber_view_ratio)
    freshest = [v for v in videos if v.age_hours <= 24]
    items = [
        {
            "label": "最快起量",
            "value": f"{hottest.title} | {hottest.channel_title} | {hottest.velocity_vph:.0f} views/h",
        },
        {
            "label": "超体量表现",
            "value": f"{overperformer.title} | 播放/粉丝比 {overperformer.subscriber_view_ratio:.2f}",
        },
    ]
    if freshest:
        newest = max(freshest, key=lambda x: x.ohs)
        items.append(
            {
                "label": "24h 新信号",
                "value": f"{newest.title} | {newest.channel_title} | OHS {newest.ohs:.1f}",
            }
        )
    return items


def _topic_ideas(videos: list[ScoredVideo], tag_stats: list[dict[str, Any]], platform_stats: list[dict[str, Any]]) -> list[dict[str, str]]:
    if not videos:
        return []
    top_tag = tag_stats[0]["tag"] if tag_stats else "AI 工具"
    fastest = max(videos, key=lambda x: x.velocity_vph)
    overperformer = max(videos, key=lambda x: x.subscriber_view_ratio)
    strongest_platform = max(platform_stats, key=lambda x: x["avg_ohs"]) if platform_stats else None
    ideas = [
        {
            "title": f"把“{top_tag}”做成一条零基础也能跟着做的完整教程",
            "reason": "你的频道更适合“看完就能上手”的内容，这个标签今天最强，适合直接做成保姆级流程演示。",
        },
        {
            "title": f"拆解《{fastest.title}》为什么起量这么快，并给出你的实操版",
            "reason": "与其只做热点复盘，不如把它改造成“我实测后告诉你值不值得做”的内容，更贴近你频道调性。",
        },
        {
            "title": f"围绕 {overperformer.channel_title} 的超体量表现，做一期“普通人怎么复制”的案例复盘",
            "reason": "播放/粉丝比高，说明内容明显突破了账号常规体量，适合翻译成你擅长的“普通人可落地版本”。",
        },
    ]
    if strongest_platform:
        ideas.append(
            {
                "title": f"单独做一期 {strongest_platform['platform']} 平台热题，聚焦副业、提效或 AI 实际赚钱场景",
                "reason": "你频道的优势不是讲大趋势，而是把热点转成用户立刻能用的收益型内容，这类题更容易承接你的既有受众。",
            }
        )
    return ideas[:4]


def _content_form_stats(videos: list[ScoredVideo], *, limit: int = 6) -> list[dict[str, Any]]:
    grouped: dict[str, list[ScoredVideo]] = {}
    for video in videos:
        grouped.setdefault(_infer_content_form(video), []).append(video)
    rows = []
    for label, items in grouped.items():
        rows.append(
            {
                "form": label,
                "count": len(items),
                "avg_ohs": sum(float(v.ohs) for v in items) / len(items),
                "avg_velocity_vph": sum(float(v.velocity_vph) for v in items) / len(items),
            }
        )
    rows.sort(key=lambda x: (x["avg_ohs"], x["count"]), reverse=True)
    return rows[:limit]


def _data_quality_notes(platform_stats: list[dict[str, Any]]) -> list[str]:
    notes = [
        "YouTube 和 Bilibili 的播放、互动、起量速度更适合横向观察，公众号更适合发现主题源头和观点方向。",
        "公众号样本缺少统一的互动指标，和视频平台的 OHS 不能直接等价比较。",
        "OHS 是 Opportunity Heat Score，可以理解为“机会热度分”，综合了互动表现、内容新鲜度和相对热度，分数越高，越值得优先研究。",
    ]
    for row in platform_stats:
        if row["sample_count"] < 3:
            notes.append(f"{row['platform']} 今日样本仅 {row['sample_count']} 条，解读时要注意偶然性。")
    return notes[:4]


def render_html_report(*, title: str, videos: list[ScoredVideo], warnings: list[str] | None = None) -> str:
    warning_items = warnings or []
    tag_stats = _aggregate_by_tag(videos)
    platform_stats = _aggregate_by_platform(videos)
    platform_top_videos = _platform_top_videos(videos)
    insights = _top_insights(tag_stats, videos)
    recs = _recommendations(tag_stats, videos)
    summary_lines = _natural_language_summary(videos, platform_stats, tag_stats, warning_items)
    signal_watchlist = _signal_watchlist(videos)
    content_form_stats = _content_form_stats(videos)
    title_patterns = _extract_title_patterns(videos)
    topic_ideas = _topic_ideas(videos, tag_stats, platform_stats)
    warning_summary = _warnings_summary(warning_items)
    quality_notes = _data_quality_notes(platform_stats)
    avg_sub_ratio = sum(v.subscriber_view_ratio for v in videos) / len(videos) if videos else 0.0

    tag_labels = [t["tag"] for t in tag_stats]
    tag_avg_ohs = [round(float(t["avg_ohs"]), 3) for t in tag_stats]
    scatter = [
        {
            "x": round(float(t["avg_vi"]), 3),
            "y": round(float(t["avg_rb"]), 3),
            "label": t["tag"],
            "n": int(t["n"]),
        }
        for t in tag_stats
    ]

    data_blob = {
        "generated_date": _today_str(),
        "tag_stats": tag_stats,
        "videos": [asdict(v) for v in videos],
        "charts": {"tag_labels": tag_labels, "tag_avg_ohs": tag_avg_ohs, "scatter": scatter},
        "insights": insights,
        "recommendations": recs,
        "summary_lines": summary_lines,
        "platform_stats": platform_stats,
        "platform_top_videos": platform_top_videos,
        "topic_ideas": topic_ideas,
        "warnings": warning_summary,
        "signal_watchlist": signal_watchlist,
        "content_form_stats": content_form_stats,
        "title_patterns": title_patterns,
        "quality_notes": quality_notes,
        "avg_sub_ratio": avg_sub_ratio,
    }
    data_json = json.dumps(data_blob, ensure_ascii=False)
    safe_title = html.escape(title)

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{safe_title}</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800&display=swap" rel="stylesheet">
    <script src="https://cdn.tailwindcss.com"></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
      :root {{
        --card: rgba(17, 24, 39, 0.82);
        --card2: rgba(31, 41, 55, 0.72);
        --accent: rgba(56, 189, 248, 0.95);
        --warm: rgba(251, 191, 36, 0.95);
      }}
      html, body {{ font-family: Inter, ui-sans-serif, system-ui; }}
      body {{
        background: radial-gradient(1200px 600px at 15% 10%, rgba(56,189,248,0.22), transparent 60%),
                    radial-gradient(900px 500px at 85% 18%, rgba(34,197,94,0.16), transparent 55%),
                    linear-gradient(180deg, #08111f 0%, #060913 100%);
      }}
      .hero {{
        background:
          linear-gradient(135deg, rgba(14,165,233,0.18), rgba(251,191,36,0.10)),
          rgba(15, 23, 42, 0.75);
        border: 1px solid rgba(125, 211, 252, 0.18);
        box-shadow: 0 24px 60px rgba(0,0,0,0.30);
      }}
      .card {{
        background: var(--card);
        border: 1px solid rgba(148,163,184,0.14);
        box-shadow: 0 20px 55px rgba(0,0,0,0.35);
        backdrop-filter: blur(14px);
      }}
      .card:hover {{ transform: translateY(-2px); }}
      .soft {{
        background: var(--card2);
        border: 1px solid rgba(148,163,184,0.14);
        backdrop-filter: blur(10px);
      }}
      .metric-chip {{
        background: rgba(15, 23, 42, 0.45);
        border: 1px solid rgba(148,163,184,0.18);
      }}
      .title-link {{
        text-wrap: balance;
      }}
      .video-card {{
        position: relative;
        overflow: hidden;
      }}
      .video-card::after {{
        content: "";
        position: absolute;
        inset: auto -20% -45% auto;
        width: 180px;
        height: 180px;
        background: radial-gradient(circle, rgba(56,189,248,0.16), transparent 65%);
        pointer-events: none;
      }}
      .score-pill {{
        background: linear-gradient(135deg, rgba(14,165,233,0.24), rgba(251,191,36,0.14));
        border: 1px solid rgba(125, 211, 252, 0.22);
      }}
      .meta-line {{
        color: rgba(226,232,240,0.88);
      }}
    </style>
  </head>
  <body class="text-slate-100">
    <main class="max-w-7xl mx-auto px-4 py-10">
      <header class="hero rounded-3xl p-6 md:p-8 mb-8">
        <div class="text-xs tracking-[0.32em] text-sky-200/80">DAILY SIGNAL REPORT</div>
        <div class="flex flex-col md:flex-row md:items-end md:justify-between gap-6 mt-3">
          <div>
            <h1 class="text-3xl md:text-5xl font-extrabold">{safe_title}</h1>
            <div class="text-slate-300 mt-3 max-w-3xl">围绕高表现内容、平台差异和可执行选题机会，帮助你更快判断今天该拍什么、怎么拍。</div>
          </div>
          <div class="soft rounded-2xl px-4 py-3 min-w-[220px]">
            <div class="text-xs uppercase tracking-[0.24em] text-slate-400">Generated</div>
            <div class="mt-2 text-lg font-semibold"><span id="genDate"></span></div>
          </div>
        </div>
      </header>

      <section class="card rounded-2xl p-6 transition-transform duration-200 mb-10">
        <div class="flex items-baseline justify-between">
          <h2 class="text-xl font-bold">整体总结</h2>
          <div class="text-xs text-slate-400">先用自然语言说明今天发生了什么</div>
        </div>
        <div class="space-y-4 mt-5 text-slate-200/90 leading-7" id="summaryNarrative"></div>
      </section>

      <section class="grid grid-cols-1 md:grid-cols-4 gap-4 mb-10" id="insightCards"></section>

      <section class="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-10">
        <div class="card rounded-2xl p-6 transition-transform duration-200">
          <h2 class="text-xl font-bold">推荐选题想法</h2>
          <div class="space-y-3 mt-4" id="topicIdeas"></div>
        </div>
        <div class="card rounded-2xl p-6 transition-transform duration-200">
          <h2 class="text-xl font-bold">抓取异常与覆盖提示</h2>
          <div class="space-y-3 mt-4" id="warningList"></div>
        </div>
      </section>

      <section class="card rounded-2xl p-6 transition-transform duration-200 mb-10">
        <div class="flex items-baseline justify-between">
          <h2 class="text-xl font-bold">平台总览</h2>
          <div class="text-xs text-slate-400">按平台拆看样本规模、热度和新鲜度</div>
        </div>
        <div class="grid grid-cols-1 xl:grid-cols-3 gap-4 mt-5" id="platformOverview"></div>
      </section>

      <section class="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-10">
        <div class="card rounded-2xl p-6 transition-transform duration-200">
          <div class="flex items-baseline justify-between">
            <h2 class="text-xl font-bold">标签热度排名 (平均 OHS)</h2>
            <div class="text-xs text-slate-400">按标签聚合</div>
          </div>
          <div class="mt-4"><canvas id="barOhs"></canvas></div>
        </div>
        <div class="card rounded-2xl p-6 transition-transform duration-200">
          <div class="flex items-baseline justify-between">
            <h2 class="text-xl font-bold">标签价值矩阵 (VI vs RB)</h2>
            <div class="text-xs text-slate-400">气泡大小: 样本数</div>
          </div>
          <div class="mt-4"><canvas id="scatterViRb"></canvas></div>
        </div>
      </section>

      <section class="card rounded-2xl p-6 transition-transform duration-200 mb-10">
        <div class="flex items-baseline justify-between">
          <h2 class="text-xl font-bold">分平台 TOP 5 爆款内容</h2>
          <div class="text-xs text-slate-400">作者 / 播放量 / 发布时间 / 起量速度 / 超体量表现 / OHS 机会热度分</div>
        </div>
        <div class="space-y-8 mt-5" id="top5ByPlatform"></div>
        <div class="soft rounded-xl p-4 mt-5 text-slate-200/90" id="top5Note"></div>
      </section>

      <section class="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-10">
        <div class="card rounded-2xl p-6 transition-transform duration-200">
          <h2 class="text-xl font-bold">机会矩阵 (2x2)</h2>
          <div class="text-slate-400 text-sm mt-1">基于标签 VI / RB 的中位数分割</div>
          <div class="grid grid-cols-2 gap-3 mt-4" id="matrix"></div>
        </div>
        <div class="card rounded-2xl p-6 transition-transform duration-200">
          <h2 class="text-xl font-bold">选题策略建议</h2>
          <ol class="mt-4 space-y-3 list-decimal list-inside" id="recs"></ol>
        </div>
      </section>

      <section class="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-10">
        <div class="card rounded-2xl p-6 transition-transform duration-200">
          <h2 class="text-xl font-bold">今日信号看板</h2>
          <div class="space-y-3 mt-4" id="signalWatchlist"></div>
        </div>
        <div class="card rounded-2xl p-6 transition-transform duration-200">
          <h2 class="text-xl font-bold">高表现内容形态</h2>
          <div class="space-y-3 mt-4" id="contentForms"></div>
        </div>
        <div class="card rounded-2xl p-6 transition-transform duration-200">
          <h2 class="text-xl font-bold">高表现标题模式</h2>
          <div class="space-y-3 mt-4" id="titlePatterns"></div>
        </div>
      </section>

      <section class="card rounded-2xl p-6 transition-transform duration-200 mb-10">
        <div class="flex items-baseline justify-between">
          <h2 class="text-xl font-bold">数据解释提醒</h2>
          <div class="text-xs text-slate-400">避免跨平台误读</div>
        </div>
        <ul class="mt-4 space-y-3 list-disc list-inside text-slate-200/90" id="qualityNotes"></ul>
      </section>

      <footer class="text-xs text-slate-500">
        <div>数据来源：YouTube / Bilibili / 微信公众号 + Gemini 标题打标</div>
      </footer>
    </main>

    <script>
      const DATA = {data_json};
      document.getElementById('genDate').textContent = DATA.generated_date;

      function escapeHtml(s) {{
        return String(s ?? '').replace(/[&<>"']/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}})[m]);
      }}
      function compact(n) {{
        const v = Number(n || 0);
        if (v >= 1000000) return (v / 1000000).toFixed(1) + 'M';
        if (v >= 1000) return (v / 1000).toFixed(1) + 'K';
        return String(Math.round(v));
      }}
      function durationLabel(seconds) {{
        const total = Math.max(0, Number(seconds || 0));
        const h = Math.floor(total / 3600);
        const m = Math.floor((total % 3600) / 60);
        const s = Math.floor(total % 60);
        if (h > 0) return `${{h}}:${{String(m).padStart(2, '0')}}:${{String(s).padStart(2, '0')}}`;
        return `${{m}}:${{String(s).padStart(2, '0')}}`;
      }}
      function ratioHeat(ratio) {{
        const r = Number(ratio || 0);
        if (r >= 1) return '🔥🔥🔥';
        if (r >= 0.3) return '🔥🔥';
        if (r >= 0.08) return '🔥';
        return '';
      }}
      function ratioLabel(ratio) {{
        const r = Number(ratio || 0);
        if (r <= 0) return '暂无';
        const heat = ratioHeat(r);
        return `${{r.toFixed(2)}}${{heat ? ' ' + heat : ''}}`;
      }}
      function publishedDateOnly(value) {{
        return String(value || '').split(' ')[0] || '未知日期';
      }}
      function publishedDays(value) {{
        const date = new Date(value);
        if (Number.isNaN(date.getTime())) return '已发布未知';
        const now = new Date();
        const diff = Math.max(0, Math.floor((now.getTime() - date.getTime()) / (1000 * 60 * 60 * 24)));
        return `已发布 ${{diff}} 日`;
      }}

      const cards = document.getElementById('insightCards');
      for (const c of DATA.insights) {{
        const el = document.createElement('div');
        el.className = 'card rounded-2xl p-5 transition-transform duration-200 hover:scale-[1.01]';
        el.innerHTML = `
          <div class="text-xs tracking-widest text-slate-400">${{escapeHtml(c.k)}}</div>
          <div class="mt-2 text-sm font-semibold text-slate-100">${{escapeHtml(c.v)}}</div>
        `;
        cards.appendChild(el);
      }}

      const summaryNarrative = document.getElementById('summaryNarrative');
      for (const line of DATA.summary_lines || []) {{
        const p = document.createElement('p');
        p.textContent = line;
        summaryNarrative.appendChild(p);
      }}

      const topicIdeas = document.getElementById('topicIdeas');
      for (const item of DATA.topic_ideas || []) {{
        const el = document.createElement('div');
        el.className = 'soft rounded-xl p-4';
        el.innerHTML = `<div class="font-semibold">${{escapeHtml(item.title)}}</div><div class="mt-2 text-sm text-slate-300">${{escapeHtml(item.reason)}}</div>`;
        topicIdeas.appendChild(el);
      }}

      const warningList = document.getElementById('warningList');
      if ((DATA.warnings || []).length) {{
        for (const item of DATA.warnings) {{
          const el = document.createElement('div');
          el.className = 'soft rounded-xl p-4 border border-amber-400/20';
          el.innerHTML = `<div class="font-semibold text-amber-200">${{escapeHtml(item.source)}}</div><div class="mt-2 text-sm text-slate-300">${{escapeHtml(item.detail)}}</div>`;
          warningList.appendChild(el);
        }}
      }} else {{
        const el = document.createElement('div');
        el.className = 'soft rounded-xl p-4';
        el.textContent = '今天所有已配置平台都成功返回了可用样本，没有额外的抓取失败提示。';
        warningList.appendChild(el);
      }}

      const platformOverview = document.getElementById('platformOverview');
      for (const p of DATA.platform_stats || []) {{
        const el = document.createElement('section');
        el.className = 'soft rounded-2xl p-5';
        el.innerHTML = `
          <div class="flex items-start justify-between gap-3">
            <div>
              <div class="text-xs tracking-widest text-slate-400">${{escapeHtml(p.platform)}}</div>
              <div class="mt-1 text-2xl font-extrabold">${{escapeHtml(String(p.sample_count))}}</div>
              <div class="text-sm text-slate-400">样本数</div>
            </div>
            <div class="text-right text-xs text-slate-400">
              <div>24h 内 ${{p.fresh_24h}}</div>
              <div>24-72h ${{p.fresh_72h}}</div>
              <div>72h+ ${{p.older}}</div>
            </div>
          </div>
          <div class="grid grid-cols-2 gap-3 mt-4 text-sm">
            <div><span class="text-slate-400">平均 OHS</span><div class="font-semibold mt-1">${{Number(p.avg_ohs).toFixed(1)}}</div></div>
            <div><span class="text-slate-400">平均起量</span><div class="font-semibold mt-1">${{compact(p.avg_velocity_vph)}} views/h</div></div>
            <div><span class="text-slate-400">头部标签</span><div class="font-semibold mt-1">${{escapeHtml(p.top_tag || '暂无')}}</div></div>
            <div><span class="text-slate-400">高频作者</span><div class="font-semibold mt-1">${{escapeHtml(p.top_author || '暂无')}}</div></div>
          </div>
          <div class="mt-4 text-sm text-slate-300">
            <div class="text-slate-400">平台内最佳样本</div>
            <div class="mt-1 font-semibold">${{escapeHtml(p.top_video_title || '')}}</div>
            <div class="mt-1 text-xs text-slate-400">${{escapeHtml(p.top_video_author || '')}} | ${{compact(p.top_video_views || 0)}} views | ${{escapeHtml(p.top_video_published_at || '')}}</div>
          </div>
        `;
        platformOverview.appendChild(el);
      }}

      new Chart(document.getElementById('barOhs'), {{
        type: 'bar',
        data: {{
          labels: DATA.charts.tag_labels,
          datasets: [{{ label: '平均 OHS', data: DATA.charts.tag_avg_ohs, backgroundColor: 'rgba(59,130,246,0.55)', borderColor: 'rgba(59,130,246,0.95)', borderWidth: 1 }}]
        }},
        options: {{
          responsive: true,
          plugins: {{ legend: {{ display: false }}, tooltip: {{ enabled: true }} }},
          scales: {{
            x: {{ ticks: {{ color: 'rgba(226,232,240,0.85)' }}, grid: {{ color: 'rgba(148,163,184,0.10)' }} }},
            y: {{ ticks: {{ color: 'rgba(226,232,240,0.85)' }}, grid: {{ color: 'rgba(148,163,184,0.10)' }} }}
          }}
        }}
      }});

      const scatterPoints = DATA.charts.scatter.map(p => ({{x: p.x, y: p.y, r: Math.min(14, 4 + Math.sqrt(p.n) * 2), label: p.label, n: p.n}}));
      new Chart(document.getElementById('scatterViRb'), {{
        type: 'bubble',
        data: {{ datasets: [{{ label: '标签', data: scatterPoints, backgroundColor: 'rgba(16,185,129,0.35)', borderColor: 'rgba(16,185,129,0.9)', borderWidth: 1 }}] }},
        options: {{
          responsive: true,
          plugins: {{
            tooltip: {{
              callbacks: {{
                label: (ctx) => {{
                  const p = ctx.raw;
                  return `${{p.label}}  VI=${{p.x}}  RB=${{p.y}}  n=${{p.n}}`;
                }}
              }}
            }},
            legend: {{ display: false }}
          }},
          scales: {{
            x: {{ title: {{ display: true, text: '平均 VI', color: 'rgba(226,232,240,0.85)' }}, ticks: {{ color: 'rgba(226,232,240,0.85)' }}, grid: {{ color: 'rgba(148,163,184,0.10)' }} }},
            y: {{ title: {{ display: true, text: '平均 RB', color: 'rgba(226,232,240,0.85)' }}, ticks: {{ color: 'rgba(226,232,240,0.85)' }}, grid: {{ color: 'rgba(148,163,184,0.10)' }} }}
          }}
        }}
      }});

      const top5ByPlatform = document.getElementById('top5ByPlatform');
      for (const group of DATA.platform_top_videos || []) {{
        const section = document.createElement('section');
        section.innerHTML = `<div class="flex items-baseline justify-between"><h3 class="text-lg font-bold">${{escapeHtml(group.platform)}}</h3><div class="text-xs text-slate-400">按 OHS 从高到低</div></div>`;
        const grid = document.createElement('div');
        grid.className = 'grid grid-cols-1 xl:grid-cols-2 gap-4 mt-4';
        for (const v of group.items || []) {{
          const desc = (v.description || '').trim();
          const shortDesc = desc.length > 180 ? desc.slice(0, 180) + '...' : desc;
          const tags = (v.content_tags || []).slice(0, 4).join(' / ') || '暂无标签';
          const ratio = Number(v.subscriber_view_ratio || 0);
          const ratioText = ratioLabel(ratio);
          const card = document.createElement('article');
          card.className = 'video-card soft rounded-2xl overflow-hidden';
          const media = v.thumbnail_url
            ? `
            <div class="media-shell bg-slate-900/50 aspect-video overflow-hidden border-b border-slate-800/60">
              <img src="${{escapeHtml(v.thumbnail_url)}}" alt="" referrerpolicy="no-referrer" loading="lazy" onerror="this.closest('.media-shell')?.remove()" class="w-full h-full object-cover object-center" />
            </div>`
            : '';
          const contentClass = 'block';
          card.innerHTML = `
            <div class="${{contentClass}}">
              ${{media}}
              <div class="p-4 md:p-5">
                <div class="flex items-start justify-between gap-4">
                  <div>
                    <div class="text-xs tracking-widest text-slate-400">${{escapeHtml(group.platform)}} · TOP ${{v.rank}}</div>
                    <a href="${{escapeHtml(v.url)}}" target="_blank" rel="noreferrer" class="title-link block mt-2 text-base md:text-lg font-semibold text-slate-50 hover:text-sky-300">${{escapeHtml(v.title)}}</a>
                    <div class="meta-line mt-3 text-sm">${{escapeHtml(v.author || '')}} | ${{compact(v.views || 0)}} views | 播放/粉丝比 ${{escapeHtml(ratioText)}}</div>
                    <div class="mt-2 text-xs text-slate-400">OHS ${{Number(v.ohs).toFixed(1)}} | ${{escapeHtml(tags)}} | ${{escapeHtml(publishedDateOnly(v.published_at || ''))}} | ${{escapeHtml(publishedDays(v.published_at || ''))}}</div>
                  </div>
                  <div class="score-pill shrink-0 rounded-2xl px-3 py-2 text-right">
                    <div class="text-lg font-bold">${{Number(v.ohs).toFixed(1)}}</div>
                    <div class="text-[11px] text-slate-300">OHS</div>
                  </div>
                </div>
                <div class="mt-4 flex flex-wrap gap-2 text-xs">
                  <span class="metric-chip rounded-full px-3 py-1">${{compact(v.velocity_vph)}} views/h</span>
                  <span class="metric-chip rounded-full px-3 py-1">时长 ${{escapeHtml(v.duration || '0:00')}}</span>
                  ${{shortDesc ? `<span class="metric-chip rounded-full px-3 py-1">${{escapeHtml(shortDesc.slice(0, 28) + (shortDesc.length > 28 ? '...' : ''))}}</span>` : ''}}
                </div>
              </div>
            </div>
          `;
          grid.appendChild(card);
        }}
        section.appendChild(grid);
        top5ByPlatform.appendChild(section);
      }}
      document.getElementById('top5Note').textContent =
        DATA.videos.length ? `当前样本的平均播放/订阅比约为 ${{(Number(DATA.avg_sub_ratio || 0) * 100).toFixed(1)}}%。这个值能帮助你判断内容是否“超出账号体量正常表现”。分平台看时更有参考价值，尤其不要把公众号和视频平台直接横向排名。` : '暂无数据。';

      const viVals = DATA.tag_stats.map(t => t.avg_vi).sort((a,b)=>a-b);
      const rbVals = DATA.tag_stats.map(t => t.avg_rb).sort((a,b)=>a-b);
      const viMed = viVals.length ? viVals[Math.floor(viVals.length / 2)] : 0;
      const rbMed = rbVals.length ? rbVals[Math.floor(rbVals.length / 2)] : 0;
      const buckets = {{ '黄金选题': [], '常青利器': [], '行业权威': [], '待观察区': [] }};
      for (const t of DATA.tag_stats) {{
        const hiVi = t.avg_vi >= viMed;
        const hiRb = t.avg_rb >= rbMed;
        const key = hiVi && hiRb ? '黄金选题' : hiVi && !hiRb ? '常青利器' : !hiVi && hiRb ? '行业权威' : '待观察区';
        buckets[key].push(t);
      }}

      const matrix = document.getElementById('matrix');
      const cells = [
        {{k: '黄金选题', d: '高 VI & 高 RB', c: 'border-emerald-400/40'}},
        {{k: '常青利器', d: '高 VI & 低 RB', c: 'border-sky-400/40'}},
        {{k: '行业权威', d: '低 VI & 高 RB', c: 'border-amber-400/40'}},
        {{k: '待观察区', d: '低 VI & 低 RB', c: 'border-slate-400/25'}}
      ];
      for (const cell of cells) {{
        const el = document.createElement('div');
        el.className = `soft rounded-2xl p-4 border ${{cell.c}}`;
        const tags = (buckets[cell.k] || []).slice(0, 6).map(x => x.tag);
        el.innerHTML = `
          <div class="text-sm font-bold">${{cell.k}}</div>
          <div class="text-xs text-slate-400 mt-0.5">${{cell.d}}</div>
          <div class="flex flex-wrap gap-2 mt-3">
            ${{tags.map(t => `<span class="px-2 py-0.5 rounded-full text-xs bg-slate-900/30 border border-slate-700/40">${{escapeHtml(t)}}</span>`).join('') || '<span class="text-xs text-slate-500">暂无</span>'}}
          </div>
        `;
        matrix.appendChild(el);
      }}

      const recs = document.getElementById('recs');
      for (const r of DATA.recommendations) {{
        const li = document.createElement('li');
        li.className = 'text-slate-200/90';
        li.textContent = r;
        recs.appendChild(li);
      }}

      const signalWatchlist = document.getElementById('signalWatchlist');
      for (const item of DATA.signal_watchlist || []) {{
        const el = document.createElement('div');
        el.className = 'soft rounded-xl p-3';
        el.innerHTML = `<div class="text-xs text-slate-400">${{escapeHtml(item.label)}}</div><div class="mt-1 text-sm font-semibold">${{escapeHtml(item.value)}}</div>`;
        signalWatchlist.appendChild(el);
      }}

      const contentForms = document.getElementById('contentForms');
      for (const item of DATA.content_form_stats || []) {{
        const el = document.createElement('div');
        el.className = 'soft rounded-xl p-3';
        el.innerHTML = `<div class="flex items-center justify-between gap-3"><div class="font-semibold">${{escapeHtml(item.form)}}</div><div class="text-xs text-slate-400">${{item.count}} 条</div></div><div class="mt-2 text-sm text-slate-300">平均 OHS ${{Number(item.avg_ohs).toFixed(1)}} · 平均起量 ${{compact(item.avg_velocity_vph)}} views/h</div>`;
        contentForms.appendChild(el);
      }}

      const titlePatterns = document.getElementById('titlePatterns');
      for (const item of DATA.title_patterns || []) {{
        const el = document.createElement('div');
        el.className = 'soft rounded-xl p-3';
        el.innerHTML = `<div class="flex items-center justify-between gap-3"><div class="font-semibold">${{escapeHtml(item.pattern)}}</div><div class="text-xs text-slate-400">${{item.count}} 条</div></div><div class="mt-2 text-sm text-slate-300">覆盖率 ${{(Number(item.coverage || 0) * 100).toFixed(0)}}% · 平均 OHS ${{Number(item.avg_ohs).toFixed(1)}}</div>`;
        titlePatterns.appendChild(el);
      }}

      const qualityNotes = document.getElementById('qualityNotes');
      for (const note of DATA.quality_notes || []) {{
        const li = document.createElement('li');
        li.textContent = note;
        qualityNotes.appendChild(li);
      }}
    </script>
  </body>
</html>
"""


def write_report(
    output_dir: str | Path,
    html_str: str,
    *,
    prefix: str = "report",
    latest_filename: str | None = None,
    mirror_output_dir: str | Path | None = None,
) -> Path:
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{prefix}-{_today_str()}.html"
    p.write_text(html_str, encoding="utf-8")
    if latest_filename:
        latest_path = out_dir / latest_filename
        shutil.copyfile(p, latest_path)
        if mirror_output_dir:
            mirror_dir = Path(mirror_output_dir)
            mirror_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, mirror_dir / latest_filename)
    return p
