from __future__ import annotations

import json
import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

from core.config import PipelineConfig

LOGGER = logging.getLogger(__name__)


class QAGateError(RuntimeError):
    pass


def _run_ffprobe_json(path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise QAGateError(proc.stderr.strip() or proc.stdout.strip() or f"ffprobe failed for {path}")
    return json.loads(proc.stdout)


def _is_image_blank(path: Path) -> bool:
    img = Image.open(path).convert("RGB")
    stat = ImageStat.Stat(img)
    variance = sum(stat.var) / max(1, len(stat.var))
    extrema = img.getextrema()
    spread = sum((hi - lo) for lo, hi in extrema) / 3.0
    return variance < 2.0 and spread < 16.0


@dataclass(slots=True)
class QAReport:
    video_ok: bool
    carousel_ok: bool
    checks: list[dict[str, Any]]
    warnings: list[str]
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_ok": self.video_ok,
            "carousel_ok": self.carousel_ok,
            "checks": self.checks,
            "warnings": self.warnings,
            "metadata": self.metadata,
        }


class QAGate:
    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.target_width = config.app.target_video.width
        self.target_height = config.app.target_video.height
        self.min_seconds = config.app.episode_duration_min_seconds
        self.max_seconds = config.app.episode_duration_max_seconds
        self.max_file_size_mb = int(os.getenv("QA_MAX_VIDEO_SIZE_MB", "500"))

    def validate_episode(
        self,
        *,
        video_path: str | Path,
        carousel_paths: list[str | Path],
        episode_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        checks: list[dict[str, Any]] = []
        warnings: list[str] = []

        video_result = self.validate_video(Path(video_path))
        checks.append({"kind": "video", **video_result})
        warnings.extend(video_result.get("warnings", []))

        carousel_result = self.validate_carousel([Path(p) for p in carousel_paths])
        checks.append({"kind": "carousel", **carousel_result})
        warnings.extend(carousel_result.get("warnings", []))

        report = QAReport(
            video_ok=bool(video_result["ok"]),
            carousel_ok=bool(carousel_result["ok"]),
            checks=checks,
            warnings=warnings,
            metadata={
                "episode_number": episode_payload.get("episode_number") if episode_payload else None,
                "series_id": episode_payload.get("series_id") if episode_payload else None,
                "output_slug": episode_payload.get("output_slug") if episode_payload else None,
            },
        )
        if not report.video_ok or not report.carousel_ok:
            raise QAGateError(f"QA gate failed: {report.to_dict()}")
        return report.to_dict()

    def validate_video(self, video_path: Path) -> dict[str, Any]:
        if not video_path.exists():
            raise QAGateError(f"Video file not found: {video_path}")
        size_mb = video_path.stat().st_size / (1024 * 1024)
        if size_mb <= 0:
            raise QAGateError("Video file is empty.")

        probe = _run_ffprobe_json(video_path)
        streams = probe.get("streams", [])
        fmt = probe.get("format", {})
        duration = float(fmt.get("duration", 0.0) or 0.0)

        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if video_stream is None:
            raise QAGateError("No video stream found.")
        if audio_stream is None:
            raise QAGateError("No audio stream found.")

        width = int(video_stream.get("width", 0) or 0)
        height = int(video_stream.get("height", 0) or 0)
        channels = int(audio_stream.get("channels", 0) or 0)

        warnings: list[str] = []
        ok = True

        if width != self.target_width or height != self.target_height:
            raise QAGateError(f"Video resolution must be {self.target_width}x{self.target_height}, got {width}x{height}.")
        if duration < self.min_seconds or duration > self.max_seconds + 3.0:
            raise QAGateError(
                f"Video duration out of range. Expected {self.min_seconds}-{self.max_seconds}+ seconds, got {duration:.2f}."
            )
        if channels <= 0:
            raise QAGateError("Audio stream has no channels.")
        if size_mb > self.max_file_size_mb:
            warnings.append(f"Video size is large ({size_mb:.1f} MB).")
        if duration < 20:
            warnings.append("Video is shorter than 20 seconds; retention may suffer.")
        if duration > 60:
            warnings.append("Video is longer than 60 seconds; may reduce completion rate.")

        return {
            "ok": ok,
            "width": width,
            "height": height,
            "duration_seconds": duration,
            "file_size_mb": size_mb,
            "audio_channels": channels,
            "warnings": warnings,
        }

    def validate_carousel(self, carousel_paths: list[Path]) -> dict[str, Any]:
        if len(carousel_paths) != 6:
            raise QAGateError(f"Carousel must contain 6 slides, got {len(carousel_paths)}")

        warnings: list[str] = []
        checks: list[dict[str, Any]] = []

        for idx, path in enumerate(carousel_paths, start=1):
            if not path.exists():
                raise QAGateError(f"Carousel slide not found: {path}")
            if path.stat().st_size <= 0:
                raise QAGateError(f"Carousel slide is empty: {path}")
            img = Image.open(path)
            width, height = img.size
            if width != self.target_width or height != self.target_height:
                raise QAGateError(
                    f"Carousel slide {idx} resolution must be {self.target_width}x{self.target_height}, got {width}x{height}."
                )
            if _is_image_blank(path):
                raise QAGateError(f"Carousel slide {idx} appears blank or near-blank.")
            checks.append(
                {
                    "slide": idx,
                    "width": width,
                    "height": height,
                    "file_size_kb": path.stat().st_size / 1024,
                }
            )

        return {
            "ok": True,
            "slide_checks": checks,
            "warnings": warnings,
        }
