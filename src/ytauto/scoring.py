from __future__ import annotations

from dataclasses import dataclass, asdict


T_HOURS = 168.0


@dataclass(frozen=True)
class ScoredVideo:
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
    velocity_vph: float
    subscriber_view_ratio: float
    er: float
    vi: float
    rb: float
    ohs: float
    content_tags: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def compute_metrics(likes: int, comments: int, views: int, age_hours: float) -> tuple[float, float, float, float]:
    l = float(max(0, likes))
    c = float(max(0, comments))
    v = float(max(0, views))
    if v <= 0:
        return 0.0, 0.0, 1.0, 0.0

    er = ((1.5 * l + 2.0 * c) / v) * 1000.0
    vi = ((l + 3.0 * c) / v) * 1000.0
    rb = 1.0 + 1.5 * max(0.0, (T_HOURS - float(age_hours)) / T_HOURS)
    ohs = ((l + 5.0 * c) / v) * rb * 100.0
    return er, vi, rb, ohs


def compute_velocity_vph(views: int, age_hours: float) -> float:
    hours = max(1.0, float(age_hours))
    return float(max(0, views)) / hours


def compute_subscriber_view_ratio(views: int, subscriber_count: int) -> float:
    subs = float(max(0, subscriber_count))
    if subs <= 0:
        return 0.0
    return float(max(0, views)) / subs
