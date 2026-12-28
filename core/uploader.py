from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class UploadTarget:
    platform: str
    access_token: Optional[str] = None


class UploadQueue:
    def __init__(self) -> None:
        self.items: list[tuple[UploadTarget, Path, str]] = []

    def add(self, target: UploadTarget, video_path: str | Path, caption: str) -> None:
        self.items.append((target, Path(video_path), caption))

    def drain(self) -> list[tuple[UploadTarget, Path, str]]:
        items = self.items[:]
        self.items.clear()
        return items
