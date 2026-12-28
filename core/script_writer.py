from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

from .trend_collector import TrendSignal


@dataclass
class Scene:
    index: int
    duration_sec: float
    on_screen_text: str
    narration: str
    visual_prompt: str


@dataclass
class ScriptPackage:
    title: str
    hook: str
    narration: str
    scenes: list[Scene]
    style_notes: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "hook": self.hook,
            "narration": self.narration,
            "style_notes": self.style_notes,
            "scenes": [asdict(scene) for scene in self.scenes],
        }


STYLE_NOTES = (
    "Cartoon, premium, fast-paced, neon accents, strong contrast, bold subtitles, "
    "expressive characters, clean composition, short punchy beats."
)


def build_script(signal: TrendSignal, target_length_seconds: int = 18, max_scenes: int = 5) -> ScriptPackage:
    title = signal.topic.strip()
    hook = f"{title}"

    scenes = [
        Scene(
            index=1,
            duration_sec=3.5,
            on_screen_text="1. saniye: Kanca",
            narration=f"Bugün konu: {title}.",
            visual_prompt="dynamic cartoon intro, office lights, punchy zoom, premium motion graphics",
        ),
        Scene(
            index=2,
            duration_sec=3.5,
            on_screen_text="2. sorun",
            narration="Sorun herkesin yaşadığı ama kimsenin açıkça söylemediği şey.",
            visual_prompt="cartoon character reacting to workflow chaos, floating notifications, subtle humor",
        ),
        Scene(
            index=3,
            duration_sec=3.5,
            on_screen_text="3. çözüm",
            narration="Doğru sistem gelince iş bir anda toparlanıyor.",
            visual_prompt="clean dashboard, AI assistant helping, elegant motion, neon purple UI",
        ),
        Scene(
            index=4,
            duration_sec=3.5,
            on_screen_text="4. sonuç",
            narration="Daha az kaos, daha fazla netlik, daha hızlı karar.",
            visual_prompt="happy founder, smooth workflow, cartoon success scene, cinematic finish",
        ),
        Scene(
            index=5,
            duration_sec=4.0,
            on_screen_text="5. çağrı",
            narration="Bunu otomatik hale getirdiğinde büyüme kendiliğinden başlar.",
            visual_prompt="strong CTA screen, brand logo, social-proof style end card",
        ),
    ]

    if max_scenes < len(scenes):
        scenes = scenes[:max_scenes]

    narration = " ".join(scene.narration for scene in scenes)
    # Keep rough target timing in check by adjusting the last scene.
    total = sum(scene.duration_sec for scene in scenes)
    diff = target_length_seconds - total
    if scenes and abs(diff) > 0.5:
        scenes[-1].duration_sec = max(2.0, scenes[-1].duration_sec + diff)

    return ScriptPackage(
        title=hook,
        hook=hook,
        narration=narration,
        scenes=scenes,
        style_notes=STYLE_NOTES,
    )
