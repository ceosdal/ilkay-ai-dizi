from __future__ import annotations

from pathlib import Path
from typing import Optional


class VoiceProviderError(RuntimeError):
    pass


def synthesize_voice(text: str, output_path: str | Path, provider: str = "silent") -> Optional[Path]:
    """Placeholder voice abstraction.

    The repository is bootstrapped without secrets. Later, plug ElevenLabs,
    OpenAI, Gemini, or any other TTS provider here. For now, silent video is
    supported so the render pipeline can still run end-to-end.
    """
    if provider == "silent":
        return None

    raise VoiceProviderError(
        f"Voice provider '{provider}' is not wired yet. Add secrets and extend core/voice.py."
    )
