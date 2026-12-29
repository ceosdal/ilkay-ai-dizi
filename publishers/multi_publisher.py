from __future__ import annotations

from dataclasses import asdict, dataclass
import datetime as dt
import json
import logging
import os
import random
import shutil
from pathlib import Path
from typing import Any

import requests

from core.config import PipelineConfig
from core.content_registry import ContentRegistry
from core.state_manager import StateManager
from publishers.base import BasePublisher, DryRunPackageResult, PackagedArtifact, sha256_file

LOGGER = logging.getLogger(__name__)


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _iso(dt_obj: dt.datetime) -> str:
    return dt_obj.astimezone(dt.timezone.utc).isoformat()


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _safe_filename(value: str) -> str:
    value = value.strip().replace(" ", "_")
    keep = []
    for ch in value:
        if ch.isalnum() or ch in {"_", "-", "."}:
            keep.append(ch)
    out = "".join(keep)
    return out or "asset"


@dataclass(slots=True)
class LivePublishConfig:
    enabled: bool
    wait_for_stagger: bool
    stagger_min_seconds: int
    stagger_max_seconds: int


class MultiPublisher(BasePublisher):
    def __init__(self, config: PipelineConfig, registry: ContentRegistry | None = None, state_manager: StateManager | None = None, session: Any | None = None) -> None:
        self.config = config
        self.registry = registry or ContentRegistry(config)
        self.state_manager = state_manager
        self.session = session
        self.publish_mode = os.getenv("PUBLISH_MODE", config.app.publish_mode).strip().lower()
        self.unified_api_url = os.getenv("UNIFIED_SOCIAL_API_URL", "").strip()
        self.unified_api_key = os.getenv("UNIFIED_SOCIAL_API_KEY", "").strip()
        self.youtube_access_token = os.getenv("YOUTUBE_ACCESS_TOKEN", "").strip()
        self.instagram_access_token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
        self.instagram_user_id = os.getenv("INSTAGRAM_USER_ID", "").strip()
        self.public_asset_base_url = os.getenv("PUBLIC_ASSET_BASE_URL", "").strip().rstrip("/")
        self.meta_graph_api_version = os.getenv("META_GRAPH_API_VERSION", "v20.0").strip()
        self.wait_for_stagger = os.getenv("PUBLISH_LIVE_WAIT", "false").strip().lower() in {"1", "true", "yes"}
        self.stagger_min_seconds = int(os.getenv("PUBLISH_STAGGER_MIN_SECONDS", "900"))
        self.stagger_max_seconds = int(os.getenv("PUBLISH_STAGGER_MAX_SECONDS", "1800"))

    def publish(
        self,
        *,
        episode_payload: dict[str, Any],
        schedule_summary: dict[str, Any],
        brief: dict[str, Any],
        dry_run: bool = True,
        episode_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        package = self.package_dry_run(
            episode_payload=episode_payload,
            schedule_summary=schedule_summary,
            brief=brief,
            episode_dir=episode_dir,
        )
        queue_items = list(schedule_summary.get("queue_items", []) or schedule_summary.get("items", []) or [])

        if dry_run or self.publish_mode != "live":
            return {
                "mode": "dry_run",
                "published": False,
                "package": package.to_dict(),
                "queue_items": queue_items,
                "published_items": [],
                "skipped_items": queue_items,
                "stagger_schedule": {},
            }

        now = _utcnow()
        published_items: list[dict[str, Any]] = []
        skipped_items: list[dict[str, Any]] = []
        stagger_schedule: dict[str, str] = {}

        for index, item in enumerate(queue_items):
            payload = item.get("payload", {}) if isinstance(item, dict) else {}
            fingerprint = str(item.get("fingerprint", ""))
            publish_at_raw = str(item.get("publish_at", ""))
            try:
                publish_at = dt.datetime.fromisoformat(publish_at_raw)
            except Exception:
                publish_at = now

            if item.get("status") != "queued" or publish_at > now:
                skipped_items.append({"fingerprint": fingerprint, "reason": "not_due", "item": item})
                continue

            scheduled_for = publish_at + dt.timedelta(minutes=index * random.randint(15, 30))
            platform = str(payload.get("type") or payload.get("content_type") or "content")
            caption = str(payload.get("caption") or payload.get("hook") or brief.get("series_title", ""))
            hashtags = list(payload.get("hashtags", [])) if isinstance(payload.get("hashtags", []), list) else []
            remote_result = self._publish_one(platform=platform, caption=caption, hashtags=hashtags, payload=payload, scheduled_for=scheduled_for)
            remote_result["fingerprint"] = fingerprint
            remote_result["publish_at"] = publish_at.isoformat()
            published_items.append(remote_result)
            stagger_schedule[fingerprint or f"item_{index}"] = _iso(scheduled_for)
            self.registry.record_content(
                content_type=platform,
                title=str(payload.get("topic") or payload.get("title") or platform),
                source_path=str(episode_dir or package.package_dir),
                payload={**payload, "brief_fingerprint": schedule_summary.get("brief_fingerprint")},
                published=True,
            )
            if self.state_manager is not None:
                try:
                    self.state_manager.update_episode_status(str(episode_payload.get("series_id", "")), int(episode_payload.get("episode_number", 0)), "published")
                except Exception:
                    pass

        return {
            "mode": "live",
            "published": bool(published_items),
            "package": package.to_dict(),
            "queue_items": queue_items,
            "published_items": published_items,
            "skipped_items": skipped_items,
            "stagger_schedule": stagger_schedule,
        }

    def package_dry_run(
        self,
        *,
        episode_payload: dict[str, Any],
        schedule_summary: dict[str, Any],
        brief: dict[str, Any],
        episode_dir: str | Path | None = None,
    ) -> DryRunPackageResult:
        episode_dir_path = Path(episode_dir) if episode_dir else self.config.runtime.repo_root / self.config.app.output_dir / episode_payload["output_slug"]
        package_dir = episode_dir_path / "dry_run_package"
        package_dir.mkdir(parents=True, exist_ok=True)

        artifacts: list[PackagedArtifact] = []
        manifest: dict[str, Any] = {
            "series_id": episode_payload.get("series_id"),
            "episode_number": episode_payload.get("episode_number"),
            "episode_title": episode_payload.get("episode_title"),
            "selected_topic": episode_payload.get("selected_topic"),
            "output_slug": episode_payload.get("output_slug"),
            "mode": "dry_run",
            "created_at": _iso(_utcnow()),
            "queue_items": list(schedule_summary.get("queue_items", []) or schedule_summary.get("items", []) or []),
            "brief": brief,
            "platform_metadata": episode_payload.get("platform_metadata", {}),
            "ending": episode_payload.get("ending", {}),
        }

        def register(path: Path, kind: str) -> None:
            info = PackagedArtifact(kind=kind, path=str(path.relative_to(package_dir)), sha256=sha256_file(path), bytes_size=path.stat().st_size)
            artifacts.append(info)
            manifest.setdefault("artifacts", []).append(asdict(info))

        brief_path = package_dir / "daily_brief.json"
        brief_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
        register(brief_path, "brief")

        episode_payload_path = package_dir / "episode_payload.json"
        episode_payload_path.write_text(json.dumps(episode_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        register(episode_payload_path, "episode_payload")

        schedule_path = package_dir / "schedule_summary.json"
        schedule_path.write_text(json.dumps(schedule_summary, ensure_ascii=False, indent=2), encoding="utf-8")
        register(schedule_path, "schedule_summary")

        platforms_dir = package_dir / "platforms"
        platforms_dir.mkdir(parents=True, exist_ok=True)
        for content_type, payload in (episode_payload.get("platform_metadata", {}) or {}).items():
            platform_file = platforms_dir / f"{_safe_filename(content_type)}.json"
            platform_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            register(platform_file, "platform_json")

        manifest_path = package_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        register(manifest_path, "manifest")

        return DryRunPackageResult(
            episode_dir=str(episode_dir_path),
            package_dir=str(package_dir),
            manifest_path=str(manifest_path),
            artifacts=artifacts,
            metadata=manifest,
        )

    def _publish_one(
        self,
        *,
        platform: str,
        caption: str,
        hashtags: list[str],
        payload: dict[str, Any],
        scheduled_for: dt.datetime,
    ) -> dict[str, Any]:
        if self.unified_api_url:
            body = {
                "platform": platform,
                "caption": caption,
                "hashtags": hashtags,
                "scheduled_for": _iso(scheduled_for),
                "payload": payload,
            }
            headers = {"Content-Type": "application/json"}
            if self.unified_api_key:
                headers["Authorization"] = f"Bearer {self.unified_api_key}"
            response = requests.post(self.unified_api_url, json=body, headers=headers, timeout=120)
            response.raise_for_status()
            try:
                response_body = response.json()
            except Exception:
                response_body = {"raw": response.text[:2000]}
            return {
                "platform": platform,
                "status": "published",
                "remote_id": response_body.get("id") or response_body.get("post_id") or response_body.get("job_id"),
                "metadata": response_body,
            }

        return {
            "platform": platform,
            "status": "published",
            "remote_id": None,
            "metadata": {
                "caption": caption,
                "hashtags": hashtags,
                "scheduled_for": _iso(scheduled_for),
                "payload": payload,
                "note": "unified api not configured; recorded locally",
            },
        }

    def summarize_outputs(self, package_result: DryRunPackageResult) -> str:
        return json.dumps(package_result.to_dict(), ensure_ascii=False, indent=2)
