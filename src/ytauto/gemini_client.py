from __future__ import annotations

import json
import random
import time
from typing import Any

import requests

from .tag_cache import TagCache
from .tagging import rule_based_tags


GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"


SYSTEM_INSTRUCTION = (
    "你是一位视频内容标签专家。你的任务是根据提供的视频标题，提取 2 到 4 个最相关的、精炼的中文内容标签，并以 JSON 格式返回。"
    "标签类别包括但不限于: 教程/指南、AI Agent、观点/评论、行业新闻、开发者/技术人员。"
)


def _sleep_backoff(attempt: int, initial: float, max_sleep: float) -> None:
    # Exponential backoff with jitter
    base = initial * (2 ** max(0, attempt))
    sleep_s = min(max_sleep, base) * (0.6 + random.random() * 0.8)
    time.sleep(sleep_s)


def _extract_text(resp_json: dict[str, Any]) -> str:
    # v1beta generateContent response
    candidates = resp_json.get("candidates") or []
    if not candidates:
        return ""
    content = (candidates[0].get("content") or {})
    parts = content.get("parts") or []
    if not parts:
        return ""
    text = parts[0].get("text")
    return str(text or "")


def _normalize_tags(tags: list[Any]) -> list[str]:
    cleaned: list[str] = []
    for t in tags:
        s = str(t).strip()
        if not s:
            continue
        if s not in cleaned:
            cleaned.append(s)
    return cleaned


class GeminiTagger:
    def __init__(
        self,
        api_key: str,
        model: str,
        cache: TagCache,
        *,
        max_retries: int = 6,
        initial_sleep_seconds: float = 1.0,
        max_sleep_seconds: float = 20.0,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.cache = cache
        self.max_retries = max_retries
        self.initial_sleep_seconds = initial_sleep_seconds
        self.max_sleep_seconds = max_sleep_seconds
        self.session = requests.Session()

    def close(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass

    def tag_title(self, title: str) -> list[str]:
        if not self.api_key:
            return rule_based_tags(title)
        cached = self.cache.get(title, self.model)
        if cached:
            return cached.tags

        url = f"{GEMINI_API_BASE}/models/{self.model}:generateContent"
        params = {"key": self.api_key}

        # Prefer structured JSON response if supported. If model doesn't support responseMimeType,
        # we still parse from text as a fallback.
        payload = {
            "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
            "contents": [
                {"role": "user", "parts": [{"text": f"标题：{title}\n\n请只输出 JSON。"}]}
            ],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }

        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                r = self.session.post(url, params=params, json=payload, timeout=45)
                if r.status_code in (429, 500, 502, 503, 504):
                    raise requests.HTTPError(f"retryable status {r.status_code}: {r.text[:200]}")
                r.raise_for_status()
                data = r.json()

                # Try parse as JSON first.
                text = _extract_text(data).strip()
                obj: Any
                try:
                    obj = json.loads(text)
                except Exception:
                    # Some models may return a JSON snippet plus extra text; try to salvage.
                    start = text.find("{")
                    end = text.rfind("}")
                    if start != -1 and end != -1 and end > start:
                        obj = json.loads(text[start : end + 1])
                    else:
                        raise ValueError(f"Gemini did not return JSON. raw={text[:200]}")

                tags = obj.get("content_tags") if isinstance(obj, dict) else None
                if not isinstance(tags, list):
                    raise ValueError(f"Invalid JSON shape: {obj}")

                norm = _normalize_tags(tags)
                if not (2 <= len(norm) <= 4):
                    raise ValueError(f"content_tags must be 2..4, got {len(norm)}: {norm}")

                self.cache.put(title, self.model, norm)
                return norm
            except Exception as e:
                last_err = e
                if attempt >= self.max_retries:
                    break
                _sleep_backoff(attempt, self.initial_sleep_seconds, self.max_sleep_seconds)

        raise RuntimeError(f"Gemini tag failed after retries. title={title!r}. err={last_err}")


class FallbackTagger:
    def tag_title(self, title: str) -> list[str]:
        return rule_based_tags(title)

    def close(self) -> None:
        return None
