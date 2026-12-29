from __future__ import annotations

import base64
import hashlib
import logging
import os
import random
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from core.config import PipelineConfig

try:
    from openai import OpenAI
except Exception:  # pragma: no cover
    OpenAI = None  # type: ignore[assignment]


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class ImageGenerationResult:
    provider: str
    prompt: str
    output_path: Path
    metadata: dict[str, Any]


def _prompt_seed(prompt: str, salt: str = "") -> int:
    digest = hashlib.sha256(f"{salt}::{prompt}".encode("utf-8")).hexdigest()
    return int(digest[:16], 16)


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        os.getenv("IMAGE_FONT_PATH"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
        "C:\\Windows\\Fonts\\arialbd.ttf" if bold else "C:\\Windows\\Fonts\\arial.ttf",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            try:
                return ImageFont.truetype(candidate, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.strip().lstrip("#")
    if len(value) != 6:
        return (20, 20, 24)
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _clip_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> str:
    if not text:
        return ""
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), trial, font=font)
        width = bbox[2] - bbox[0]
        if width <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\n".join(lines)


def _apply_cinematic_grain(img: Image.Image, seed: int) -> Image.Image:
    rnd = random.Random(seed)
    rgba = img.convert("RGBA")
    px = rgba.load()
    width, height = rgba.size

    for y in range(height):
        for x in range(width):
            if rnd.random() < 0.06:
                r, g, b, a = px[x, y]
                delta = rnd.randint(-18, 18)
                px[x, y] = (
                    max(0, min(255, r + delta)),
                    max(0, min(255, g + delta)),
                    max(0, min(255, b + delta)),
                    a,
                )
    return rgba


def _apply_vignette(img: Image.Image) -> Image.Image:
    base = img.convert("RGBA")
    width, height = base.size
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    max_r = max(width, height) * 0.75
    for i in range(8):
        alpha = 28 - i * 3
        inset = int(i * max_r * 0.045)
        draw.ellipse(
            (0 + inset, 0 + inset, width - inset, height - inset),
            outline=(0, 0, 0, max(0, alpha)),
            width=max(12, int(max_r * 0.03)),
        )
    return Image.alpha_composite(base, overlay)


def _draw_film_bars(img: Image.Image) -> Image.Image:
    base = img.convert("RGBA")
    width, height = base.size
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    bar_h = max(34, int(height * 0.04))
    draw.rectangle((0, 0, width, bar_h), fill=(0, 0, 0, 110))
    draw.rectangle((0, height - bar_h, width, height), fill=(0, 0, 0, 110))
    return Image.alpha_composite(base, overlay)


def _make_offline_cinematic_frame(prompt: str, size: tuple[int, int], series_title: str | None = None) -> Image.Image:
    width, height = size
    seed = _prompt_seed(prompt, series_title or "")
    rnd = random.Random(seed)

    bg = Image.new("RGB", (width, height), _hex_to_rgb("#0b0d14"))
    draw = ImageDraw.Draw(bg)

    top = _hex_to_rgb("#07111f")
    mid = _hex_to_rgb("#12162a")
    bottom = _hex_to_rgb("#05060a")
    for y in range(height):
        t = y / max(1, height - 1)
        if t < 0.55:
            local = t / 0.55
            color = tuple(int(top[i] * (1 - local) + mid[i] * local) for i in range(3))
        else:
            local = (t - 0.55) / 0.45
            color = tuple(int(mid[i] * (1 - local) + bottom[i] * local) for i in range(3))
        draw.line((0, y, width, y), fill=color)

    for idx in range(5):
        x0 = int(width * (0.12 + idx * 0.16 + rnd.uniform(-0.03, 0.03)))
        y0 = int(height * rnd.uniform(0.10, 0.30))
        x1 = x0 + int(width * rnd.uniform(0.15, 0.35))
        y1 = y0 + int(height * rnd.uniform(0.22, 0.55))
        draw.line((x0, y0, x1, y1), fill=(120, 55, 220), width=rnd.randint(3, 9))

    for idx in range(4):
        pad_x = int(width * (0.10 + idx * 0.05))
        pad_y = int(height * (0.14 + idx * 0.03))
        color = (18 + idx * 10, 20 + idx * 8, 30 + idx * 8, 180)
        draw.rounded_rectangle(
            (pad_x, pad_y, width - pad_x, height - pad_y),
            radius=24,
            outline=(65, 70, 110),
            width=2,
            fill=color,
        )

    for _ in range(70):
        x = rnd.randint(0, width - 1)
        y = rnd.randint(0, height - 1)
        if rnd.random() < 0.8:
            color = (160, 90, 255, rnd.randint(40, 150))
        else:
            color = (255, 80, 70, rnd.randint(35, 100))
        draw.ellipse((x, y, x + rnd.randint(2, 6), y + rnd.randint(2, 6)), fill=color)

    spotlight = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(spotlight)
    sdraw.ellipse(
        (int(width * 0.18), int(height * 0.16), int(width * 0.82), int(height * 0.82)),
        fill=(140, 80, 255, 45),
    )
    bg = Image.alpha_composite(bg.convert("RGBA"), spotlight)
    bg = bg.filter(ImageFilter.GaussianBlur(radius=1.1))

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    panel_h = int(height * 0.27)
    odraw.rounded_rectangle(
        (int(width * 0.06), height - panel_h - int(height * 0.06), width - int(width * 0.06), height - int(height * 0.06)),
        radius=30,
        fill=(5, 7, 11, 175),
        outline=(120, 90, 255, 120),
        width=2,
    )

    title_font = _load_font(max(28, width // 30), bold=True)
    body_font = _load_font(max(20, width // 45), bold=False)
    heading = series_title or "Cinematic Test Frame"
    odraw.text((int(width * 0.095), height - panel_h - int(height * 0.025)), heading, font=title_font, fill=(242, 244, 250, 255))
    wrapped = _clip_text(odraw, prompt[:420], body_font, int(width * 0.82))
    odraw.text((int(width * 0.095), height - panel_h + int(height * 0.07)), wrapped, font=body_font, fill=(205, 205, 220, 255), spacing=8)

    combined = Image.alpha_composite(bg, overlay)
    combined = _apply_cinematic_grain(combined, seed)
    combined = _apply_vignette(combined)
    combined = _draw_film_bars(combined)
    return ImageOps.autocontrast(combined.convert("RGB"))


class ImageProvider:
    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.backend = os.getenv("IMAGE_PROVIDER_BACKEND", "auto").strip().lower()
        self.openai_api_key = os.getenv("OPENAI_API_KEY") or config.openai.api_key
        self.fal_api_key = os.getenv("FAL_API_KEY", "").strip()
        self.fal_image_endpoint = os.getenv("FAL_IMAGE_ENDPOINT", "").strip()
        self.openai_model = os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1").strip()
        self.pollinations_model = os.getenv("POLLINATIONS_IMAGE_MODEL", "flux").strip()
        self.timeout_seconds = int(os.getenv("IMAGE_PROVIDER_TIMEOUT_SECONDS", "120"))
        self._openai_client = None
        if self.openai_api_key and OpenAI is not None:
            self._openai_client = OpenAI(api_key=self.openai_api_key)

    def generate(
        self,
        prompt: str,
        output_path: str | Path,
        *,
        size: tuple[int, int] = (1080, 1920),
        series_title: str | None = None,
        negative_prompt: str | None = None,
        fallback_label: str | None = None,
    ) -> ImageGenerationResult:
        out = Path(output_path)
        _ensure_parent(out)

        providers_to_try = self._ordered_backends()
        last_error: Exception | None = None

        for backend in providers_to_try:
            try:
                if backend == "openai":
                    if self._openai_client is None:
                        continue
                    return self._generate_with_openai(prompt, out, size=size, series_title=series_title)
                if backend == "fal":
                    if not self.fal_api_key or not self.fal_image_endpoint:
                        continue
                    return self._generate_with_fal(prompt, out, size=size, series_title=series_title, negative_prompt=negative_prompt)
                if backend == "pollinations":
                    return self._generate_with_pollinations(prompt, out, size=size, series_title=series_title)
                if backend == "offline":
                    img = _make_offline_cinematic_frame(prompt, size=size, series_title=series_title or fallback_label)
                    img.save(out, format="PNG", optimize=True)
                    return ImageGenerationResult(
                        provider="offline",
                        prompt=prompt,
                        output_path=out,
                        metadata={"size": size, "label": series_title or fallback_label or "offline"},
                    )
            except Exception as exc:
                LOGGER.warning("Image provider backend %s failed: %s", backend, exc)
                last_error = exc

        if last_error is not None:
            LOGGER.warning("All image provider backends failed; using offline fallback.")
        img = _make_offline_cinematic_frame(prompt, size=size, series_title=series_title or fallback_label)
        img.save(out, format="PNG", optimize=True)
        return ImageGenerationResult(
            provider="offline",
            prompt=prompt,
            output_path=out,
            metadata={"size": size, "label": series_title or fallback_label or "offline"},
        )

    def _ordered_backends(self) -> list[str]:
        if self.backend in {"openai", "fal", "pollinations", "offline"}:
            return [self.backend]
        return ["openai", "fal", "pollinations", "offline"]

    def _generate_with_pollinations(
        self,
        prompt: str,
        output_path: Path,
        *,
        size: tuple[int, int],
        series_title: str | None,
    ) -> ImageGenerationResult:
        width, height = size
        seed = _prompt_seed(prompt, series_title or "") % 1_000_000
        # Keep URL prompt concise and safe for GET request limits
        clean_prompt = " ".join(prompt.split())[:900]
        encoded = urllib.parse.quote(clean_prompt, safe="")
        url = (
            f"https://image.pollinations.ai/prompt/{encoded}"
            f"?width={width}&height={height}&seed={seed}&model={self.pollinations_model}&nologo=true"
        )
        headers = {"User-Agent": "AI-Series-Factory/1.0"}

        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                response = requests.get(url, headers=headers, timeout=self.timeout_seconds)
                response.raise_for_status()
                content_type = response.headers.get("Content-Type", "").lower()
                if "image" not in content_type or len(response.content) < 5000:
                    raise RuntimeError(f"Unexpected Pollinations response ({content_type}, {len(response.content)} bytes)")
                output_path.write_bytes(response.content)
                return ImageGenerationResult(
                    provider="pollinations_flux",
                    prompt=clean_prompt,
                    output_path=output_path,
                    metadata={"model": self.pollinations_model, "seed": seed, "size": size},
                )
            except Exception as exc:
                last_exc = exc
                LOGGER.warning("Pollinations attempt %s/3 failed: %s", attempt, exc)
                if attempt < 3:
                    time.sleep(3 * attempt)

        raise RuntimeError(f"Pollinations failed after retries: {last_exc}")

    def _generate_with_openai(
        self,
        prompt: str,
        output_path: Path,
        *,
        size: tuple[int, int],
        series_title: str | None,
    ) -> ImageGenerationResult:
        if self._openai_client is None:
            raise RuntimeError("OpenAI client is not configured.")
        size_text = self._size_to_openai(size)
        response = self._openai_client.images.generate(
            model=self.openai_model,
            prompt=prompt,
            size=size_text,
        )
        data = response.data[0]
        image_bytes = None
        if getattr(data, "b64_json", None):
            image_bytes = base64.b64decode(data.b64_json)
        elif getattr(data, "url", None):
            image_bytes = requests.get(data.url, timeout=self.timeout_seconds).content
        if not image_bytes:
            raise RuntimeError("OpenAI image response did not contain image bytes.")
        output_path.write_bytes(image_bytes)
        return ImageGenerationResult(
            provider="openai",
            prompt=prompt,
            output_path=output_path,
            metadata={"model": self.openai_model, "size": size_text, "series_title": series_title},
        )

    def _generate_with_fal(
        self,
        prompt: str,
        output_path: Path,
        *,
        size: tuple[int, int],
        series_title: str | None,
        negative_prompt: str | None,
    ) -> ImageGenerationResult:
        payload = {
            "prompt": prompt,
            "image_size": {"width": size[0], "height": size[1]},
            "num_images": 1,
        }
        if negative_prompt:
            payload["negative_prompt"] = negative_prompt

        headers = {
            "Authorization": f"Key {self.fal_api_key}",
            "Content-Type": "application/json",
        }
        response = requests.post(self.fal_image_endpoint, headers=headers, json=payload, timeout=self.timeout_seconds)
        response.raise_for_status()
        data = response.json()

        image_bytes = self._extract_image_bytes_from_any_response(data)
        if image_bytes is None:
            raise RuntimeError(f"Could not locate image bytes in Fal.ai response: {data!r}")
        output_path.write_bytes(image_bytes)
        return ImageGenerationResult(
            provider="fal",
            prompt=prompt,
            output_path=output_path,
            metadata={"series_title": series_title, "raw_keys": sorted(data.keys()) if isinstance(data, dict) else None},
        )

    def _extract_image_bytes_from_any_response(self, data: Any) -> bytes | None:
        if isinstance(data, dict):
            for key in ("image", "image_bytes", "bytes"):
                value = data.get(key)
                if isinstance(value, str):
                    return base64.b64decode(value)
            for key in ("url", "image_url"):
                url = data.get(key)
                if isinstance(url, str) and url.startswith("http"):
                    return requests.get(url, timeout=self.timeout_seconds).content
            for key in ("images", "outputs", "data", "result"):
                value = data.get(key)
                image_bytes = self._extract_image_bytes_from_any_response(value)
                if image_bytes is not None:
                    return image_bytes
        elif isinstance(data, list):
            for item in data:
                image_bytes = self._extract_image_bytes_from_any_response(item)
                if image_bytes is not None:
                    return image_bytes
        elif isinstance(data, str):
            if data.startswith("http"):
                return requests.get(data, timeout=self.timeout_seconds).content
            try:
                return base64.b64decode(data)
            except Exception:
                return None
        return None

    @staticmethod
    def _size_to_openai(size: tuple[int, int]) -> str:
        width, height = size
        if width == 1024 and height == 1024:
            return "1024x1024"
        if width == 1536 and height == 1024:
            return "1536x1024"
        if width == 1024 and height == 1536:
            return "1024x1536"
        if width >= height:
            return "1536x1024"
        return "1024x1536"
