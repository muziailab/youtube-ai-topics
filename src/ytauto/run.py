from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path
from urllib.parse import quote

import requests

from .config import load_config
from .bilibili_ytdlp import fetch_recent_bilibili_videos_via_ytdlp
from .gemini_client import GeminiTagger
from .report import render_html_report, write_report
from .scoring import ScoredVideo, compute_metrics, compute_subscriber_view_ratio, compute_velocity_vph
from .sources import load_accounts_json
from .tag_cache import TagCache
from .youtube_ytdlp import fetch_recent_videos_via_ytdlp
from .wechat_agent_reach import search_wechat_articles_via_agent_reach_safe
from .emailer import send_html_email
from .feishu import build_feishu_card, post_to_feishu_app, post_to_feishu_webhook


def _today() -> str:
    return date.today().isoformat()


@dataclass(frozen=True)
class UnifiedContent:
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


def _load_snapshot(snapshot_path: Path) -> list[ScoredVideo]:
    raw = json.loads(snapshot_path.read_text(encoding="utf-8"))
    return [ScoredVideo(**item) for item in raw]


def _build_public_report_url(cfg, report_path: Path) -> str:
    base = (cfg.publish.public_base_url or "").rstrip("/")
    if not base:
        return ""
    latest_name = cfg.publish.latest_filename or report_path.name
    return f"{base}/{quote(latest_name)}"


def _persist_outputs(*, cfg, base_dir: Path, scored: list[ScoredVideo], html_str: str) -> tuple[Path, Path]:
    snapshot_dir = (base_dir / "cache").resolve()
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = snapshot_dir / f"run-{_today()}.json"
    snapshot_path.write_text(json.dumps([s.to_dict() for s in scored], ensure_ascii=False, indent=2), encoding="utf-8")

    report_path = write_report(
        (base_dir / cfg.report.output_dir).resolve(),
        html_str,
        latest_filename=cfg.publish.latest_filename,
        mirror_output_dir=(base_dir / cfg.publish.pages_output_dir).resolve(),
    )
    return report_path, snapshot_path


def _deliver_outputs(
    *,
    cfg,
    report_path: Path,
    videos: list[ScoredVideo],
    warnings: list[str] | None = None,
    html_str: str | None = None,
) -> None:
    rendered_html = html_str if html_str is not None else render_html_report(title=cfg.report.title, videos=videos, warnings=warnings or [])
    public_report_url = _build_public_report_url(cfg, report_path)

    if cfg.email.enabled:
        subject = f"{cfg.email.subject_prefix} - {_today()}"
        send_html_email(
            smtp_host=cfg.email.smtp_host,
            smtp_port=cfg.email.smtp_port,
            smtp_user=cfg.email.smtp_user,
            smtp_password=cfg.email.smtp_password,
            from_email=cfg.email.from_email or cfg.email.smtp_user,
            to_email=cfg.email.to,
            subject=subject,
            html_body=rendered_html,
        )

    if cfg.feishu.enabled:
        card = build_feishu_card(
            title_prefix=cfg.feishu.title_prefix,
            report_path=str(report_path),
            videos=videos,
            warnings=warnings or [],
            public_report_url=public_report_url,
        )
        if cfg.feishu.webhook:
            post_to_feishu_webhook(
                webhook=cfg.feishu.webhook,
                payload=card,
                secret=cfg.feishu.secret,
            )
        elif cfg.feishu.app_id and cfg.feishu.app_secret and cfg.feishu.receive_id:
            post_to_feishu_app(
                app_id=cfg.feishu.app_id,
                app_secret=cfg.feishu.app_secret,
                receive_id_type=cfg.feishu.receive_id_type,
                receive_id=cfg.feishu.receive_id,
                payload=card,
            )
        else:
            raise ValueError("feishu.enabled=true but neither webhook nor app messaging target is fully configured")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, help="Path to config.toml")
    ap.add_argument("--snapshot", help="Replay from an existing run snapshot JSON instead of refetching")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    base_dir = Path(args.config).resolve().parent

    if args.snapshot:
        snapshot_path = Path(args.snapshot).resolve()
        scored = _load_snapshot(snapshot_path)
        html_str = render_html_report(title=cfg.report.title, videos=scored, warnings=[])
        report_path = write_report(
            (base_dir / cfg.report.output_dir).resolve(),
            html_str,
            latest_filename=cfg.publish.latest_filename,
            mirror_output_dir=(base_dir / cfg.publish.pages_output_dir).resolve(),
        )
        _deliver_outputs(cfg=cfg, report_path=report_path, videos=scored, warnings=[], html_str=html_str)
        print(f"OK: replay report={report_path} snapshot={snapshot_path}")
        return 0

    accounts_path = (base_dir / cfg.sources.accounts_json).resolve()
    accounts = load_accounts_json(accounts_path)

    cache_db = (base_dir / cfg.gemini.cache_db_path).resolve()
    cache = TagCache(cache_db)
    tagger = GeminiTagger(
        api_key=cfg.gemini.api_key,
        model=cfg.gemini.model,
        cache=cache,
        max_retries=cfg.gemini.backoff.max_retries,
        initial_sleep_seconds=cfg.gemini.backoff.initial_sleep_seconds,
        max_sleep_seconds=cfg.gemini.backoff.max_sleep_seconds,
    )

    session = requests.Session()

    try:
        all_videos = []
        warnings: list[str] = []

        for account in accounts.youtube:
            try:
                vids = fetch_recent_videos_via_ytdlp(
                    account.url,
                    max_videos=5,
                    timeout_seconds=cfg.run.fetch_timeout_seconds,
                )
                for v in vids:
                    all_videos.append(
                        UnifiedContent(
                            video_id=v.video_id,
                            title=v.title,
                            channel_id=v.channel_id,
                            channel_title=v.channel_title or account.display_name,
                            published_at=v.published_at,
                            url=v.url,
                            description=v.description,
                            thumbnail_url=v.thumbnail_url,
                            duration_seconds=v.duration_seconds,
                            subscriber_count=v.subscriber_count,
                            views=v.views,
                            likes=v.likes,
                            comments=v.comments,
                            age_hours=v.age_hours,
                        )
                    )
            except Exception as e:
                warnings.append(f"YouTube {account.display_name}: {e}")

        for account in accounts.bilibili:
            try:
                vids = fetch_recent_bilibili_videos_via_ytdlp(
                    account.url,
                    max_videos=3,
                    timeout_seconds=cfg.run.fetch_timeout_seconds,
                )
                for v in vids:
                    all_videos.append(
                        UnifiedContent(
                            video_id=f"bilibili:{v.video_id}",
                            title=v.title,
                            channel_id=f"bilibili:{v.channel_id}",
                            channel_title=v.channel_title or account.display_name,
                            published_at=v.published_at,
                            url=v.url,
                            description=v.description,
                            thumbnail_url=v.thumbnail_url,
                            duration_seconds=v.duration_seconds,
                            subscriber_count=v.subscriber_count,
                            views=v.views,
                            likes=v.likes,
                            comments=v.comments,
                            age_hours=v.age_hours,
                        )
                    )
            except Exception as e:
                warnings.append(f"Bilibili {account.display_name}: {e}")

        for account_name in accounts.wechat_accounts:
            entries, warning = search_wechat_articles_via_agent_reach_safe(
                account_name,
                limit=5,
                timeout_seconds=cfg.run.fetch_timeout_seconds,
            )
            if warning:
                warnings.append(warning)
            for e in entries:
                all_videos.append(
                    UnifiedContent(
                        video_id=e.url or f"wechat:{account_name}:{e.title}",
                        title=e.title,
                        channel_id=f"wechat:{account_name}",
                        channel_title=account_name,
                        published_at=e.published_at,
                        url=e.url,
                        description=e.description,
                        thumbnail_url="",
                        duration_seconds=0,
                        subscriber_count=0,
                        views=0,
                        likes=0,
                        comments=0,
                        age_hours=e.age_hours,
                    )
                )

        # Score + tag
        scored: list[ScoredVideo] = []
        for v in all_videos:
            er, vi, rb, ohs = compute_metrics(v.likes, v.comments, v.views, v.age_hours)
            try:
                tags = tagger.tag_title(v.title) if v.title else ["未命名", "待分类"]
            except Exception as e:
                warnings.append(f"Tagging {v.channel_title}: {e}")
                tags = ["待分类", "需复核"]
            scored.append(
                ScoredVideo(
                    video_id=v.video_id,
                    title=v.title,
                    channel_id=v.channel_id,
                    channel_title=v.channel_title,
                    published_at=v.published_at,
                    url=v.url,
                    description=v.description,
                    thumbnail_url=v.thumbnail_url,
                    duration_seconds=v.duration_seconds,
                    subscriber_count=v.subscriber_count,
                    views=v.views,
                    likes=v.likes,
                    comments=v.comments,
                    age_hours=v.age_hours,
                    velocity_vph=compute_velocity_vph(v.views, v.age_hours),
                    subscriber_view_ratio=compute_subscriber_view_ratio(v.views, v.subscriber_count),
                    er=er,
                    vi=vi,
                    rb=rb,
                    ohs=ohs,
                    content_tags=tags,
                )
            )

        scored.sort(key=lambda x: x.ohs, reverse=True)
        if cfg.run.max_videos and cfg.run.max_videos > 0:
            scored = scored[: cfg.run.max_videos]

        html_str = render_html_report(title=cfg.report.title, videos=scored, warnings=warnings)
        report_path, snapshot_path = _persist_outputs(cfg=cfg, base_dir=base_dir, scored=scored, html_str=html_str)
        _deliver_outputs(cfg=cfg, report_path=report_path, videos=scored, warnings=warnings, html_str=html_str)

        if warnings:
            print(f"WARNINGS: {len(warnings)} feed(s) failed")
            for w in warnings[:10]:
                print(f"- {w}")
        print(f"OK: report={report_path} snapshot={snapshot_path}")
        return 0
    except Exception as e:
        # Best-effort error email
        if cfg.email.enabled:
            try:
                subject = f"{cfg.email.subject_prefix} - ERROR - {_today()}"
                send_html_email(
                    smtp_host=cfg.email.smtp_host,
                    smtp_port=cfg.email.smtp_port,
                    smtp_user=cfg.email.smtp_user,
                    smtp_password=cfg.email.smtp_password,
                    from_email=cfg.email.from_email or cfg.email.smtp_user,
                    to_email=cfg.email.to,
                    subject=subject,
                    html_body=f"<pre>{str(e)}</pre>",
                )
            except Exception:
                pass
        if cfg.feishu.enabled:
            try:
                err_payload = {
                    "msg_type": "text",
                    "content": {
                        "text": f"{cfg.feishu.title_prefix} - ERROR - {_today()}\n{str(e)}",
                    },
                }
                if cfg.feishu.webhook:
                    post_to_feishu_webhook(
                        webhook=cfg.feishu.webhook,
                        payload=err_payload,
                        secret=cfg.feishu.secret,
                    )
                elif cfg.feishu.app_id and cfg.feishu.app_secret and cfg.feishu.receive_id:
                    post_to_feishu_app(
                        app_id=cfg.feishu.app_id,
                        app_secret=cfg.feishu.app_secret,
                        receive_id_type=cfg.feishu.receive_id_type,
                        receive_id=cfg.feishu.receive_id,
                        payload=err_payload,
                    )
            except Exception:
                pass
        raise
    finally:
        try:
            session.close()
        except Exception:
            pass
        tagger.close()
        cache.close()


if __name__ == "__main__":
    raise SystemExit(main())
