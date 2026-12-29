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
from publishers.multi_publisher import MultiPublisher

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class PipelineRun:
    series_id: str
    dry_run: bool
    generated_at: str
    brief_path: str
    queue_path: str
    publish_report: dict[str, Any]
    schedule_report: dict[str, Any]
    content_registry_report: dict[str, Any]
    memory_report: dict[str, Any]
    config_summary: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def run_pipeline(
    config: PipelineConfig | None = None,
    *,
    series_id: str | None = None,
    topic: str | None = None,
    dry_run: bool = True,
    prefer_remote: bool = False,
    output_json: bool = False,
    generate_brief: bool = True,
    schedule_only: bool = False,
) -> dict[str, Any]:
    cfg = config or load_config()
    state = StateManager(cfg)
    registry = ContentRegistry(cfg)
    memory = PerformanceMemory(cfg)
    brief_engine = BriefEngine(cfg, state_manager=state, registry=registry, memory=memory)
    schedule_engine = ScheduleEngine(cfg, state_manager=state, registry=registry, memory=memory)
    publisher = MultiPublisher(cfg)

    series = cfg.get_series(series_id)
    brief = brief_engine.build_daily_brief(series_id=series.series_id, topic=topic)
    brief_path = _write_json(cfg.app.output_dir / "daily_briefs" / f"{brief['date']}_{series.series_id}.json", brief)
    queue_report = schedule_engine.refresh_queue(series_id=series.series_id, brief=brief)
    queue_path = _write_json(cfg.app.output_dir / "queues" / f"{brief['date']}_{series.series_id}.json", queue_report)

    publish_report: dict[str, Any]
    if schedule_only:
        publish_report = {
            "mode": "schedule_only",
            "published": False,
            "reason": "schedule-only run; no publishing attempted",
        }
    else:
        publish_report = publisher.publish(
            queue_report=queue_report,
            brief=brief,
            dry_run=dry_run,
            schedule_engine=schedule_engine,
        )

    memory_report = memory.record_brief_and_publish(
        brief=brief,
        queue_report=queue_report,
        publish_report=publish_report,
    )
    content_registry_report = registry.record_brief(brief)
    schedule_report = schedule_engine.last_schedule_report()

    run = PipelineRun(
        series_id=series.series_id,
        dry_run=bool(dry_run),
        generated_at=brief["generated_at"],
        brief_path=str(brief_path),
        queue_path=str(queue_path),
        publish_report=publish_report,
        schedule_report=schedule_report,
        content_registry_report=content_registry_report,
        memory_report=memory_report,
        config_summary=cfg.as_dict(),
    )

    _write_json(cfg.app.output_dir / "last_run.json", run.to_dict())

    if output_json:
        LOGGER.info("Pipeline completed for %s", run.series_id)

    return run.to_dict()
