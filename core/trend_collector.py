from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
from typing import Any


@dataclass
class TrendSignal:
    source: str
    topic: str
    score: float = 0.0
    notes: str = ""


GLOBAL_LOOP_ROOM_SIGNALS = [
    TrendSignal(source="global_scifi", topic="a hallway that adds one extra door every midnight", score=0.96, notes="high retention mystery"),
    TrendSignal(source="global_scifi", topic="the security camera footage showing tomorrow", score=0.95, notes="viral hook"),
    TrendSignal(source="global_scifi", topic="a voice message sent from inside the same room", score=0.94, notes="psychological thriller"),
    TrendSignal(source="global_scifi", topic="why the clock stops at 03:14 in Room 404", score=0.93, notes="series lore"),
    TrendSignal(source="global_scifi", topic="the stranger who remembers the previous loop", score=0.92, notes="character twist"),
    TrendSignal(source="global_scifi", topic="a mirror that lags two seconds behind reality", score=0.91, notes="visual hook"),
    TrendSignal(source="global_scifi", topic="the exit sign that leads back to the start", score=0.90, notes="loop escalation"),
    TrendSignal(source="global_scifi", topic="an elevator button for a floor that does not exist", score=0.89, notes="liminal horror"),
    TrendSignal(source="global_scifi", topic="a note written in your own handwriting you never wrote", score=0.88, notes="cliffhanger"),
    TrendSignal(source="global_scifi", topic="the rule nobody inside the facility is allowed to break", score=0.87, notes="worldbuilding"),
    TrendSignal(source="global_scifi", topic="what happens when two loops collide in the corridor", score=0.86, notes="plot twist"),
    TrendSignal(source="global_scifi", topic="the hidden blueprint behind the entire simulation", score=0.85, notes="blueprint CTA bridge"),
    TrendSignal(source="global_scifi", topic="a phone call from your own number warning you not to open the door", score=0.84, notes="instant hook"),
    TrendSignal(source="global_scifi", topic="the silent watcher standing at the end of the fluorescent hall", score=0.83, notes="visual tension"),
    TrendSignal(source="global_scifi", topic="why everyone forgets what happened after 60 seconds", score=0.82, notes="retention loop"),
    TrendSignal(source="global_scifi", topic="the glitch in the vending machine that reveals the exit code", score=0.81, notes="detail reveal"),
]


def _load_local_signals(path: Path) -> list[TrendSignal]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []

    signals: list[TrendSignal] = []
    for item in data if isinstance(data, list) else []:
        if isinstance(item, dict) and item.get("topic"):
            signals.append(
                TrendSignal(
                    source=str(item.get("source", "local")),
                    topic=str(item["topic"]),
                    score=float(item.get("score", 0.5)),
                    notes=str(item.get("notes", "")),
                )
            )
    return signals


def collect_trends(limit: int = 12) -> list[TrendSignal]:
    path = Path(os.getenv("TREND_SEED_FILE", "data/trends.json"))
    signals = _load_local_signals(path)
    if len(signals) < 8:
        signals.extend(GLOBAL_LOOP_ROOM_SIGNALS[:])

    today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    seen: set[str] = set()
    unique: list[TrendSignal] = []

    for signal in signals:
        key = signal.topic.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        digest = int(hashlib.sha256(f"{today_key}:{key}".encode("utf-8")).hexdigest()[:6], 16)
        daily_shift = (digest % 100) / 1000.0
        signal.score = round(min(0.99, signal.score * 0.85 + daily_shift + 0.08), 3)
        unique.append(signal)

    unique.sort(key=lambda x: x.score, reverse=True)
    return unique[:limit]


class TrendCollector:
    def __init__(self, config: Any = None) -> None:
        self.config = config

    def collect(self, series_id: str | None = None, limit: int = 12) -> list[dict[str, Any]]:
        signals = collect_trends(limit=limit)
        return [
            {
                "title": s.topic,
                "topic": s.topic,
                "score": round(s.score * 100, 1),
                "source": s.source,
                "notes": s.notes,
                "series_id": series_id,
            }
            for s in signals
        ]
