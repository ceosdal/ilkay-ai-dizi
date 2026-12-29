from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from core.config import PipelineConfig
from core.qa_gate import QAGate, QAGateError

LOGGER = logging.getLogger(__name__)


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _which_or_none(name: str) -> str | None:
    return shutil.which(name)


def _run_ffmpeg(cmd: list[str]) -> None:
    LOGGER.debug("Running ffmpeg command: %s", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr.strip() or proc.stdout.strip()}")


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


def _safe_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace(":", r"\:").replace("'", r"\'").replace(",", r"\,").replace("%", r"\%")


def _wrap_lines(text: str, max_chars: int = 28) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        trial = f"{current} {word}".strip()
        if len(trial) <= max_chars or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines[:3]


@dataclass(slots=True)
class AssemblyResult:
    output_path: Path
    episode_dir: Path
    video_path: Path
    carousel_paths: list[Path]
    qa_report: dict[str, Any]


class Assembler:
    def __init__(self, config: PipelineConfig, qa_gate: QAGate | None = None) -> None:
        self.config = config
        self.qa_gate = qa_gate or QAGate(config)

    def assemble_episode(
        self,
        episode_payload: dict[str, Any],
        *,
        scene_video_paths: list[str | Path],
        voiceover_path: str | Path | None = None,
        background_music_path: str | Path | None = None,
        episode_output_dir: str | Path | None = None,
    ) -> AssemblyResult:
        if _which_or_none("ffmpeg") is None:
            raise RuntimeError("ffmpeg is required for assembly.")

        episode_dir = Path(episode_output_dir) if episode_output_dir else self.config.app.output_dir / f"episode_{int(episode_payload['episode_number']):03d}"
        episode_dir.mkdir(parents=True, exist_ok=True)

        final_video = episode_dir / f"{episode_payload.get('output_slug', 'episode')}.mp4"
        final_audio = episode_dir / f"{episode_payload.get('output_slug', 'episode')}.m4a"
        subtitles_path = episode_dir / f"{episode_payload.get('output_slug', 'episode')}.ass"
        carousel_dir = episode_dir / "carousel"
        carousel_dir.mkdir(parents=True, exist_ok=True)

        prepared_clips = self._prepare_scene_clips(episode_payload, scene_video_paths, episode_dir)
        cta_clip = self._make_cta_clip(episode_payload, episode_dir)

        stitched_video = episode_dir / "stitched_video.mp4"
        self._xfade_concat_video(prepared_clips + [cta_clip], stitched_video)

        self._write_ass_subtitles(episode_payload, subtitles_path)
        subtitled_video = episode_dir / "subtitled_video.mp4"
        self._burn_subtitles(stitched_video, subtitles_path, subtitled_video)

        mixed_audio = self._build_audio_track(
            episode_payload,
            voiceover_path=voiceover_path,
            background_music_path=background_music_path,
            output_path=final_audio,
            target_duration=self._video_duration_seconds(subtitled_video),
        )

        self._mux_video_audio(subtitled_video, mixed_audio, final_video)

        carousel_paths = self._build_carousel_from_scene_videos(
            episode_payload,
            scene_video_paths=scene_video_paths,
            output_dir=carousel_dir,
        )

        qa_report = self.qa_gate.validate_episode(
            video_path=final_video,
            carousel_paths=carousel_paths,
            episode_payload=episode_payload,
        )

        return AssemblyResult(
            output_path=final_video,
            episode_dir=episode_dir,
            video_path=final_video,
            carousel_paths=carousel_paths,
            qa_report=qa_report,
        )

    def _prepare_scene_clips(
        self,
        episode_payload: dict[str, Any],
        scene_video_paths: list[str | Path],
        episode_dir: Path,
    ) -> list[Path]:
        scene_paths = [Path(p) for p in scene_video_paths]
        if len(scene_paths) < 6:
            raise ValueError(f"Expected at least 6 scene video clips, got {len(scene_paths)}")

        prepared: list[Path] = []
        for idx, src in enumerate(scene_paths[:6], start=1):
            out = episode_dir / f"scene_{idx:02d}_prep.mp4"
            self._prep_scene_clip(src, out, idx)
            prepared.append(out)
        return prepared

    def _prep_scene_clip(self, src: Path, out: Path, scene_number: int) -> None:
        if _which_or_none("ffmpeg") is None:
            raise RuntimeError("ffmpeg is required for clip prep.")
        vf = (
            f"scale={self.config.app.target_video.width}:{self.config.app.target_video.height}:force_original_aspect_ratio=increase,"
            f"crop={self.config.app.target_video.width}:{self.config.app.target_video.height},"
            f"fps={self.config.app.target_video.fps},"
            f"format=yuv420p,"
            f"eq=contrast=1.05:saturation=1.06:brightness=-0.01,"
            f"noise=alls=3:allf=t+u,"
            f"vignette=PI/6,"
            f"fade=t=in:st=0:d=0.18,"
            f"fade=t=out:st=3.52:d=0.18"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-vf",
            vf,
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(self.config.app.target_video.fps),
            "-movflags",
            "+faststart",
            str(out),
        ]
        _run_ffmpeg(cmd)

    def _make_cta_clip(self, episode_payload: dict[str, Any], episode_dir: Path) -> Path:
        out = episode_dir / "cta_end_card.mp4"
        width = self.config.app.target_video.width
        height = self.config.app.target_video.height
        text = str(
            episode_payload.get("ending", {}).get(
                "cta_end_card",
                "This entire universe was built with AI — Blueprint in bio.",
            )
        )
        if _which_or_none("ffmpeg") is None:
            raise RuntimeError("ffmpeg is required for CTA clip generation.")

        with tempfile.TemporaryDirectory(prefix="cta_card_") as tmpdir:
            png = Path(tmpdir) / "cta.png"
            self._render_cta_image(png, text=text, size=(width, height))
            vf = (
                f"scale={width}:{height},format=yuv420p,"
                f"eq=contrast=1.10:saturation=0.85:brightness=-0.15,"
                f"noise=alls=8:allf=t+u,"
                f"vignette=PI/5"
            )
            cmd = [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                str(png),
                "-t",
                "1.5",
                "-vf",
                vf,
                "-r",
                str(self.config.app.target_video.fps),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(out),
            ]
            _run_ffmpeg(cmd)
        return out

    def _render_cta_image(self, path: Path, *, text: str, size: tuple[int, int]) -> None:
        width, height = size
        img = Image.new("RGB", (width, height), (2, 2, 6))
        draw = ImageDraw.Draw(img)
        for i in range(12):
            y = int(height * (0.08 + i * 0.07))
            color = (120 + (i % 3) * 30, 40, 190 if i % 2 == 0 else 255)
            draw.rectangle((0, y, width, y + 2), fill=color)
        draw.rounded_rectangle(
            (int(width * 0.13), int(height * 0.28), int(width * 0.87), int(height * 0.72)),
            radius=34,
            outline=(120, 90, 255),
            width=3,
        )
        font = _load_font(max(26, width // 34), bold=True)
        sub_font = _load_font(max(18, width // 52), bold=False)
        lines = _wrap_lines(text, 34)
        total_h = 0
        heights: list[int] = []
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            h = bbox[3] - bbox[1]
            heights.append(h)
            total_h += h
        text_y = int(height * 0.50 - total_h * 0.55)
        for line, h in zip(lines, heights, strict=False):
            bbox = draw.textbbox((0, 0), line, font=font)
            tw = bbox[2] - bbox[0]
            x = (width - tw) // 2
            draw.text((x, text_y), line, font=font, fill=(245, 245, 250))
            text_y += h + 10

        footer = "Blueprint in bio."
        fbbox = draw.textbbox((0, 0), footer, font=sub_font)
        fx = (width - (fbbox[2] - fbbox[0])) // 2
        draw.text((fx, int(height * 0.78)), footer, font=sub_font, fill=(200, 200, 220))
        img = img.filter(ImageFilter.GaussianBlur(radius=0.2))
        img.save(path, format="PNG")

    def _xfade_concat_video(self, clip_paths: list[Path], output_path: Path) -> None:
        if len(clip_paths) == 1:
            shutil.copyfile(clip_paths[0], output_path)
            return

        clip_durations = [self._probe_duration(p) for p in clip_paths]
        total_inputs = len(clip_paths)
        ffmpeg_inputs: list[str] = []
        for p in clip_paths:
            ffmpeg_inputs.extend(["-i", str(p)])

        filter_parts: list[str] = []
        for i in range(total_inputs):
            filter_parts.append(f"[{i}:v]setpts=PTS-STARTPTS,format=yuv420p[v{i}]")

        current_label = "[v0]"
        current_duration = clip_durations[0]
        transitions = []
        for i in range(1, total_inputs):
            next_label = f"[v{i}]"
            transition_start = max(0.0, current_duration - 0.22)
            out_label = f"[x{i}]"
            filter_parts.append(
                f"{current_label}{next_label}xfade=transition=fadeblack:duration=0.22:offset={transition_start:.3f}{out_label}"
            )
            current_label = out_label
            current_duration = current_duration + clip_durations[i] - 0.22
            transitions.append((i, transition_start))

        filter_complex = ";".join(filter_parts)

        cmd = [
            "ffmpeg",
            "-y",
            *ffmpeg_inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            current_label,
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(self.config.app.target_video.fps),
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        _run_ffmpeg(cmd)

    def _write_ass_subtitles(self, episode_payload: dict[str, Any], subtitles_path: Path) -> None:
        scene_entries = episode_payload.get("scenes", []) or []
        style = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            "PlayResX: 1080\n"
            "PlayResY: 1920\n"
            "ScaledBorderAndShadow: yes\n"
            "\n"
            "[V4+ Styles]\n"
            "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
            "Style: Default,DejaVu Sans,42,&H00F5F5F5,&H00FFFFFF,&H90000000,&H60000000,1,0,0,0,100,100,0,0,1,3,1,2,60,60,120,1\n"
            "\n[Events]\n"
            "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
        )
        events: list[str] = []
        for scene in scene_entries:
            start = self._seconds_to_ass_time(float(scene.get("start_second", 0)))
            end = self._seconds_to_ass_time(float(scene.get("end_second", 0)) - 0.05)
            subtitle = str(scene.get("subtitle", "")).strip()
            if not subtitle:
                continue
            events.append(
                f"Dialogue: 0,{start},{end},Default,,0,0,0,,{_safe_text(subtitle)}"
            )

        subtitles_path.write_text(style + "\n".join(events) + "\n", encoding="utf-8")

    def _burn_subtitles(self, input_video: Path, ass_path: Path, output_video: Path) -> None:
        vf = f"subtitles={ass_path.as_posix()}"
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_video),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-an",
            "-movflags",
            "+faststart",
            str(output_video),
        ]
        _run_ffmpeg(cmd)

    def _build_audio_track(
        self,
        episode_payload: dict[str, Any],
        *,
        voiceover_path: str | Path | None,
        background_music_path: str | Path | None,
        output_path: Path,
        target_duration: float,
    ) -> Path:
        if voiceover_path is None and background_music_path is None:
            return self._make_silent_audio(output_path, target_duration)

        if voiceover_path is None:
            return self._loop_music_only(Path(background_music_path), output_path, target_duration)

        if background_music_path is None:
            return self._normalize_voice_only(Path(voiceover_path), output_path)

        voice = Path(voiceover_path)
        music = Path(background_music_path)
        if _which_or_none("ffmpeg") is None:
            raise RuntimeError("ffmpeg is required for audio rendering.")

        with tempfile.TemporaryDirectory(prefix="audio_mix_") as tmpdir:
            mixed = Path(tmpdir) / "mixed.wav"
            cmd = [
                "ffmpeg",
                "-y",
                "-i",
                str(music),
                "-i",
                str(voice),
                "-filter_complex",
                (
                    "[0:a]volume=0.28[music];"
                    "[1:a]asplit[voicea][voicesc];"
                    "[music][voicesc]sidechaincompress=threshold=0.018:ratio=10:attack=25:release=260[ducked];"
                    "[ducked][voicea]amix=inputs=2:duration=first:dropout_transition=2[aout]"
                ),
                "-map",
                "[aout]",
                "-t",
                f"{target_duration:.3f}",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                str(mixed),
            ]
            _run_ffmpeg(cmd)
            shutil.move(str(mixed), str(output_path))
        return output_path

    def _make_silent_audio(self, output_path: Path, target_duration: float) -> Path:
        if _which_or_none("ffmpeg") is None:
            raise RuntimeError("ffmpeg is required for silent audio generation.")
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-t",
            f"{target_duration:.3f}",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(output_path),
        ]
        _run_ffmpeg(cmd)
        return output_path

    def _normalize_voice_only(self, voice_path: Path, output_path: Path) -> Path:
        if _which_or_none("ffmpeg") is None:
            raise RuntimeError("ffmpeg is required for audio normalization.")
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(voice_path),
            "-af",
            "loudnorm=I=-16:LRA=11:TP=-1.5",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(output_path),
        ]
        _run_ffmpeg(cmd)
        return output_path

    def _loop_music_only(self, music_path: Path, output_path: Path, target_duration: float) -> Path:
        if _which_or_none("ffmpeg") is None:
            raise RuntimeError("ffmpeg is required for audio generation.")
        cmd = [
            "ffmpeg",
            "-y",
            "-stream_loop",
            "-1",
            "-i",
            str(music_path),
            "-t",
            f"{target_duration:.3f}",
            "-af",
            "volume=0.32,loudnorm=I=-18:LRA=14:TP=-2",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(output_path),
        ]
        _run_ffmpeg(cmd)
        return output_path

    def _mux_video_audio(self, video_path: Path, audio_path: Path, output_path: Path) -> None:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-i",
            str(audio_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        _run_ffmpeg(cmd)

    def _build_carousel_from_scene_videos(
        self,
        episode_payload: dict[str, Any],
        *,
        scene_video_paths: list[str | Path],
        output_dir: Path,
    ) -> list[Path]:
        scene_paths = [Path(p) for p in scene_video_paths[:6]]
        image_paths: list[Path] = []
        for idx, video in enumerate(scene_paths, start=1):
            frame = output_dir / f"scene_{idx:02d}.png"
            self._extract_first_frame(video, frame)
            image_paths.append(frame)

        from core.carousel_builder import CarouselBuilder

        builder = CarouselBuilder(self.config)
        slides = builder.build_from_scene_images(
            episode_payload=episode_payload,
            scene_image_paths=image_paths,
            output_dir=output_dir,
        )
        return slides

    def _extract_first_frame(self, video_path: Path, output_png: Path) -> None:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            str(output_png),
        ]
        _run_ffmpeg(cmd)

    def _probe_duration(self, path: Path) -> float:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"ffprobe failed for {path}")
        data = json.loads(proc.stdout)
        duration = float(data["format"]["duration"])
        return duration

    def _video_duration_seconds(self, path: Path) -> float:
        return self._probe_duration(path)

    @staticmethod
    def _seconds_to_ass_time(seconds: float) -> str:
        seconds = max(0.0, seconds)
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        cs = int(round((seconds - int(seconds)) * 100))
        if cs == 100:
            s += 1
            cs = 0
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"
