from __future__ import annotations

from dataclasses import dataclass, asdict
import hashlib
import json
from pathlib import Path
from typing import Any


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


@dataclass(slots=True)
class PackagedArtifact:
    kind: str
    path: str
    sha256: str
    bytes_size: int


@dataclass(slots=True)
class PublishResult:
    platform: str
    status: str
    scheduled_for: str | None
    remote_id: str | None
    metadata: dict[str, Any]


@dataclass(slots=True)
class DryRunPackageResult:
    episode_dir: str
    package_dir: str
    manifest_path: str
    artifacts: list[PackagedArtifact]
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "episode_dir": self.episode_dir,
            "package_dir": self.package_dir,
            "manifest_path": self.manifest_path,
            "artifacts": [asdict(a) for a in self.artifacts],
            "metadata": self.metadata,
        }


class BasePublisher:
    def package_dry_run(self, *args: Any, **kwargs: Any) -> DryRunPackageResult:
        raise NotImplementedError("package_dry_run must be implemented by subclasses.")

    def publish(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError("publish must be implemented by subclasses.")

    @staticmethod
    def dump_json(path: Path, payload: dict[str, Any]) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    @staticmethod
    def copy_file(src: Path, dst: Path) -> Path:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())
        return dst
