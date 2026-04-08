from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class RunConfig:
    max_videos: int = 0
    fetch_timeout_seconds: int = 90


@dataclass(frozen=True)
class YouTubeConfig:
    api_key: str


@dataclass(frozen=True)
class SourcesConfig:
    channels_csv: str
    accounts_json: str


@dataclass(frozen=True)
class GeminiBackoffConfig:
    max_retries: int = 6
    initial_sleep_seconds: float = 1.0
    max_sleep_seconds: float = 20.0


@dataclass(frozen=True)
class GeminiConfig:
    api_key: str
    model: str
    cache_db_path: str
    backoff: GeminiBackoffConfig


@dataclass(frozen=True)
class ReportConfig:
    output_dir: str
    title: str


@dataclass(frozen=True)
class PublishConfig:
    public_base_url: str
    latest_filename: str
    pages_output_dir: str


@dataclass(frozen=True)
class EmailConfig:
    enabled: bool
    to: str
    subject_prefix: str
    smtp_host: str
    smtp_port: int
    smtp_user: str
    smtp_password: str
    from_email: str


@dataclass(frozen=True)
class FeishuConfig:
    enabled: bool
    webhook: str
    secret: str
    title_prefix: str
    app_id: str
    app_secret: str
    receive_id_type: str
    receive_id: str


@dataclass(frozen=True)
class AppConfig:
    run: RunConfig
    youtube: YouTubeConfig
    sources: SourcesConfig
    gemini: GeminiConfig
    report: ReportConfig
    publish: PublishConfig
    email: EmailConfig
    feishu: FeishuConfig


def _require(d: dict, key: str) -> object:
    if key not in d:
        raise KeyError(f"Missing config key: {key}")
    return d[key]


def load_config(path: str | Path) -> AppConfig:
    p = Path(path)
    raw = tomllib.loads(p.read_bytes().decode("utf-8"))

    run_raw = raw.get("run", {})
    youtube_raw = raw.get("youtube", {})
    sources_raw = raw.get("sources", {})
    gemini_raw = raw.get("gemini", {})
    report_raw = raw.get("report", {})
    publish_raw = raw.get("publish", {})
    email_raw = raw.get("email", {})
    feishu_raw = raw.get("feishu", {})

    backoff = GeminiBackoffConfig(
        max_retries=int(gemini_raw.get("max_retries", 6)),
        initial_sleep_seconds=float(gemini_raw.get("initial_sleep_seconds", 1.0)),
        max_sleep_seconds=float(gemini_raw.get("max_sleep_seconds", 20.0)),
    )

    return AppConfig(
        run=RunConfig(
            max_videos=int(run_raw.get("max_videos", 0)),
            fetch_timeout_seconds=int(run_raw.get("fetch_timeout_seconds", 90)),
        ),
        youtube=YouTubeConfig(api_key=str(youtube_raw.get("api_key", ""))),
        sources=SourcesConfig(
            channels_csv=str(sources_raw.get("channels_csv", "data/channels.csv")),
            accounts_json=str(sources_raw.get("accounts_json", "data/accounts.json")),
        ),
        gemini=GeminiConfig(
            api_key=str(gemini_raw.get("api_key", "")),
            model=str(gemini_raw.get("model", "gemini-2.5-flash-preview-09-2025")),
            cache_db_path=str(gemini_raw.get("cache_db_path", "cache/tag_cache.sqlite3")),
            backoff=backoff,
        ),
        report=ReportConfig(
            output_dir=str(report_raw.get("output_dir", "reports")),
            title=str(report_raw.get("title", "AI 视频选题策略分析报告")),
        ),
        publish=PublishConfig(
            public_base_url=str(publish_raw.get("public_base_url", "")).rstrip("/"),
            latest_filename=str(publish_raw.get("latest_filename", "latest.html")),
            pages_output_dir=str(publish_raw.get("pages_output_dir", "docs")),
        ),
        email=EmailConfig(
            enabled=bool(email_raw.get("enabled", False)),
            to=str(email_raw.get("to", "muziailab@gmail.com")),
            subject_prefix=str(email_raw.get("subject_prefix", "每日 AI 视频选题策略报告")),
            smtp_host=str(email_raw.get("smtp_host", "")),
            smtp_port=int(email_raw.get("smtp_port", 587)),
            smtp_user=str(email_raw.get("smtp_user", "")),
            smtp_password=str(email_raw.get("smtp_password", "")),
            from_email=str(email_raw.get("from_email", "")),
        ),
        feishu=FeishuConfig(
            enabled=bool(feishu_raw.get("enabled", False)),
            webhook=str(feishu_raw.get("webhook", "")),
            secret=str(feishu_raw.get("secret", "")),
            title_prefix=str(feishu_raw.get("title_prefix", "每日 AI 视频选题策略报告")),
            app_id=str(feishu_raw.get("app_id", "")),
            app_secret=str(feishu_raw.get("app_secret", "")),
            receive_id_type=str(feishu_raw.get("receive_id_type", "chat_id")),
            receive_id=str(feishu_raw.get("receive_id", "")),
        ),
    )
