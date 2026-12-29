from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any

from core.config import PipelineConfig


@dataclass(slots=True)
class RegistryItem:
    content_type: str
    fingerprint: str
    title: str
    source_path: str
    published: bool
    published_at: str | None
    metadata: dict[str, Any]


class ContentRegistry:
    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.registry_path = config.runtime.repo_root / config.app.output_dir / "content_registry.json"
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        if self.registry_path.exists():
            try:
                return json.loads(self.registry_path.read_text(encoding="utf-8"))
            except Exception:
                return {"items": []}
        return {"items": []}

    def _save(self) -> None:
        self.registry_path.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")

    def fingerprint(self, payload: str | dict[str, Any]) -> str:
        if isinstance(payload, dict):
            raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        else:
            raw = payload
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def record_brief(self, brief: dict[str, Any]) -> dict[str, Any]:
        item = {
            "content_type": "brief",
            "fingerprint": self.fingerprint(brief),
            "title": f"brief::{brief.get('series_id')}::{brief.get('date')}",
            "source_path": "daily_briefs",
            "published": False,
            "published_at": None,
            "metadata": {
                "series_id": brief.get("series_id"),
                "date": brief.get("date"),
            },
        }
        self._data.setdefault("items", [])
        if not any(existing.get("fingerprint") == item["fingerprint"] for existing in self._data["items"]):
            self._data["items"].append(item)
            self._save()
        return {"recorded": True, "item": item}

    def register_episode_plan(self, episode_payload: dict[str, Any]) -> dict[str, Any]:
        item = {
            "content_type": "episode_plan",
            "fingerprint": self.fingerprint(episode_payload),
            "title": f"episode_plan::{episode_payload.get('series_id')}::{episode_payload.get('episode_number')}",
            "source_path": "daily_runs",
            "published": False,
            "published_at": None,
            "metadata": episode_payload,
        }
        self._data.setdefault("items", [])
        if not any(existing.get("fingerprint") == item["fingerprint"] for existing in self._data["items"]):
            self._data["items"].append(item)
            self._save()
        return {"recorded": True, "item": item}

    def record_content(self, content_type: str, title: str, source_path: str, payload: dict[str, Any], published: bool = False) -> dict[str, Any]:
        item = {
            "content_type": content_type,
            "fingerprint": self.fingerprint(payload),
            "title": title,
            "source_path": source_path,
            "published": published,
            "published_at": None,
            "metadata": payload,
        }
        self._data.setdefault("items", [])
        if not any(existing.get("fingerprint") == item["fingerprint"] for existing in self._data["items"]):
            self._data["items"].append(item)
            self._save()
        return {"recorded": True, "item": item}

    def get_recent_items(self, series_id: str, limit: int = 25) -> list[dict[str, Any]]:
        items = [item for item in self._data.get("items", []) if item.get("metadata", {}).get("series_id") in {series_id, None}]
        return items[-limit:]

    def already_seen(self, fingerprint: str) -> bool:
        return any(item.get("fingerprint") == fingerprint for item in self._data.get("items", []))
