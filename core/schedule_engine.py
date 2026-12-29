from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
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
    """Build and maintain a publish queue from a daily brief.

    The queue stays offline-safe: it only schedules content that has not
    already been seen in the content registry.
    """

    def __init__(self, config: PipelineConfig, state_manager: StateManager, registry: ContentRegistry, memory: PerformanceMemory) -> None:
        self.config = config
        self.state_manager = state_manager
        self.registry = registry
        self.memory = memory
        self.queue_path = config.runtime.repo_root / config.app.output_dir / "publish_queue.json"
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)
        self._last_report: dict[str, Any] = {"queue_items": [], "published": [], "skipped": [], "notes": ""}

    def build_schedule(self, *, brief: dict[str, Any], episode_payload: dict[str, Any]) -> dict[str, Any]:
        return self.refresh_queue(episode_payload["series_id"], brief)

    def refresh_queue(self, series_id: str, brief: dict[str, Any]) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        seen: set[str] = {item.get("fingerprint", "") for item in self.registry.get_recent_items(series_id, limit=100)}

        plan_items = list(brief.get("production_plan", []) or [])
        caption_pack = list(brief.get("caption_pack", []) or [])
        for idx, plan in enumerate(plan_items):
            caption_info = caption_pack[idx] if idx < len(caption_pack) else {"caption": "", "hashtags": []}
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

            publish_at = self._next_publish_time(str(plan.get("publish_window", "12:00")), idx)
            queue_item = {
                "status": "queued",
                "fingerprint": fingerprint,
                "content_type": plan.get("type"),
                "slot": plan.get("slot"),
                "topic": plan.get("topic"),
                "publish_at": publish_at,
                "caption": caption_info.get("caption", ""),
                "hashtags": caption_info.get("hashtags", []),
                "payload": raw,
            }
            items.append(queue_item)
            seen.add(fingerprint)

        queue_report = {
            "series_id": series_id,
            "brief_fingerprint": self.registry.fingerprint(brief),
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "queue_items": items,
            "items": items,
            "notes": "queue refreshed",
        }
        self._last_report = queue_report
        self.queue_path.write_text(json.dumps(queue_report, ensure_ascii=False, indent=2), encoding="utf-8")
        return queue_report

    def due_items(self, series_id: str, now: dt.datetime | None = None) -> list[dict[str, Any]]:
        current = now or dt.datetime.now(dt.timezone.utc)
        if not self.queue_path.exists():
            return []
        try:
            payload = json.loads(self.queue_path.read_text(encoding="utf-8"))
        except Exception:
            return []
        due: list[dict[str, Any]] = []
        for item in payload.get("queue_items", payload.get("items", [])) or []:
            if item.get("status") != "queued":
                continue
            try:
                publish_at = dt.datetime.fromisoformat(str(item.get("publish_at")))
            except Exception:
                continue
            if publish_at <= current:
                due.append(item)
        return due

    def mark_published(self, fingerprint: str, published_at: str | None = None) -> None:
        if not self.queue_path.exists():
            return
        try:
            payload = json.loads(self.queue_path.read_text(encoding="utf-8"))
        except Exception:
            return
        changed = False
        for item in payload.get("queue_items", payload.get("items", [])) or []:
            if item.get("fingerprint") == fingerprint and item.get("status") == "queued":
                item["status"] = "published"
                item["published_at"] = published_at or dt.datetime.now(dt.timezone.utc).isoformat()
                changed = True
        if changed:
            self.queue_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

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
