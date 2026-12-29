from __future__ import annotations

from dataclasses import asdict, dataclass
import datetime as dt
import json
from pathlib import Path
from typing import Any

from core.config import PipelineConfig, SeriesConfig
from core.performance_memory import PerformanceMemory
from core.state_manager import StateManager
from core.trend_collector import TrendCollector
from core.content_registry import ContentRegistry


@dataclass(slots=True)
class BriefSection:
    title: str
    items: list[dict[str, Any]]


class BriefEngine:
    def __init__(self, config: PipelineConfig, state_manager: StateManager, registry: ContentRegistry, memory: PerformanceMemory) -> None:
        self.config = config
        self.state_manager = state_manager
        self.registry = registry
        self.memory = memory
        self.trend_collector = TrendCollector(config)

    def build_daily_brief(self, series_id: str, topic: str | None = None) -> dict[str, Any]:
        series = self.config.get_series(series_id)
        recent = self.memory.get_recent_performance(series_id)
        trends = self.trend_collector.collect(series_id)
        existing_posts = self.registry.get_recent_items(series_id, limit=25)
        date_str = dt.datetime.now(dt.timezone.utc).date().isoformat()

        production_plan = self._build_production_plan(series, trends, recent, existing_posts, topic)
        caption_pack = self._build_caption_pack(series, production_plan)
        timing = self._build_timing(series)
        story_stack = self._build_story_stack(series, trends)

        return {
            "series_id": series.series_id,
            "series_title": series.title,
            "date": date_str,
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "topic_override": topic,
            "trend_signals": trends,
            "recent_performance": recent,
            "existing_posts": existing_posts,
            "production_plan": production_plan,
            "caption_pack": caption_pack,
            "timing": timing,
            "story_stack": story_stack,
            "checks": {
                "no_repeat_required": True,
                "repeat_budget": self.memory.repeat_budget(series_id),
                "next_best_slot": timing[0]["slot"],
            },
        }

    def _build_production_plan(
        self,
        series: SeriesConfig,
        trends: list[dict[str, Any]],
        recent: dict[str, Any],
        existing_posts: list[dict[str, Any]],
        topic: str | None,
    ) -> list[dict[str, Any]]:
        top_trends = trends[:8]
        plan: list[dict[str, Any]] = []
        for idx in range(4):
            trend = top_trends[idx % len(top_trends)] if top_trends else {"title": "cinematic mystery", "score": 50.0}
            plan.append(
                {
                    "type": "video",
                    "slot": idx + 1,
                    "topic": topic or trend["title"],
                    "hook": self._hook_for(series, trend, idx),
                    "angle": self._angle_for(series, trend, idx),
                    "publish_window": self._window_for(idx, kind="video"),
                    "dont_repeat": [item.get("fingerprint") for item in existing_posts[-10:]],
                }
            )
        for idx in range(2):
            trend = top_trends[(idx + 4) % len(top_trends)] if top_trends else {"title": "save-worthy carousel", "score": 50.0}
            plan.append(
                {
                    "type": "carousel",
                    "slot": idx + 1,
                    "topic": topic or trend["title"],
                    "hook": self._hook_for(series, trend, idx + 4),
                    "angle": self._angle_for(series, trend, idx + 4),
                    "publish_window": self._window_for(idx, kind="carousel"),
                    "slides": 6,
                    "dont_repeat": [item.get("fingerprint") for item in existing_posts[-10:]],
                }
            )
        for idx in range(10):
            trend = top_trends[(idx + 6) % len(top_trends)] if top_trends else {"title": "daily story signal", "score": 50.0}
            plan.append(
                {
                    "type": "story",
                    "slot": idx + 1,
                    "topic": topic or trend["title"],
                    "hook": self._hook_for(series, trend, idx + 6),
                    "angle": self._angle_for(series, trend, idx + 6),
                    "publish_window": self._window_for(idx, kind="story"),
                    "dont_repeat": [item.get("fingerprint") for item in existing_posts[-10:]],
                }
            )
        return plan

    def _build_caption_pack(self, series: SeriesConfig, production_plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
        pack = []
        for item in production_plan:
            pack.append(
                {
                    "type": item["type"],
                    "caption": f"{item['hook']}\n\n{series.story_bridge_text}",
                    "hashtags": ["#AIFilm", "#CinematicMystery", "#ShortForm", "#FacelessCreator", "#Growth"],
                    "cta": series.story_bridge_text,
                }
            )
        return pack

    def _build_timing(self, series: SeriesConfig) -> list[dict[str, Any]]:
        now = dt.datetime.now(dt.timezone.utc)
        slots = []
        for hour in [0, 9, 12, 15, 18, 21]:
            slots.append({"slot": f"{hour:02d}:00", "utc": False, "timezone": "UTC+3", "recommended": True, "reason": "daily cadence"})
        return slots

    def _build_story_stack(self, series: SeriesConfig, trends: list[dict[str, Any]]) -> list[dict[str, Any]]:
        stack = []
        for idx in range(10):
            trend = trends[idx % len(trends)] if trends else {"title": "cinematic mystery", "score": 50.0}
            stack.append(
                {
                    "slide": idx + 1,
                    "text": f"{series.title}: {trend['title']}",
                    "visual_note": "dark sci-fi, premium, minimal text, high contrast",
                    "cta": "save / follow",
                }
            )
        return stack

    def _hook_for(self, series: SeriesConfig, trend: dict[str, Any], index: int) -> str:
        hooks = [
            f"{trend['title']} — but through {series.title}.",
            f"The loop changed because of {trend['title']}.",
            f"One detail from {trend['title']} broke everything.",
            f"I found the door hidden inside {trend['title']}.",
        ]
        return hooks[index % len(hooks)]

    def _angle_for(self, series: SeriesConfig, trend: dict[str, Any], index: int) -> str:
        angles = [
            "mystery reveal",
            "loop escalation",
            "character reaction",
            "cliffhanger setup",
        ]
        return angles[index % len(angles)]

    def _window_for(self, index: int, kind: str) -> str:
        windows = {
            "video": ["00:05", "09:15", "15:45", "21:30"],
            "carousel": ["12:20", "18:40"],
            "story": ["00:10", "00:25", "00:40", "09:05", "09:20", "12:05", "12:35", "15:05", "18:10", "21:10"],
        }
        pool = windows.get(kind, ["12:00"])
        return pool[index % len(pool)]

