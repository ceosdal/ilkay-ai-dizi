from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from core.brief_engine import BriefEngine
from core.config import PipelineConfig, load_config
from core.content_registry import ContentRegistry
from core.performance_memory import PerformanceMemory
from core.schedule_engine import ScheduleEngine
from core.state_manager import StateManager
from core.script_engine import ScriptEngine
from publishers.multi_publisher import MultiPublisher

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class PipelineRun:
    series_id: str
    episode_number: int
    episode_title: str
    output_slug: str
    dry_run: bool
    selected_topic: str | None
    brief_path: str
    episode_dir: str
    publish_report: dict[str, Any]
    episode_payload: dict[str, Any]
    config_summary: dict[str, Any]
    schedule_summary: dict[str, Any]
    performance_summary: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _build_platform_metadata(brief: dict[str, Any], series_title: str) -> dict[str, Any]:
    plan = list(brief.get("production_plan", []) or [])
    captions = list(brief.get("caption_pack", []) or [])
    out: dict[str, Any] = {}
    for idx, item in enumerate(plan):
        caption_info = captions[idx] if idx < len(captions) else {"caption": "", "hashtags": []}
        content_type = str(item.get("type", f"item_{idx + 1}"))
        out[content_type] = {
            "type": content_type,
            "title": f"{series_title} — {content_type.title()} {idx + 1}",
            "caption": caption_info.get("caption", ""),
            "hashtags": caption_info.get("hashtags", []),
            "pinned_comment": caption_info.get("cta", ""),
            "topic": item.get("topic"),
            "hook": item.get("hook"),
            "angle": item.get("angle"),
            "publish_window": item.get("publish_window"),
        }
    return out


def run_pipeline(
    config: PipelineConfig | None = None,
    *,
    series_id: str | None = None,
    topic: str | None = None,
    dry_run: bool = True,
    prefer_remote: bool = False,
    generate_brief: bool = False,
    schedule_only: bool = False,
    output_json: bool = False,
) -> dict[str, Any]:
    cfg = config or load_config()
    state = StateManager(cfg)
    memory = PerformanceMemory(cfg)
    registry = ContentRegistry(cfg)
    brief_engine = BriefEngine(cfg, state_manager=state, registry=registry, memory=memory)
    script_engine = ScriptEngine(cfg, state_manager=state)
    scheduler = ScheduleEngine(cfg, state_manager=state, registry=registry, memory=memory)
    publisher = MultiPublisher(cfg, registry=registry, state_manager=state)

    series = cfg.get_series(series_id)
    brief = brief_engine.build_daily_brief(series_id=series.series_id, topic=topic)
    episode_payload = script_engine.generate_episode(
        series_id=series.series_id,
        topic=topic,
        persist=True,
        prefer_remote=prefer_remote,
    )
    episode_payload["platform_metadata"] = _build_platform_metadata(brief, series.title)
    episode_payload.setdefault("ending", {
        "cta_end_card": series.end_card_text,
        "pinned_comment": series.pinned_comment_template,
        "caption": series.story_bridge_text,
    })

    episode_dir = _ensure_dir(cfg.app.output_dir / episode_payload["output_slug"])
    brief_path = _write_json(episode_dir / "daily_brief.json", brief)
    registry.record_brief(brief)
    registry.register_episode_plan(episode_payload)

    schedule_summary = scheduler.build_schedule(brief=brief, episode_payload=episode_payload)
    _write_json(episode_dir / "schedule.json", schedule_summary)

    if generate_brief or schedule_only:
        publish_report: dict[str, Any] = {
            "mode": "brief_only",
            "published": False,
            "scheduled": False,
            "queue_items": schedule_summary.get("queue_items", []),
            "published_items": [],
            "skipped_items": schedule_summary.get("queue_items", []),
        }
    else:
        publish_report = publisher.publish(
            episode_payload=episode_payload,
            schedule_summary=schedule_summary,
            brief=brief,
            dry_run=dry_run,
            episode_dir=episode_dir,
        )

    performance_summary = memory.record_brief_and_publish(
        brief=brief,
        queue_report=schedule_summary,
        publish_report=publish_report,
    )

    manifest = {
        "config": cfg.as_dict(),
        "brief": brief,
        "episode_payload": episode_payload,
        "schedule_summary": schedule_summary,
        "publish_report": publish_report,
        "performance_summary": performance_summary,
    }
    _write_json(episode_dir / "run_manifest.json", manifest)

    result = PipelineRun(
        series_id=str(series.series_id),
        episode_number=int(episode_payload.get("episode_number", 0)),
        episode_title=str(episode_payload.get("episode_title", "Daily Content Brief")),
        output_slug=str(episode_payload.get("output_slug", series.slug)),
        dry_run=bool(dry_run),
        selected_topic=episode_payload.get("selected_topic"),
        brief_path=str(brief_path),
        episode_dir=str(episode_dir),
        publish_report=publish_report,
        episode_payload=episode_payload,
        config_summary=cfg.as_dict(),
        schedule_summary=schedule_summary,
        performance_summary=performance_summary,
    )

    _write_json(episode_dir / "last_run.json", result.to_dict())
    state.update_episode_status(series.series_id, int(episode_payload.get("episode_number", 0)), "draft" if dry_run or schedule_only else "published")

    if output_json:
        LOGGER.info("Pipeline completed for %s", series.series_id)

    return result.to_dict()
