from __future__ import annotations

import logging
import os
import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from core.config import PipelineConfig

LOGGER = logging.getLogger(__name__)


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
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


def _fit_cover(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    return ImageOps.fit(image, size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.42))


def _safe_multiline(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> str:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        bbox = draw.multiline_textbbox((0, 0), trial, font=font, spacing=6, align="left")
        if (bbox[2] - bbox[0]) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\n".join(lines)


class CarouselBuilder:
    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.width = config.app.target_video.width
        self.height = config.app.target_video.height

    def build_from_scene_images(
        self,
        *,
        episode_payload: dict[str, Any],
        scene_image_paths: list[str | Path],
        output_dir: str | Path,
    ) -> list[Path]:
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        scenes = episode_payload.get("scenes", []) or []
        if len(scene_image_paths) < 6 or len(scenes) < 6:
            raise ValueError("CarouselBuilder requires 6 scene images and 6 scene entries.")

        slide_paths: list[Path] = []
        for idx in range(6):
            slide_path = out_dir / f"slide_{idx + 1:02d}.png"
            self._render_slide(
                scene_image_path=Path(scene_image_paths[idx]),
                slide_path=slide_path,
                episode_payload=episode_payload,
                scene_payload=scenes[idx],
                slide_index=idx + 1,
                is_last=idx == 5,
            )
            slide_paths.append(slide_path)
        return slide_paths

    def _render_slide(
        self,
        *,
        scene_image_path: Path,
        slide_path: Path,
        episode_payload: dict[str, Any],
        scene_payload: dict[str, Any],
        slide_index: int,
        is_last: bool,
    ) -> None:
        if not scene_image_path.exists():
            raise FileNotFoundError(str(scene_image_path))

        base = Image.new("RGB", (self.width, self.height), (5, 6, 10))
        src = Image.open(scene_image_path).convert("RGB")
        frame = _fit_cover(src, (self.width, self.height))

        frame = ImageEnhance.Contrast(frame).enhance(1.08)
        frame = ImageEnhance.Color(frame).enhance(1.02)
        frame = ImageEnhance.Sharpness(frame).enhance(1.05)

        base.paste(frame, (0, 0))
        overlay = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        for y in range(self.height):
            t = y / max(1, self.height - 1)
            alpha = int(160 * (t ** 1.4))
            draw.line((0, y, self.width, y), fill=(0, 0, 0, alpha))

        badge_font = _load_font(max(24, self.width // 42), bold=True)
        body_font = _load_font(max(28, self.width // 34), bold=True)
        small_font = _load_font(max(20, self.width // 52), bold=False)
        title = str(episode_payload.get("episode_title", episode_payload.get("title", "Episode")))
        series_title = str(episode_payload.get("series_title", "THE LOOP ROOM"))

        badge_text = f"{series_title} • {title}"
        draw.rounded_rectangle(
            (int(self.width * 0.06), int(self.height * 0.06), int(self.width * 0.94), int(self.height * 0.13)),
            radius=24,
            fill=(0, 0, 0, 110),
            outline=(130, 90, 255, 160),
            width=2,
        )
        draw.text((int(self.width * 0.08), int(self.height * 0.072)), badge_text, font=badge_font, fill=(245, 245, 250))

        main_text = str(scene_payload.get("subtitle") or scene_payload.get("beat") or "")
        if is_last:
            main_text = str(
                episode_payload.get("ending", {}).get(
                    "cta_end_card",
                    "This entire universe was built with AI — Blueprint in bio.",
                )
            )
        wrapped_main = _safe_multiline(draw, main_text, body_font, int(self.width * 0.80))
        footer = str(scene_payload.get("beat") or "")
        wrapped_footer = _safe_multiline(draw, footer, small_font, int(self.width * 0.80))

        text_box_top = int(self.height * 0.70)
        panel_h = int(self.height * 0.22)
        draw.rounded_rectangle(
            (int(self.width * 0.06), text_box_top, int(self.width * 0.94), text_box_top + panel_h),
            radius=30,
            fill=(0, 0, 0, 175),
            outline=(150, 110, 255, 90),
            width=2,
        )

        draw.rectangle((int(self.width * 0.09), text_box_top + 20, int(self.width * 0.91), text_box_top + 24), fill=(145, 90, 255, 220))

        main_bbox = draw.multiline_textbbox((0, 0), wrapped_main, font=body_font, spacing=8, align="center")
        main_w = main_bbox[2] - main_bbox[0]
        main_h = main_bbox[3] - main_bbox[1]
        main_x = (self.width - main_w) // 2
        main_y = text_box_top + int((panel_h - main_h) * 0.32)
        draw.multiline_text((main_x, main_y), wrapped_main, font=body_font, fill=(248, 248, 252), spacing=8, align="center")

        if wrapped_footer:
            foot_bbox = draw.multiline_textbbox((0, 0), wrapped_footer, font=small_font, spacing=5, align="center")
            foot_w = foot_bbox[2] - foot_bbox[0]
            foot_h = foot_bbox[3] - foot_bbox[1]
            foot_x = (self.width - foot_w) // 2
            foot_y = text_box_top + panel_h - foot_h - 22
            draw.multiline_text((foot_x, foot_y), wrapped_footer, font=small_font, fill=(210, 210, 225), spacing=5, align="center")

        num_font = _load_font(max(22, self.width // 52), bold=True)
        num_text = f"{slide_index:02d}"
        nbox = draw.textbbox((0, 0), num_text, font=num_font)
        n_w = nbox[2] - nbox[0]
        draw.rounded_rectangle(
            (int(self.width * 0.80), int(self.height * 0.15), int(self.width * 0.92), int(self.height * 0.20)),
            radius=18,
            fill=(130, 90, 255, 180),
        )
        draw.text((int(self.width * 0.86 - n_w / 2), int(self.height * 0.158)), num_text, font=num_font, fill=(255, 255, 255))

        final = Image.alpha_composite(base.convert("RGBA"), overlay)
        final = final.filter(ImageFilter.GaussianBlur(radius=0.0))
        _ensure_parent(slide_path)
        final.convert("RGB").save(slide_path, format="PNG", optimize=True)

    def create_text_only_slide(
        self,
        *,
        title: str,
        body: str,
        output_path: str | Path,
        cta: str | None = None,
    ) -> Path:
        out = Path(output_path)
        _ensure_parent(out)
        img = Image.new("RGB", (self.width, self.height), (4, 4, 8))
        draw = ImageDraw.Draw(img)
        for i in range(10):
            y = int(self.height * (0.12 + i * 0.08))
            draw.rectangle((0, y, self.width, y + 3), fill=(140, 90, 255, 40))
        title_font = _load_font(max(42, self.width // 26), bold=True)
        body_font = _load_font(max(28, self.width // 34), bold=False)
        cta_font = _load_font(max(24, self.width // 42), bold=True)

        title_lines = textwrap.wrap(title, width=22)
        body_lines = textwrap.wrap(body, width=28)
        y = int(self.height * 0.16)
        for line in title_lines:
            bbox = draw.textbbox((0, 0), line, font=title_font)
            draw.text(((self.width - (bbox[2] - bbox[0])) // 2, y), line, font=title_font, fill=(248, 248, 252))
            y += (bbox[3] - bbox[1]) + 12

        y += 20
        for line in body_lines:
            bbox = draw.textbbox((0, 0), line, font=body_font)
            draw.text(((self.width - (bbox[2] - bbox[0])) // 2, y), line, font=body_font, fill=(210, 210, 225))
            y += (bbox[3] - bbox[1]) + 10

        if cta:
            cta_lines = textwrap.wrap(cta, width=26)
            y += 40
            for line in cta_lines:
                bbox = draw.textbbox((0, 0), line, font=cta_font)
                draw.text(((self.width - (bbox[2] - bbox[0])) // 2, y), line, font=cta_font, fill=(145, 90, 255))
                y += (bbox[3] - bbox[1]) + 8

        img.save(out, format="PNG", optimize=True)
        return out
