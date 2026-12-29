from __future__ import annotations

from dataclasses import asdict, dataclass
import datetime as dt
import json
from pathlib import Path
from typing import Any

from core.config import PipelineConfig
from core.content_registry import ContentRegistry
from core.performance_memory import PerformanceMemory
from core.state_manager import StateManager


@dataclass(slots=True)
class QueueItem:
    content_type: str
    slot: str
    topic: str
    publish_at: str
    caption: str
    hashtags: list[str]
    payload: dict[str, Any]


class ScheduleEngine:
    def __init__(self, config: PipelineConfig, state_manager: StateManager, registry: ContentRegistry, memory: PerformanceMemory) -> None:
        self.config = config
        self.state_manager = state_manager
        self.registry = registry
        self.memory = memory
        self._last_report: dict[str, Any] = {"items": [], "published": [], "skipped": [], "notes": ""}

    def refresh_queue(self, series_id: str, brief: dict[str, Any]) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        seen: set[str] = set(item.get("fingerprint") for item in self.registry.get_recent_items(series_id, limit=100))
        for idx, plan in enumerate(brief.get("production_plan", []) or []):
            caption_info = brief.get("caption_pack", [])[idx] if idx < len(brief.get("caption_pack", [])) else {"caption": "", "hashtags": []}
            raw = {
                "series_id": series_id,
                "type": plan.get("type"),
                "topic": plan.get("topic"),
                "hook": plan.get("hook"),
                "angle": plan.get("angle"),
                "slot": plan.get("publish_window"),
                "caption": caption_info.get("caption", ""),
                "hashtags": caption_info.get("hashtags", []),
            }
            fingerprint = self.registry.fingerprint(raw)
            if fingerprint in seen:
                items.append({"status": "skipped", "reason": "already_seen", "fingerprint": fingerprint, "payload": raw})
                continue
            publish_at = self._next_publish_time(plan.get("publish_window", "12:00"), idx)
            queue_item = {
                "status": "queued",
                "fingerprint": fingerprint,
                "payload": raw,
                "publish_at": publish_at,
            }
            items.append(queue_item)
            seen.add(fingerprint)
        self._last_report = {
            "series_id": series_id,
            "brief_fingerprint": self.registry.fingerprint(brief),
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "items": items,
            "notes": "queue refreshed",
        }
        return self._last_report

    def _next_publish_time(self, slot: str, idx: int) -> str:
        now = dt.datetime.now(dt.timezone.utc)
        hour, minute = [int(x) for x in slot.split(":")]
        publish = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if publish <= now:
            publish = publish + dt.timedelta(days=1)
        publish = publish + dt.timedelta(minutes=idx * 15)
        return publish.isoformat()

    def last_schedule_report(self) -> dict[str, Any]:
        return self._last_report
