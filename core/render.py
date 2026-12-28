from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

from .config import AppConfig
from .script_writer import ScriptPackage, Scene


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return [""]

    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        test = f"{current} {word}"
        if draw.textbbox((0, 0), test, font=font)[2] <= max_width:
            current = test
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _load_font(size: int) -> ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()


def _scene_canvas(config: AppConfig, scene: Scene, index: int, total: int) -> Image.Image:
    bg = _hex_to_rgb(config.brand.background)
    accent = _hex_to_rgb(config.brand.accent)
    white = _hex_to_rgb(config.brand.text)

    img = Image.new("RGB", (config.video.width, config.video.height), bg)
    draw = ImageDraw.Draw(img)

    # soft accent orb / cartoon glow
    orb_box = (config.video.width - 420, 120, config.video.width - 40, 500)
    draw.ellipse(orb_box, fill=(accent[0], accent[1], accent[2]))

    panel_margin = 70
    panel_top = 350
    panel = [panel_margin, panel_top, config.video.width - panel_margin, config.video.height - 240]
    draw.rounded_rectangle(panel, radius=48, fill=(16, 16, 28), outline=accent, width=4)

    title_font = _load_font(52)
    body_font = _load_font(36)
    small_font = _load_font(28)

    title = config.brand.name
    draw.text((panel_margin + 40, 110), title, font=title_font, fill=white)
    draw.text((panel_margin + 40, 180), f"Scene {index}/{total}", font=small_font, fill=accent)

    wrapped_hook = _fit_text(draw, scene.on_screen_text, body_font, config.video.width - panel_margin * 2 - 80)
    y = panel_top + 90
    for line in wrapped_hook:
        draw.text((panel_margin + 40, y), line, font=body_font, fill=white)
        y += 48

    prompt_font = _load_font(30)
    prompt_lines = _fit_text(draw, scene.visual_prompt, prompt_font, config.video.width - panel_margin * 2 - 80)
    y += 28
    for line in prompt_lines[:3]:
        draw.text((panel_margin + 40, y), line, font=prompt_font, fill=(200, 200, 220))
        y += 38

    footer = f"{scene.duration_sec:.1f}s · premium cartoon automation"
    draw.text((panel_margin + 40, config.video.height - 155), footer, font=small_font, fill=accent)

    # subtle bottom bar
    bar_y = config.video.height - 110
    draw.rounded_rectangle([panel_margin + 40, bar_y, config.video.width - panel_margin - 40, bar_y + 18], radius=9, fill=accent)

    return img


def _write_silent_audio(path: Path, seconds: float) -> None:
    if shutil.which("ffmpeg") is None:
        path.write_bytes(b"")
        return
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t",
        f"{max(1.0, seconds):.2f}",
        "-q:a",
        "9",
        "-acodec",
        "libmp3lame",
        str(path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _assemble_video(frames_dir: Path, output_path: Path, fps: int, audio_path: Path | None = None) -> None:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is required to render mp4 output, but it was not found on PATH.")

    pattern = str(frames_dir / "frame_%03d.png")
    cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(fps),
        "-i",
        pattern,
    ]
    if audio_path and audio_path.exists() and audio_path.stat().st_size > 0:
        cmd.extend(["-i", str(audio_path), "-shortest"])
    cmd.extend([
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(output_path),
    ])
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def render_video(config: AppConfig, script: ScriptPackage, output_name: str | None = None) -> Path:
    output_dir = Path(config.video.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / (output_name or f"{script.title[:40].replace(' ', '_').lower()}.mp4")

    total_seconds = sum(scene.duration_sec for scene in script.scenes)
    fps = config.video.fps
    total_frames = max(1, math.ceil(total_seconds * fps))

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        frames_dir = tmp / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)

        frame_index = 1
        for scene in script.scenes:
            scene_frames = max(1, round(scene.duration_sec * fps))
            base_frame = _scene_canvas(config, scene, scene.index, len(script.scenes))
            for _ in range(scene_frames):
                frame_path = frames_dir / f"frame_{frame_index:03d}.png"
                base_frame.save(frame_path)
                frame_index += 1

        audio_path = tmp / "silent.mp3"
        _write_silent_audio(audio_path, total_seconds)
        _assemble_video(frames_dir, output_path, fps=fps, audio_path=audio_path)

    return output_path
