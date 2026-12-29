from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from core.config import PipelineConfig

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class VideoGenerationResult:
    provider: str
    image_path: Path
    output_path: Path
    duration_seconds: float
    metadata: dict[str, Any]


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _which_or_none(name: str) -> str | None:
    return shutil.which(name)


def _run_ffmpeg(cmd: list[str]) -> None:
    LOGGER.debug("Running ffmpeg command: %s", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip() or proc.stdout.strip()}")


class VideoProvider:
    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.backend = os.getenv("VIDEO_PROVIDER_BACKEND", "auto").strip().lower()
        self.timeout_seconds = int(os.getenv("VIDEO_PROVIDER_TIMEOUT_SECONDS", "180"))
        self.fal_api_key = os.getenv("FAL_API_KEY", "").strip()
        self.fal_video_endpoint = os.getenv("FAL_VIDEO_ENDPOINT", "").strip()
        self.runway_api_key = os.getenv("RUNWAY_API_KEY", "").strip()
        self.runway_video_endpoint = os.getenv("RUNWAY_VIDEO_ENDPOINT", "").strip()
        self.kling_api_key = os.getenv("KLING_API_KEY", "").strip()
        self.kling_video_endpoint = os.getenv("KLING_VIDEO_ENDPOINT", "").strip()

    def generate(
        self,
        image_path: str | Path,
        output_path: str | Path,
        *,
        duration_seconds: float = 4.0,
        motion_prompt: str = "",
        scene_number: int | None = None,
    ) -> VideoGenerationResult:
        src = Path(image_path)
        out = Path(output_path)
        _ensure_parent(out)

        providers_to_try = self._ordered_backends()
        last_error: Exception | None = None

        for backend in providers_to_try:
            try:
                if backend in {"fal", "runway", "kling"}:
                    remote = self._generate_with_remote_provider(
                        backend=backend,
                        image_path=src,
                        output_path=out,
                        duration_seconds=duration_seconds,
                        motion_prompt=motion_prompt,
                        scene_number=scene_number,
                    )
                    if remote is not None:
                        return remote
                elif backend == "ffmpeg":
                    return self._generate_with_ffmpeg_ken_burns(
                        image_path=src,
                        output_path=out,
                        duration_seconds=duration_seconds,
                        motion_prompt=motion_prompt,
                        scene_number=scene_number,
                    )
            except Exception as exc:
                LOGGER.warning("Video backend %s failed: %s", backend, exc)
                last_error = exc

        if last_error is not None:
            LOGGER.warning("All video backends failed; using FFmpeg Ken Burns fallback.")
        return self._generate_with_ffmpeg_ken_burns(
            image_path=src,
            output_path=out,
            duration_seconds=duration_seconds,
            motion_prompt=motion_prompt,
            scene_number=scene_number,
        )

    def _ordered_backends(self) -> list[str]:
        if self.backend in {"fal", "runway", "kling", "ffmpeg"}:
            return [self.backend, "ffmpeg"] if self.backend != "ffmpeg" else ["ffmpeg"]
        return ["fal", "runway", "kling", "ffmpeg"]

    def _generate_with_remote_provider(
        self,
        *,
        backend: str,
        image_path: Path,
        output_path: Path,
        duration_seconds: float,
        motion_prompt: str,
        scene_number: int | None,
    ) -> VideoGenerationResult | None:
        endpoint, api_key = self._provider_endpoint_and_key(backend)
        if not endpoint or not api_key:
            return None

        with image_path.open("rb") as f:
            files = {"image": (image_path.name, f, "image/png")}
            payload = {
                "prompt": motion_prompt,
                "duration_seconds": duration_seconds,
                "fps": self.config.app.target_video.fps,
                "width": self.config.app.target_video.width,
                "height": self.config.app.target_video.height,
                "scene_number": scene_number,
            }
            headers = {"Authorization": f"Bearer {api_key}"}
            response = requests.post(endpoint, files=files, data=payload, headers=headers, timeout=self.timeout_seconds)
        response.raise_for_status()
        data = response.json()

        video_bytes = self._extract_video_bytes(data)
        if video_bytes is not None:
            output_path.write_bytes(video_bytes)
            return VideoGenerationResult(
                provider=backend,
                image_path=image_path,
                output_path=output_path,
                duration_seconds=duration_seconds,
                metadata={"remote": True, "scene_number": scene_number},
            )

        job_id = self._extract_job_id(data)
        if not job_id:
            raise RuntimeError(f"{backend} response did not return video bytes or a job id: {data!r}")

        video_bytes = self._poll_remote_job(endpoint=endpoint, api_key=api_key, job_id=job_id)
        if video_bytes is None:
            raise RuntimeError(f"{backend} job {job_id!r} did not complete with downloadable video.")
        output_path.write_bytes(video_bytes)
        return VideoGenerationResult(
            provider=backend,
            image_path=image_path,
            output_path=output_path,
            duration_seconds=duration_seconds,
            metadata={"remote": True, "job_id": job_id, "scene_number": scene_number},
        )

    def _provider_endpoint_and_key(self, backend: str) -> tuple[str, str]:
        if backend == "fal":
            return self.fal_video_endpoint, self.fal_api_key
        if backend == "runway":
            return self.runway_video_endpoint, self.runway_api_key
        if backend == "kling":
            return self.kling_video_endpoint, self.kling_api_key
        return "", ""

    def _extract_video_bytes(self, data: Any) -> bytes | None:
        if isinstance(data, dict):
            for key in ("video", "video_bytes", "bytes"):
                value = data.get(key)
                if isinstance(value, str):
                    try:
                        return bytes.fromhex(value) if all(c in "0123456789abcdef" for c in value.lower()) else None
                    except Exception:
                        pass
            for key in ("url", "video_url"):
                url = data.get(key)
                if isinstance(url, str) and url.startswith("http"):
                    return requests.get(url, timeout=self.timeout_seconds).content
            for key in ("output", "result", "data", "assets"):
                value = data.get(key)
                nested = self._extract_video_bytes(value)
                if nested is not None:
                    return nested
        elif isinstance(data, list):
            for item in data:
                nested = self._extract_video_bytes(item)
                if nested is not None:
                    return nested
        elif isinstance(data, str):
            if data.startswith("http"):
                return requests.get(data, timeout=self.timeout_seconds).content
        return None

    def _extract_job_id(self, data: Any) -> str | None:
        if isinstance(data, dict):
            for key in ("job_id", "id", "request_id", "generation_id"):
                value = data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            for key in ("job", "result", "data"):
                nested = self._extract_job_id(data.get(key))
                if nested:
                    return nested
        elif isinstance(data, list):
            for item in data:
                nested = self._extract_job_id(item)
                if nested:
                    return nested
        return None

    def _poll_remote_job(self, *, endpoint: str, api_key: str, job_id: str) -> bytes | None:
        headers = {"Authorization": f"Bearer {api_key}"}
        job_url = f"{endpoint.rstrip('/')}/{job_id}"
        start = time.time()
        while time.time() - start < self.timeout_seconds:
            response = requests.get(job_url, headers=headers, timeout=self.timeout_seconds)
            response.raise_for_status()
            data = response.json()
            video_bytes = self._extract_video_bytes(data)
            if video_bytes is not None:
                return video_bytes
            status = str(data.get("status", "")).lower() if isinstance(data, dict) else ""
            if status in {"failed", "error", "cancelled"}:
                raise RuntimeError(f"Remote job {job_id} failed: {data!r}")
            time.sleep(5.0)
        return None

    def _generate_with_ffmpeg_ken_burns(
        self,
        *,
        image_path: Path,
        output_path: Path,
        duration_seconds: float,
        motion_prompt: str,
        scene_number: int | None,
    ) -> VideoGenerationResult:
        if _which_or_none("ffmpeg") is None:
            raise RuntimeError("ffmpeg is not installed or not on PATH.")

        width = self.config.app.target_video.width
        height = self.config.app.target_video.height
        fps = self.config.app.target_video.fps

        zoom_end = 1.12 if duration_seconds >= 4 else 1.08
        pan_x = "iw/2-(iw/zoom/2)"
        pan_y = "ih/2-(ih/zoom/2)"
        zoom_expr = f"min(zoom+0.0009,{zoom_end})"

        with tempfile.TemporaryDirectory(prefix="video_provider_") as tmpdir:
            temp_out = Path(tmpdir) / "ken_burns.mp4"
            vf = (
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},"
                f"zoompan=z='{zoom_expr}':x='{pan_x}':y='{pan_y}':d={int(duration_seconds * fps)}:s={width}x{height}:fps={fps},"
                f"fps={fps},format=yuv420p,"
                f"eq=contrast=1.05:saturation=1.1:brightness=-0.02,"
                f"noise=alls=4:allf=t+u,"
                f"vignette=PI/5"
            )
            cmd = [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                str(image_path),
                "-t",
                f"{duration_seconds:.3f}",
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(fps),
                "-movflags",
                "+faststart",
                str(temp_out),
            ]
            _run_ffmpeg(cmd)
            shutil.move(str(temp_out), str(output_path))

        return VideoGenerationResult(
            provider="ffmpeg_ken_burns",
            image_path=image_path,
            output_path=output_path,
            duration_seconds=duration_seconds,
            metadata={"motion_prompt": motion_prompt, "scene_number": scene_number, "width": width, "height": height, "fps": fps},
        )

    def make_black_glitch_end_card(
        self,
        output_path: str | Path,
        *,
        text: str,
        duration_seconds: float = 1.5,
    ) -> Path:
        out = Path(output_path)
        _ensure_parent(out)
        if _which_or_none("ffmpeg") is None:
            raise RuntimeError("ffmpeg is required for end card generation.")

        width = self.config.app.target_video.width
        height = self.config.app.target_video.height
        fps = self.config.app.target_video.fps

        with tempfile.TemporaryDirectory(prefix="end_card_") as tmpdir:
            card_png = Path(tmpdir) / "card.png"
            card_mp4 = Path(tmpdir) / "card.mp4"
            self._render_end_card_image(card_png, text=text, size=(width, height))
            vf = (
                f"scale={width}:{height},format=yuv420p,"
                f"noise=alls=8:allf=t+u,"
                f"eq=contrast=1.12:saturation=0.9:brightness=-0.12"
            )
            cmd = [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                str(card_png),
                "-t",
                f"{duration_seconds:.3f}",
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(fps),
                "-movflags",
                "+faststart",
                str(card_mp4),
            ]
            _run_ffmpeg(cmd)
            shutil.move(str(card_mp4), str(out))
        return out

    def _render_end_card_image(self, path: Path, *, text: str, size: tuple[int, int]) -> None:
        width, height = size
        img = Image.new("RGB", (width, height), (2, 2, 5))
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        for y in range(height):
            t = y / max(1, height - 1)
            val = int(5 + (18 * (1 - t)))
            Image.Image.paste(img, Image.new("RGB", (width, 1), (val, val, val)), (0, y))
        draw = ImageDraw.Draw(overlay)
        for i in range(6):
            y = int(height * (0.2 + i * 0.08))
            draw.rectangle((0, y, width, y + 4), fill=(155, 80, 255, 50))
        cx = width // 2
        cy = int(height * 0.44)
        draw.ellipse((cx - 80, cy - 80, cx + 80, cy + 80), outline=(140, 90, 255, 145), width=4)
        draw.line((cx - 110, cy, cx + 110, cy), fill=(255, 80, 90, 110), width=2)

        img_rgba = img.convert("RGBA")
        img_rgba = Image.alpha_composite(img_rgba, overlay)
        try:
            from PIL import ImageFont

            font_candidates = [
                os.getenv("IMAGE_FONT_PATH"),
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                "C:\\Windows\\Fonts\\arialbd.ttf",
            ]
            font = None
            for candidate in font_candidates:
                if candidate and Path(candidate).exists():
                    try:
                        font = ImageFont.truetype(candidate, size=max(28, width // 32))
                        break
                    except Exception:
                        continue
            if font is None:
                font = ImageFont.load_default()
            d = ImageDraw.Draw(img_rgba)
            bbox = d.multiline_textbbox((0, 0), text, font=font, spacing=10, align="center")
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            x = (width - tw) // 2
            y = int(height * 0.62) - th // 2
            d.multiline_text((x, y), text, font=font, fill=(245, 245, 250, 255), spacing=10, align="center")
        except Exception:
            pass

        img_rgba.save(path, format="PNG")
