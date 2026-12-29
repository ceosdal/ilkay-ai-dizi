from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import urllib.request
import xml.etree.ElementTree as ET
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
    TrendSignal(source="seed", topic="Gece yarısı gelen gizemli bildirim", score=0.82, notes="cinematic mystery"),
    TrendSignal(source="seed", topic="Aynı günü tekrar yaşamanın tek kuralı", score=0.80, notes="loop concept"),
    TrendSignal(source="seed", topic="Yapay zeka ile 30 saniyede sinema sahnesi", score=0.78, notes="AI filmmaking"),
    TrendSignal(source="seed", topic="Kimsenin fark etmediği küçük detay", score=0.76, notes="retention hook"),
    TrendSignal(source="seed", topic="İlk 2 saniyede izleyiciyi kilitleyen kurgu", score=0.74, notes="short-form growth"),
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


def _fetch_google_trends_rss(geo: str = "TR", limit: int = 6) -> list[TrendSignal]:
    url = f"https://trends.google.com/trending/rss?geo={geo}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    signals: list[TrendSignal] = []
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        for idx, item in enumerate(root.findall(".//item")[:limit]):
            title = (item.findtext("title") or "").strip()
            if title:
                signals.append(
                    TrendSignal(
                        source=f"google_trends_{geo.lower()}",
                        topic=title,
                        score=max(0.60, 0.96 - idx * 0.04),
                        notes="live daily trend",
                    )
                )
    except Exception:
        pass
    return signals


def _fetch_reddit_hot(subreddit: str = "aivideo", limit: int = 4) -> list[TrendSignal]:
    url = f"https://www.reddit.com/r/{subreddit}/hot.json?limit={limit}"
    req = urllib.request.Request(url, headers={"User-Agent": "ai-series-command-center/1.0"})
    signals: list[TrendSignal] = []
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        posts = payload.get("data", {}).get("children", [])
        for idx, post in enumerate(posts):
            title = str(post.get("data", {}).get("title", "")).strip()
            if title:
                signals.append(
                    TrendSignal(
                        source=f"reddit_r_{subreddit}",
                        topic=title[:120],
                        score=max(0.55, 0.90 - idx * 0.05),
                        notes="community trend",
                    )
                )
    except Exception:
        pass
    return signals


def collect_trends(limit: int = 10) -> list[TrendSignal]:
    """Collect live trend signals with offline-safe fallback."""
    path = Path(os.getenv("TREND_SEED_FILE", "data/trends.json"))
    signals: list[TrendSignal] = []

    if os.getenv("TREND_LIVE_ENABLED", "1") != "0":
        signals.extend(_fetch_google_trends_rss(os.getenv("TREND_GEO", "TR"), limit=6))
        signals.extend(_fetch_reddit_hot("aivideo", limit=4))

    signals.extend(_load_local_signals(path))
    if len(signals) < 6:
        signals.extend(DEFAULT_SIGNALS[:])

    now = datetime.now(timezone.utc)
    day_bias = (now.day % 7) / 20.0
    seen: set[str] = set()
    unique: list[TrendSignal] = []
    for signal in signals:
        key = signal.topic.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        signal.score = min(1.0, round(signal.score + day_bias, 3))
        unique.append(signal)

    unique.sort(key=lambda x: x.score, reverse=True)
    return unique[:limit]


class TrendCollector:
    """Adapter expected by BriefEngine."""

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
