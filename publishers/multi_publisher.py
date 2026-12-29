from __future__ import annotations

from dataclasses import asdict, dataclass
import datetime as dt
import json
import logging
import os
import random
import shutil
import time
from pathlib import Path
from typing import Any

import requests

from core.config import PipelineConfig
from publishers.base import BasePublisher, DryRunPackageResult, PackagedArtifact, PublishResult, sha256_file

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
    def __init__(self, config: PipelineConfig, session: requests.Session | None = None) -> None:
        self.config = config
        self.session = session or requests.Session()
        self.publish_mode = os.getenv("PUBLISH_MODE", config.app.publish_mode).strip().lower()
        self.unified_api_url = os.getenv("UNIFIED_SOCIAL_API_URL", "").strip()
        self.unified_api_key = os.getenv("UNIFIED_SOCIAL_API_KEY", "").strip()
        self.youtube_access_token = os.getenv("YOUTUBE_ACCESS_TOKEN", "").strip()
        self.youtube_channel_id = os.getenv("YOUTUBE_CHANNEL_ID", "").strip()
        self.instagram_access_token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
        self.instagram_user_id = os.getenv("INSTAGRAM_USER_ID", "").strip()
        self.instagram_media_url = os.getenv("INSTAGRAM_MEDIA_URL", "").strip()
        self.public_asset_base_url = os.getenv("PUBLIC_ASSET_BASE_URL", "").strip().rstrip("/")
        self.meta_graph_api_version = os.getenv("META_GRAPH_API_VERSION", "v20.0").strip()
        self.tiktok_access_token = os.getenv("TIKTOK_ACCESS_TOKEN", "").strip()
        self.x_access_token = os.getenv("X_ACCESS_TOKEN", "").strip()
        self.x_api_base = os.getenv("X_API_BASE", "https://api.x.com/2").strip()
        self.wait_for_stagger = os.getenv("PUBLISH_LIVE_WAIT", "false").strip().lower() in {"1", "true", "yes"}
        self.stagger_min_seconds = int(os.getenv("PUBLISH_STAGGER_MIN_SECONDS", "900"))
        self.stagger_max_seconds = int(os.getenv("PUBLISH_STAGGER_MAX_SECONDS", "1800"))

    def publish(
        self,
        *,
        episode_payload: dict[str, Any],
        assembly_result: Any,
        video_path: str | Path,
        carousel_paths: list[str | Path],
        voiceover_path: str | Path | None = None,
        dry_run: bool = True,
        episode_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        if dry_run or self.publish_mode != "live":
            package = self.package_dry_run(
                episode_payload=episode_payload,
                assembly_result=assembly_result,
                video_path=video_path,
                carousel_paths=carousel_paths,
                voiceover_path=voiceover_path,
                episode_dir=episode_dir,
            )
            return {
                "mode": "dry_run",
                "published": False,
                "package": package.to_dict(),
                "platform_results": [],
            }

        scheduled = self._build_stagger_schedule()
        package = self.package_dry_run(
            episode_payload=episode_payload,
            assembly_result=assembly_result,
            video_path=video_path,
            carousel_paths=carousel_paths,
            voiceover_path=voiceover_path,
            episode_dir=episode_dir,
        )

        platform_results: list[dict[str, Any]] = []
        publish_plan = [
            "youtube_shorts",
            "instagram_reels",
            "tiktok",
            "x",
        ]

        for platform in publish_plan:
            scheduled_for = scheduled.get(platform)
            if self.wait_for_stagger and scheduled_for is not None:
                delay = (scheduled_for - _utcnow()).total_seconds()
                if delay > 0:
                    LOGGER.info("Waiting %.1f seconds before publishing %s", delay, platform)
                    time.sleep(delay)
            result = self._publish_platform(
                platform=platform,
                episode_payload=episode_payload,
                assembly_result=assembly_result,
                video_path=Path(video_path),
                carousel_paths=[Path(p) for p in carousel_paths],
                scheduled_for=scheduled_for,
                package_dir=Path(package.package_dir),
            )
            platform_results.append(result)

        return {
            "mode": "live",
            "published": True,
            "package": package.to_dict(),
            "stagger_schedule": {k: _iso(v) for k, v in scheduled.items()},
            "platform_results": platform_results,
        }

    def package_dry_run(
        self,
        *,
        episode_payload: dict[str, Any],
        assembly_result: Any,
        video_path: str | Path,
        carousel_paths: list[str | Path],
        voiceover_path: str | Path | None = None,
        episode_dir: str | Path | None = None,
    ) -> DryRunPackageResult:
        episode_dir_path = Path(episode_dir) if episode_dir else Path(assembly_result.episode_dir)
        package_dir = episode_dir_path / "dry_run_package"
        package_dir.mkdir(parents=True, exist_ok=True)

        video_src = Path(video_path)
        if not video_src.exists():
            raise FileNotFoundError(str(video_src))
        video_copy = package_dir / video_src.name
        shutil.copy2(video_src, video_copy)

        manifest: dict[str, Any] = {
            "series_id": episode_payload.get("series_id"),
            "episode_number": episode_payload.get("episode_number"),
            "episode_title": episode_payload.get("episode_title"),
            "series_title": episode_payload.get("series_title"),
            "selected_topic": episode_payload.get("selected_topic"),
            "output_slug": episode_payload.get("output_slug"),
            "published": False,
            "mode": "dry_run",
            "created_at": _iso(_utcnow()),
            "assets": [],
            "platform_metadata": episode_payload.get("platform_metadata", {}),
            "ending": episode_payload.get("ending", {}),
            "qa_report": getattr(assembly_result, "qa_report", {}),
        }

        artifacts: list[PackagedArtifact] = []

        def register(path: Path, kind: str) -> None:
            info = PackagedArtifact(
                kind=kind,
                path=str(path.relative_to(package_dir)),
                sha256=sha256_file(path),
                bytes_size=path.stat().st_size,
            )
            artifacts.append(info)
            manifest["assets"].append(asdict(info))

        register(video_copy, "video")

        carousel_dir = package_dir / "carousel"
        carousel_dir.mkdir(parents=True, exist_ok=True)
        for idx, src in enumerate([Path(p) for p in carousel_paths], start=1):
            if not src.exists():
                raise FileNotFoundError(str(src))
            dst = carousel_dir / f"slide_{idx:02d}.png"
            shutil.copy2(src, dst)
            register(dst, "carousel_slide")

        if voiceover_path is not None:
            voice_src = Path(voiceover_path)
            if voice_src.exists():
                voice_dst = package_dir / voice_src.name
                shutil.copy2(voice_src, voice_dst)
                register(voice_dst, "voiceover")

        payload_path = package_dir / "episode_payload.json"
        payload_path.write_text(json.dumps(episode_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        register(payload_path, "json")

        summary_path = package_dir / "package_summary.json"
        summary_payload = {
            "episode_dir": str(episode_dir_path),
            "package_dir": str(package_dir),
            "artifact_count": len(artifacts),
            "platform_names": list(episode_payload.get("platform_metadata", {}).keys()),
        }
        summary_path.write_text(json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        register(summary_path, "json")

        platforms_dir = package_dir / "platforms"
        platforms_dir.mkdir(parents=True, exist_ok=True)
        for platform_name, platform_payload in (episode_payload.get("platform_metadata", {}) or {}).items():
            platform_file = platforms_dir / f"{_safe_filename(platform_name)}.json"
            platform_file.write_text(json.dumps(platform_payload, ensure_ascii=False, indent=2), encoding="utf-8")
            register(platform_file, "platform_json")

        stagger_schedule = self._build_stagger_schedule()
        manifest["stagger_schedule"] = {k: _iso(v) for k, v in stagger_schedule.items()}
        manifest["artifacts"] = [asdict(a) for a in artifacts]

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

    def _build_stagger_schedule(self) -> dict[str, dt.datetime]:
        order = ["youtube_shorts", "instagram_reels", "tiktok", "x"]
        now = _utcnow() + dt.timedelta(minutes=1)
        schedule: dict[str, dt.datetime] = {}
        current = now
        for idx, platform in enumerate(order):
            if idx == 0:
                schedule[platform] = current
            else:
                gap_seconds = random.randint(self.stagger_min_seconds, self.stagger_max_seconds)
                current = current + dt.timedelta(seconds=gap_seconds)
                schedule[platform] = current
        return schedule

    def _publish_platform(
        self,
        *,
        platform: str,
        episode_payload: dict[str, Any],
        assembly_result: Any,
        video_path: Path,
        carousel_paths: list[Path],
        scheduled_for: dt.datetime | None,
        package_dir: Path,
    ) -> dict[str, Any]:
        platform_meta = episode_payload.get("platform_metadata", {}) or {}
        payload = platform_meta.get(platform, {})
        if platform == "youtube_shorts":
            result = self._publish_youtube(
                video_path=video_path,
                payload=payload,
                scheduled_for=scheduled_for,
            )
        elif platform == "instagram_reels":
            result = self._publish_instagram(
                video_path=video_path,
                carousel_paths=carousel_paths,
                payload=payload,
                scheduled_for=scheduled_for,
            )
        elif platform == "tiktok":
            result = self._publish_unified(
                platform=platform,
                video_path=video_path,
                carousel_paths=carousel_paths,
                payload=payload,
                scheduled_for=scheduled_for,
            )
        else:
            result = self._publish_unified(
                platform=platform,
                video_path=video_path,
                carousel_paths=carousel_paths,
                payload=payload,
                scheduled_for=scheduled_for,
            )
        result["scheduled_for"] = _iso(scheduled_for) if scheduled_for else None
        result["platform"] = platform
        result["package_dir"] = str(package_dir)
        return result

    def _publish_unified(
        self,
        *,
        platform: str,
        video_path: Path,
        carousel_paths: list[Path],
        payload: dict[str, Any],
        scheduled_for: dt.datetime | None,
    ) -> dict[str, Any]:
        if not self.unified_api_url:
            return {
                "platform": platform,
                "status": "skipped",
                "reason": "UNIFIED_SOCIAL_API_URL is not configured",
                "remote_id": None,
                "metadata": {
                    "title": payload.get("title") or payload.get("post") or payload.get("caption"),
                },
            }

        files: dict[str, tuple[str, Any, str]] = {}
        with video_path.open("rb") as f:
            files["video"] = (video_path.name, f.read(), "video/mp4")

        data = {
            "platform": platform,
            "caption": payload.get("caption") or payload.get("description") or payload.get("post") or "",
            "title": payload.get("title") or "",
            "scheduled_for": _iso(scheduled_for) if scheduled_for else "",
            "metadata_json": json.dumps(payload, ensure_ascii=False),
        }
        headers = {}
        if self.unified_api_key:
            headers["Authorization"] = f"Bearer {self.unified_api_key}"

        response = requests.post(
            self.unified_api_url,
            data=data,
            files=files,
            headers=headers,
            timeout=120,
        )
        response.raise_for_status()
        body = self._safe_json(response)
        return {
            "platform": platform,
            "status": "published",
            "remote_id": body.get("id") or body.get("post_id") or body.get("job_id"),
            "metadata": body,
        }

    def _publish_youtube(
        self,
        *,
        video_path: Path,
        payload: dict[str, Any],
        scheduled_for: dt.datetime | None,
    ) -> dict[str, Any]:
        if not self.youtube_access_token:
            return {
                "platform": "youtube_shorts",
                "status": "skipped",
                "reason": "YOUTUBE_ACCESS_TOKEN is not configured",
                "remote_id": None,
                "metadata": payload,
            }

        title = payload.get("title") or "Untitled Short"
        description = payload.get("description") or payload.get("caption") or ""
        tags = payload.get("hashtags") or []
        privacy_status = "private" if scheduled_for else "public"
        snippet = {
            "title": title[:95],
            "description": description[:4900],
            "tags": [t.lstrip("#") for t in tags][:20],
            "categoryId": "28",
        }
        status = {"privacyStatus": privacy_status}
        if scheduled_for:
            status["publishAt"] = scheduled_for.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")
            status["selfDeclaredMadeForKids"] = False

        init_url = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
        headers = {
            "Authorization": f"Bearer {self.youtube_access_token}",
            "X-Upload-Content-Type": "video/mp4",
            "X-Upload-Content-Length": str(video_path.stat().st_size),
            "Content-Type": "application/json; charset=UTF-8",
        }
        init_payload = {"snippet": snippet, "status": status}
        init_response = requests.post(init_url, headers=headers, json=init_payload, timeout=120)
        init_response.raise_for_status()
        upload_url = init_response.headers.get("Location")
        if not upload_url:
            raise RuntimeError("YouTube resumable upload did not return a Location header.")

        with video_path.open("rb") as f:
            video_bytes = f.read()

        upload_headers = {
            "Authorization": f"Bearer {self.youtube_access_token}",
            "Content-Type": "video/mp4",
            "Content-Length": str(len(video_bytes)),
        }
        upload_response = requests.put(upload_url, headers=upload_headers, data=video_bytes, timeout=600)
        upload_response.raise_for_status()
        body = self._safe_json(upload_response)
        return {
            "platform": "youtube_shorts",
            "status": "published",
            "remote_id": body.get("id"),
            "metadata": body,
        }

    def _publish_instagram(
        self,
        *,
        video_path: Path,
        carousel_paths: list[Path],
        payload: dict[str, Any],
        scheduled_for: dt.datetime | None,
    ) -> dict[str, Any]:
        if not self.instagram_access_token or not self.instagram_user_id:
            return {
                "platform": "instagram_reels",
                "status": "skipped",
                "reason": "Instagram access token / user id is not configured",
                "remote_id": None,
                "metadata": payload,
            }

        if self.public_asset_base_url:
            public_video_url = f"{self.public_asset_base_url}/{video_path.name}"
            return self._publish_instagram_reel_graph(
                media_url=public_video_url,
                caption=payload.get("caption") or "",
                scheduled_for=scheduled_for,
            )

        if self.instagram_media_url:
            return self._publish_unified(
                platform="instagram_reels",
                video_path=video_path,
                carousel_paths=carousel_paths,
                payload=payload,
                scheduled_for=scheduled_for,
            )

        return {
            "platform": "instagram_reels",
            "status": "skipped",
            "reason": "No public media URL or unified webhook configured for Instagram publishing",
            "remote_id": None,
            "metadata": payload,
        }

    def _publish_instagram_reel_graph(
        self,
        *,
        media_url: str,
        caption: str,
        scheduled_for: dt.datetime | None,
    ) -> dict[str, Any]:
        base = f"https://graph.facebook.com/{self.meta_graph_api_version}/{self.instagram_user_id}/media"
        params = {
            "media_type": "REELS",
            "video_url": media_url,
            "caption": caption[:2200],
            "access_token": self.instagram_access_token,
        }
        if scheduled_for:
            params["share_to_feed"] = "true"
        create_response = requests.post(base, data=params, timeout=120)
        create_response.raise_for_status()
        create_body = self._safe_json(create_response)
        creation_id = create_body.get("id")
        if not creation_id:
            raise RuntimeError(f"Instagram container creation failed: {create_body!r}")

        status_url = f"https://graph.facebook.com/{self.meta_graph_api_version}/{creation_id}"
        deadline = time.time() + 600
        while time.time() < deadline:
            status_response = requests.get(
                status_url,
                params={"fields": "status_code", "access_token": self.instagram_access_token},
                timeout=60,
            )
            status_response.raise_for_status()
            status_body = self._safe_json(status_response)
            status_code = str(status_body.get("status_code", "")).upper()
            if status_code == "FINISHED":
                break
            if status_code in {"ERROR", "EXPIRED", "FAILED"}:
                raise RuntimeError(f"Instagram container failed: {status_body!r}")
            time.sleep(5)

        publish_url = f"https://graph.facebook.com/{self.meta_graph_api_version}/{self.instagram_user_id}/media_publish"
        publish_response = requests.post(
            publish_url,
            data={"creation_id": creation_id, "access_token": self.instagram_access_token},
            timeout=120,
        )
        publish_response.raise_for_status()
        publish_body = self._safe_json(publish_response)
        return {
            "platform": "instagram_reels",
            "status": "published",
            "remote_id": publish_body.get("id"),
            "metadata": publish_body,
        }

    def _safe_json(self, response: requests.Response) -> dict[str, Any]:
        try:
            return response.json()
        except Exception:
            return {"raw": response.text[:2000]}

    def summarize_outputs(self, package_result: DryRunPackageResult) -> str:
        return json.dumps(package_result.to_dict(), ensure_ascii=False, indent=2)
