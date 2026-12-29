from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from core.config import PipelineConfig

try:
    import edge_tts
except Exception:  # pragma: no cover
    edge_tts = None  # type: ignore[assignment]


LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class TTSResult:
    provider: str
    text: str
    output_path: Path
    metadata: dict[str, Any]


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _which_or_none(name: str) -> str | None:
    return shutil.which(name)


class TTSProvider:
    def __init__(self, config: PipelineConfig) -> None:
        self.config = config
        self.backend = os.getenv("TTS_PROVIDER_BACKEND", "auto").strip().lower()
        self.elevenlabs_api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
        self.elevenlabs_voice_id = os.getenv("ELEVENLABS_VOICE_ID", "").strip()
        self.elevenlabs_model_id = os.getenv("ELEVENLABS_MODEL_ID", "eleven_multilingual_v2").strip()
        self.edge_voice = os.getenv("EDGE_TTS_VOICE", "en-US-GuyNeural").strip()
        self.timeout_seconds = int(os.getenv("TTS_PROVIDER_TIMEOUT_SECONDS", "120"))

    def generate(
        self,
        text: str,
        output_path: str | Path,
        *,
        voice_id: str | None = None,
        model_id: str | None = None,
        language: str | None = None,
    ) -> TTSResult:
        out = Path(output_path)
        _ensure_parent(out)

        providers_to_try = self._ordered_backends()
        last_error: Exception | None = None

        for backend in providers_to_try:
            try:
                if backend == "elevenlabs" and self.elevenlabs_api_key:
                    return self._generate_with_elevenlabs(
                        text,
                        out,
                        voice_id=voice_id or self.elevenlabs_voice_id,
                        model_id=model_id or self.elevenlabs_model_id,
                    )
                if backend == "edge" and edge_tts is not None:
                    return self._generate_with_edge_tts(
                        text,
                        out,
                        voice=voice_id or self.edge_voice,
                        language=language,
                    )
                if backend == "cli":
                    return self._generate_with_system_cli(text, out)
            except Exception as exc:
                LOGGER.warning("TTS backend %s failed: %s", backend, exc)
                last_error = exc

        if last_error is not None:
            raise last_error
        raise RuntimeError("No TTS backend is available. Set ELEVENLABS_API_KEY or install edge-tts.")

    def _ordered_backends(self) -> list[str]:
        if self.backend in {"elevenlabs", "edge", "cli"}:
            return [self.backend, "edge", "cli"] if self.backend != "cli" else ["cli"]
        return ["elevenlabs", "edge", "cli"]

    def _generate_with_elevenlabs(self, text: str, output_path: Path, *, voice_id: str, model_id: str) -> TTSResult:
        if not voice_id:
            raise RuntimeError("ELEVENLABS_VOICE_ID is required for ElevenLabs TTS.")
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
        headers = {
            "xi-api-key": self.elevenlabs_api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        payload = {
            "text": text,
            "model_id": model_id,
            "voice_settings": {
                "stability": 0.45,
                "similarity_boost": 0.85,
                "style": 0.25,
                "use_speaker_boost": True,
            },
        }
        response = requests.post(url, headers=headers, json=payload, timeout=self.timeout_seconds)
        response.raise_for_status()
        output_path.write_bytes(response.content)
        return TTSResult(
            provider="elevenlabs",
            text=text,
            output_path=output_path,
            metadata={"voice_id": voice_id, "model_id": model_id, "bytes": len(response.content)},
        )

    def _generate_with_edge_tts(
        self,
        text: str,
        output_path: Path,
        *,
        voice: str,
        language: str | None,
    ) -> TTSResult:
        if edge_tts is None:
            raise RuntimeError("edge_tts is not installed.")
        communicator = edge_tts.Communicate(text=text, voice=voice)
        tmp_mp3 = output_path.with_suffix(".edge.mp3")

        async def _run() -> None:
            await communicator.save(str(tmp_mp3))

        asyncio.run(_run())

        if tmp_mp3.exists():
            tmp_mp3.replace(output_path)
        else:
            raise RuntimeError("Edge-TTS did not create an output file.")

        return TTSResult(
            provider="edge_tts",
            text=text,
            output_path=output_path,
            metadata={"voice": voice, "language": language},
        )

    def _generate_with_system_cli(self, text: str, output_path: Path) -> TTSResult:
        candidates = [
            ("edge-tts", ["edge-tts", "--voice", self.edge_voice, "--text", text, "--write-media", str(output_path)]),
            ("espeak-ng", ["espeak-ng", "-v", self.edge_voice, text]),
            ("espeak", ["espeak", text]),
            ("say", ["say", "-o", str(output_path.with_suffix(".aiff")), text]),
        ]
        for name, cmd in candidates:
            exe = _which_or_none(name)
            if not exe:
                continue
            if name == "edge-tts":
                proc = subprocess.run(cmd, capture_output=True, text=True)
                if proc.returncode == 0 and output_path.exists():
                    return TTSResult(provider="edge_tts_cli", text=text, output_path=output_path, metadata={"command": cmd})
                raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "edge-tts CLI failed")
            if name == "say":
                proc = subprocess.run(cmd, capture_output=True, text=True)
                if proc.returncode == 0:
                    aiff_path = output_path.with_suffix(".aiff")
                    if aiff_path.exists():
                        shutil.move(str(aiff_path), str(output_path))
                        return TTSResult(provider="say_cli", text=text, output_path=output_path, metadata={"command": cmd})
                raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "say CLI failed")
        raise RuntimeError(
            "No usable TTS backend found. Install edge-tts or provide an ElevenLabs API key."
        )
