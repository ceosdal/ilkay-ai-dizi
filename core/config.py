from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import os
from typing import Any

import yaml


@dataclass
class BrandConfig:
    name: str = "Ilkay AI Dizi"
    accent: str = "#7C3AED"
    background: str = "#0B0B14"
    text: str = "#FFFFFF"


@dataclass
class VideoConfig:
    width: int = 1080
    height: int = 1920
    fps: int = 30
    min_scene_seconds: int = 2
    max_scene_seconds: int = 4
    output_dir: str = "exports"


@dataclass
class ContentConfig:
    language: str = "tr"
    tone: str = "premium, playful, cinematic"
    category: str = "cartoon style AI content"
    target_length_seconds: int = 18
    max_scenes: int = 5


@dataclass
class ProviderConfig:
    llm: str = "template"
    voice: str = "silent"
    render: str = "ffmpeg"


@dataclass
class AppConfig:
    brand: BrandConfig = field(default_factory=BrandConfig)
    video: VideoConfig = field(default_factory=VideoConfig)
    content: ContentConfig = field(default_factory=ContentConfig)
    providers: ProviderConfig = field(default_factory=ProviderConfig)


DEFAULT_CONFIG = AppConfig()


def _merge_dataclass(instance: Any, values: dict[str, Any]) -> Any:
    for key, value in values.items():
        if hasattr(instance, key):
            current = getattr(instance, key)
            if hasattr(current, "__dataclass_fields__") and isinstance(value, dict):
                _merge_dataclass(current, value)
            else:
                setattr(instance, key, value)
    return instance


def load_config(config_path: str | Path | None = None) -> AppConfig:
    config = AppConfig()

    if config_path:
        path = Path(config_path)
        if path.exists():
            with path.open("r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            _merge_dataclass(config, data)

    brand_name = os.getenv("BRAND_NAME")
    if brand_name:
        config.brand.name = brand_name

    accent = os.getenv("BRAND_ACCENT")
    if accent:
        config.brand.accent = accent

    background = os.getenv("BRAND_BG")
    if background:
        config.brand.background = background

    return config
