from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .script_writer import ScriptPackage, Scene


def plan_scenes(script: ScriptPackage) -> list[dict[str, Any]]:
    """Return a serializable scene plan ready for renderers or future agents."""
    return [asdict(scene) for scene in script.scenes]


def total_duration(script: ScriptPackage) -> float:
    return sum(scene.duration_sec for scene in script.scenes)
