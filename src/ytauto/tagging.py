from __future__ import annotations

import re


RULES: list[tuple[str, list[str]]] = [
    ("AI Agent", [r"\bagent\b", r"智能体", r"工作流", r"workflow", r"automation", r"自动化"]),
    ("教程/指南", [r"教程", r"指南", r"怎么", r"手把手", r"入门", r"完整", r"步骤"]),
    ("行业新闻", [r"发布", r"更新", r"上线", r"融资", r"新闻", r"新品", r"模型"]),
    ("观点/评论", [r"为什么", r"看法", r"评论", r"趋势", r"复盘", r"盘点"]),
    ("开发者/技术人员", [r"代码", r"开发", r"编程", r"api", r"github", r"开源", r"工程"]),
    ("AI 工具", [r"工具", r"tool", r"效率", r"插件", r"产品"]),
]


def rule_based_tags(title: str, *, min_tags: int = 2, max_tags: int = 4) -> list[str]:
    text = (title or "").strip().lower()
    tags: list[str] = []
    for tag, patterns in RULES:
        if any(re.search(p, text, flags=re.I) for p in patterns):
            if tag not in tags:
                tags.append(tag)
    if not tags:
        tags = ["AI 工具", "观点/评论"]
    elif len(tags) == 1:
        if tags[0] != "AI 工具":
            tags.append("AI 工具")
        else:
            tags.append("教程/指南")
    return tags[:max_tags]

