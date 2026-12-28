from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import json
import os
from typing import Any


@dataclass
class TrendSignal:
    source: str
    topic: str
    score: float = 0.0
    notes: str = ""


DEFAULT_SIGNALS = [
    TrendSignal(source="seed", topic="Bir patronun 5 dakikada çöktüğü an", score=0.92, notes="office comedy"),
    TrendSignal(source="seed", topic="AI ile 1 günde kurtarılan iş", score=0.88, notes="business relief"),
    TrendSignal(source="seed", topic="Müşteri WhatsApp'tan kaybolunca ne olur?", score=0.84, notes="B2B pain point"),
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


def collect_trends(limit: int = 5) -> list[TrendSignal]:
    """Collect trend-like inputs from local seed data or a JSON file.

    This repository keeps the collector offline-safe by default. Later, you can
    connect real APIs and keep the same interface.
    """
    path = Path(os.getenv("TREND_SEED_FILE", "data/trends.json"))
    signals = _load_local_signals(path)
    if not signals:
        signals = DEFAULT_SIGNALS[:]

    # Add a daily freshness hint so the same seed can still be reordered.
    now = datetime.now(timezone.utc)
    day_bias = (now.day % 7) / 20.0
    for signal in signals:
        signal.score = min(1.0, signal.score + day_bias)

    signals.sort(key=lambda x: x.score, reverse=True)
    return signals[:limit]
