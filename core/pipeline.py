from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from core.assembler import Assembler
from core.config import PipelineConfig, load_config
from core.script_engine import ScriptEngine
from core.state_manager import StateManager
from core.qa_gate import QAGate
from core.carousel_builder import CarouselBuilder
from providers.image_provider import ImageProvider
from providers.video_provider import VideoProvider
from providers.tts_provider import TTSProvider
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
    episode_dir: str
    video_path: str
    carousel_paths: list[str]
    voiceover_path: str | None
    qa_report: dict[str, Any]
    publish_report: dict[str, Any]
    episode_payload: dict[str, Any]
    config_summary: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _choose_background_music(assets_dir: Path) -> Path | None:
    music_dir = assets_dir / "music"
    if not music_dir.exists():
        return None
    for ext in ("*.mp3", "*.wav", "*.m4a", "*.aac", "*.flac", "*.ogg"):
        matches = sorted(music_dir.glob(ext))
        if matches:
            return matches[0]
    return None


def _episode_output_dir(config: PipelineConfig, episode_slug: str) -> Path:
    return _ensure_dir(config.app.output_dir / episode_slug)


def _concatenate_voiceover_text(episode_payload: dict[str, Any]) -> str:
    segments = episode_payload.get("voiceover_segments", []) or []
    lines = [str(seg.get("line", "")).strip() for seg in segments if str(seg.get("line", "")).strip()]
    if not lines:
        return str(episode_payload.get("summary", "")).strip()
    return " ".join(lines)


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
) -> dict[str, Any]:
    cfg = config or load_config()
    state = StateManager(cfg)
    script_engine = ScriptEngine(cfg, state_manager=state)
    image_provider = ImageProvider(cfg)
    video_provider = VideoProvider(cfg)
    tts_provider = TTSProvider(cfg)
    qa_gate = QAGate(cfg)
    assembler = Assembler(cfg, qa_gate=qa_gate)
    publisher = MultiPublisher(cfg)

    episode_payload = script_engine.generate_episode(
        series_id=series_id,
        topic=topic,
        persist=True,
        prefer_remote=prefer_remote,
    )

    episode_dir = _episode_output_dir(cfg, episode_payload["output_slug"])
    scenes_dir = _ensure_dir(episode_dir / "scenes")
    clips_dir = _ensure_dir(episode_dir / "clips")
    assets_dir = _ensure_dir(episode_dir / "assets")

    scene_image_paths: list[Path] = []
    scene_video_paths: list[Path] = []

    for scene in episode_payload.get("scenes", []) or []:
        scene_number = int(scene["scene_number"])
        image_path = scenes_dir / f"scene_{scene_number:02d}.png"
        video_path = clips_dir / f"scene_{scene_number:02d}.mp4"

        image_provider.generate(
            prompt=str(scene["image_prompt"]),
            output_path=image_path,
            size=(cfg.app.target_video.width, cfg.app.target_video.height),
            series_title=episode_payload.get("series_title"),
            negative_prompt=cfg.get_series(episode_payload["series_id"]).negative_prompt,
            fallback_label=episode_payload.get("episode_title"),
        )
        scene_image_paths.append(image_path)

        video_provider.generate(
            image_path=image_path,
            output_path=video_path,
            duration_seconds=max(3.0, float(scene["end_second"]) - float(scene["start_second"])),
            motion_prompt=str(scene["video_motion_prompt"]),
            scene_number=scene_number,
        )
        scene_video_paths.append(video_path)

    voiceover_text = _concatenate_voiceover_text(episode_payload)
    voiceover_path: Path | None = None
    if voiceover_text.strip():
        try:
            voiceover_path = assets_dir / "voiceover.mp3"
            tts_provider.generate(
                voiceover_text,
                voiceover_path,
                voice_id=os.getenv("ELEVENLABS_VOICE_ID") or None,
                model_id=os.getenv("ELEVENLABS_MODEL_ID") or None,
                language=cfg.get_series(episode_payload["series_id"]).language,
            )
        except Exception as exc:
            LOGGER.warning("TTS generation failed; continuing with silent audio fallback: %s", exc)
            voiceover_path = None

    background_music_path = _choose_background_music(cfg.runtime.repo_root / cfg.app.assets_dir)
    if background_music_path and not background_music_path.exists():
        background_music_path = None

    assembly_result = assembler.assemble_episode(
        episode_payload,
        scene_video_paths=scene_video_paths,
        voiceover_path=voiceover_path,
        background_music_path=background_music_path,
        episode_output_dir=episode_dir,
    )

    publish_report = publisher.publish(
        episode_payload=episode_payload,
        assembly_result=assembly_result,
        video_path=assembly_result.video_path,
        carousel_paths=assembly_result.carousel_paths,
        voiceover_path=voiceover_path,
        dry_run=dry_run,
        episode_dir=episode_dir,
    )

    manifest = {
        "config": cfg.as_dict(),
        "episode_payload": episode_payload,
        "assembly_result": {
            "output_path": str(assembly_result.output_path),
            "episode_dir": str(assembly_result.episode_dir),
            "video_path": str(assembly_result.video_path),
            "carousel_paths": [str(p) for p in assembly_result.carousel_paths],
            "qa_report": assembly_result.qa_report,
        },
        "publish_report": publish_report,
    }
    _write_json(episode_dir / "run_manifest.json", manifest)
    state.update_episode_status(episode_payload["series_id"], int(episode_payload["episode_number"]), "draft" if dry_run else "published")

    result = PipelineRun(
        series_id=str(episode_payload["series_id"]),
        episode_number=int(episode_payload["episode_number"]),
        episode_title=str(episode_payload["episode_title"]),
        output_slug=str(episode_payload["output_slug"]),
        dry_run=bool(dry_run),
        selected_topic=episode_payload.get("selected_topic"),
        episode_dir=str(episode_dir),
        video_path=str(assembly_result.video_path),
        carousel_paths=[str(p) for p in assembly_result.carousel_paths],
        voiceover_path=str(voiceover_path) if voiceover_path else None,
        qa_report=assembly_result.qa_report,
        publish_report=publish_report,
        episode_payload=episode_payload,
        config_summary=cfg.as_dict(),
    )

    summary_path = episode_dir / "last_run.json"
    _write_json(summary_path, result.to_dict())

    if output_json:
        LOGGER.info("Pipeline completed for %s episode %s", result.series_id, result.episode_number)

    return result.to_dict()
