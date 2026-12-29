from __future__ import annotations

from dataclasses import asdict, dataclass
import datetime as dt
import json
from pathlib import Path
from typing import Any

from core.config import PipelineConfig


@dataclass(slots=True)
class PerformanceEntry:
    series_id: str
    date: str
    brief_fingerprint: str
    published_count: int
    skipped_count: int
    notes: str
    metadata: dict[str, Any]


class PerformanceMemory:
    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.memory_path = config.runtime.repo_root / config.app.output_dir / "performance_memory.json"
        self.memory_path.parent.mkdir(parents=True, exist_ok=True)
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        if self.memory_path.exists():
            try:
                return json.loads(self.memory_path.read_text(encoding="utf-8"))
            except Exception:
                return {"entries": []}
        return {"entries": []}

    def _save(self) -> None:
        self.memory_path.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")

    def record_brief_and_publish(self, *, brief: dict[str, Any], queue_report: dict[str, Any], publish_report: dict[str, Any]) -> dict[str, Any]:
        published_count = len(publish_report.get("published_items", []) or []) if isinstance(publish_report, dict) else 0
        skipped_count = len(publish_report.get("skipped_items", []) or []) if isinstance(publish_report, dict) else 0
        entry = {
            "series_id": brief.get("series_id"),
            "date": brief.get("date"),
            "brief_fingerprint": queue_report.get("brief_fingerprint"),
            "published_count": published_count,
            "skipped_count": skipped_count,
            "notes": queue_report.get("notes", ""),
            "metadata": {
                "trend_count": len(brief.get("trend_signals", []) or []),
                "plan_count": len(brief.get("production_plan", []) or []),
            },
        }
        self._data.setdefault("entries", []).append(entry)
        self._save()
        return {"recorded": True, "entry": entry}

    def get_recent_performance(self, series_id: str, limit: int = 20) -> dict[str, Any]:
        entries = [e for e in self._data.get("entries", []) if e.get("series_id") == series_id]
        recent = entries[-limit:]
        return {
            "series_id": series_id,
            "recent": recent,
            "published_total": sum(int(e.get("published_count", 0)) for e in recent),
            "skipped_total": sum(int(e.get("skipped_count", 0)) for e in recent),
        }

    def repeat_budget(self, series_id: str) -> int:
        recent = self.get_recent_performance(series_id, limit=7)
        return max(1, 12 - int(recent["published_total"]))
