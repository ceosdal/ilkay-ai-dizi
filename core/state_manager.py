from __future__ import annotations

from dataclasses import dataclass
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from core.config import PipelineConfig, SeriesConfig


@dataclass(slots=True)
class EpisodeRecord:
    series_id: str
    episode_number: int
    title: str
    topic: str | None
    duration_seconds: int
    hook: str
    summary: str
    cliffhanger: str
    payload: dict[str, Any]
    status: str
    created_at: str
    updated_at: str


class StateManager:
    def __init__(self, config: PipelineConfig, db_path: Path | None = None) -> None:
        self.config = config
        self.db_path = db_path or config.runtime.state_db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()
        self.sync_series_definitions()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _ensure_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS series (
                    series_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    genre TEXT NOT NULL,
                    language TEXT NOT NULL,
                    audience TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    series_id TEXT NOT NULL,
                    episode_number INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    topic TEXT,
                    duration_seconds INTEGER NOT NULL,
                    hook TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    cliffhanger TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'draft',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(series_id, episode_number),
                    FOREIGN KEY(series_id) REFERENCES series(series_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_episodes_series_episode
                ON episodes(series_id, episode_number);

                CREATE INDEX IF NOT EXISTS idx_episodes_series_status
                ON episodes(series_id, status);
                """
            )

    def sync_series_definitions(self) -> None:
        with self._connect() as conn:
            for series in self.config.series.values():
                self._upsert_series(conn, series)

    def _upsert_series(self, conn: sqlite3.Connection, series: SeriesConfig) -> None:
        payload = json.dumps(series.to_prompt_context(), ensure_ascii=False)
        conn.execute(
            """
            INSERT INTO series (
                series_id, title, slug, genre, language, audience, config_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            ON CONFLICT(series_id) DO UPDATE SET
                title=excluded.title,
                slug=excluded.slug,
                genre=excluded.genre,
                language=excluded.language,
                audience=excluded.audience,
                config_json=excluded.config_json,
                updated_at=CURRENT_TIMESTAMP
            """,
            (series.series_id, series.title, series.slug, series.genre, series.language, series.audience, payload),
        )

    def list_series(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT series_id, title, slug, genre, language, audience, config_json, created_at, updated_at FROM series ORDER BY series_id"
            ).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def get_series(self, series_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT series_id, title, slug, genre, language, audience, config_json, created_at, updated_at FROM series WHERE series_id = ?",
                (series_id,),
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def get_next_episode_number(self, series_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(episode_number), 0) AS max_episode FROM episodes WHERE series_id = ?",
                (series_id,),
            ).fetchone()
        max_episode = int(row["max_episode"]) if row else 0
        return max_episode + 1

    def get_latest_episode(self, series_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT *
                FROM episodes
                WHERE series_id = ?
                ORDER BY episode_number DESC
                LIMIT 1
                """,
                (series_id,),
            ).fetchone()
        return self._episode_row_to_dict(row) if row else None

    def get_recent_episodes(self, series_id: str, limit: int = 3) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM episodes
                WHERE series_id = ?
                ORDER BY episode_number DESC
                LIMIT ?
                """,
                (series_id, limit),
            ).fetchall()
        return [self._episode_row_to_dict(row) for row in rows][::-1]

    def record_episode(self, episode_payload: dict[str, Any], status: str = "draft") -> dict[str, Any]:
        series_id = str(episode_payload["series_id"])
        episode_number = int(episode_payload["episode_number"])
        title = str(episode_payload.get("episode_title") or episode_payload.get("title") or f"Episode {episode_number}")
        topic = episode_payload.get("selected_topic")
        duration_seconds = int(episode_payload.get("duration_seconds", 30))
        hook = str(episode_payload.get("hook", ""))
        summary = str(episode_payload.get("summary", ""))
        cliffhanger = str(episode_payload.get("cliffhanger", ""))
        payload_json = json.dumps(episode_payload, ensure_ascii=False)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO episodes (
                    series_id, episode_number, title, topic, duration_seconds, hook, summary, cliffhanger, payload_json, status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT(series_id, episode_number) DO UPDATE SET
                    title=excluded.title,
                    topic=excluded.topic,
                    duration_seconds=excluded.duration_seconds,
                    hook=excluded.hook,
                    summary=excluded.summary,
                    cliffhanger=excluded.cliffhanger,
                    payload_json=excluded.payload_json,
                    status=excluded.status,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (
                    series_id,
                    episode_number,
                    title,
                    topic,
                    duration_seconds,
                    hook,
                    summary,
                    cliffhanger,
                    payload_json,
                    status,
                ),
            )

        return self.get_episode(series_id, episode_number) or episode_payload

    def get_episode(self, series_id: str, episode_number: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT *
                FROM episodes
                WHERE series_id = ? AND episode_number = ?
                LIMIT 1
                """,
                (series_id, episode_number),
            ).fetchone()
        return self._episode_row_to_dict(row) if row else None

    def update_episode_status(self, series_id: str, episode_number: int, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE episodes
                SET status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE series_id = ? AND episode_number = ?
                """,
                (status, series_id, episode_number),
            )

    def build_story_context(self, series_id: str, lookback: int = 3) -> dict[str, Any]:
        series_row = self.get_series(series_id)
        if series_row is None:
            raise KeyError(f"Series not found in state: {series_id}")

        recent_episodes = self.get_recent_episodes(series_id, limit=lookback)
        latest_episode = recent_episodes[-1] if recent_episodes else None

        return {
            "series": series_row,
            "recent_episodes": recent_episodes,
            "latest_episode": latest_episode,
            "next_episode_number": self.get_next_episode_number(series_id),
        }

    def export_snapshot(self) -> dict[str, Any]:
        snapshot: dict[str, Any] = {"series": [], "episodes": []}
        for series_row in self.list_series():
            snapshot["series"].append(series_row)
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM episodes ORDER BY series_id, episode_number").fetchall()
        snapshot["episodes"] = [self._episode_row_to_dict(row) for row in rows]
        return snapshot

    def dump_snapshot(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.export_snapshot(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            return {}
        data = dict(row)
        config_json = data.get("config_json")
        if config_json:
            try:
                data["config"] = json.loads(config_json)
            except json.JSONDecodeError:
                data["config"] = {}
        return data

    @staticmethod
    def _episode_row_to_dict(row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            return {}
        data = dict(row)
        payload_json = data.get("payload_json", "{}")
        try:
            data["payload"] = json.loads(payload_json)
        except json.JSONDecodeError:
            data["payload"] = {}
        return data

    def clear_series(self, series_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM episodes WHERE series_id = ?", (series_id,))

    def count_episodes(self, series_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS count FROM episodes WHERE series_id = ?", (series_id,)).fetchone()
        return int(row["count"]) if row else 0
