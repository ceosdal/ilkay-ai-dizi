from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any
import json

from .config import AppConfig
from .render import render_video
from .script_writer import ScriptPackage, build_script
from .trend_collector import collect_trends


def run_pipeline(config: AppConfig, topic: str | None = None) -> dict[str, Any]:
    trends = collect_trends(limit=5)
    selected = None
    if topic:
        selected = next((item for item in trends if topic.lower() in item.topic.lower()), None)

    signal = selected or trends[0]
    script = build_script(signal, target_length_seconds=config.content.target_length_seconds, max_scenes=config.content.max_scenes)
    output_path = render_video(config, script)

    summary = {
        "selected_topic": signal.topic,
        "trend_source": signal.source,
        "script": script.to_dict(),
        "output_path": str(output_path),
    }

    output_dir = Path(config.video.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "last_run.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
