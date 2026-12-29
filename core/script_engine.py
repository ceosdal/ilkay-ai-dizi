from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import random
import re
import time
from typing import Any, Iterable

from core.config import PipelineConfig, SeriesConfig
from core.state_manager import StateManager

try:
    from openai import OpenAI
except Exception:  # pragma: no cover
    OpenAI = None  # type: ignore[assignment]


LOGGER = logging.getLogger(__name__)


def _slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    value = re.sub(r"-+", "-", value).strip("-")
    return value or "episode"


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _truncate(value: str, max_length: int) -> str:
    text = _clean_text(value)
    if len(text) <= max_length:
        return text
    return text[: max_length - 1].rstrip() + "…"


def _retry_sleep(base_delay: float, attempt: int, max_delay: float) -> None:
    jitter = random.uniform(0.0, min(0.35, base_delay))
    delay = min(max_delay, base_delay * (2 ** (attempt - 1)) + jitter)
    time.sleep(delay)


@dataclass(slots=True)
class ScriptEngineResult:
    payload: dict[str, Any]
    persisted_episode: dict[str, Any] | None = None


class ScriptEngine:
    def __init__(self, config: PipelineConfig, state_manager: StateManager | None = None) -> None:
        self.config = config
        self.state_manager = state_manager or StateManager(config)
        self.logger = logging.getLogger(f"{__name__}.ScriptEngine")
        self._client = None
        if config.openai.api_key and OpenAI is not None:
            self._client = OpenAI(api_key=config.openai.api_key)

    def generate_episode(
        self,
        series_id: str | None = None,
        topic: str | None = None,
        persist: bool = True,
        prefer_remote: bool = True,
    ) -> dict[str, Any]:
        series = self.config.get_series(series_id)
        next_episode_number = self.state_manager.get_next_episode_number(series.series_id)
        history = self.state_manager.build_story_context(series.series_id, lookback=3)
        payload = None

        if prefer_remote and self._client is not None:
            payload = self._generate_with_openai(series, next_episode_number, history, topic)
            if payload is not None:
                payload["generation"]["mode"] = "openai"

        if payload is None:
            payload = self._generate_locally(series, next_episode_number, history, topic)

        normalized = self._normalize_payload(series, next_episode_number, history, topic, payload)

        if persist:
            persisted = self.state_manager.record_episode(normalized, status="draft")
            normalized["persisted_episode"] = persisted

        return normalized

    def _generate_with_openai(
        self,
        series: SeriesConfig,
        episode_number: int,
        history: dict[str, Any],
        topic: str | None,
    ) -> dict[str, Any] | None:
        if self._client is None:
            return None

        system_prompt = self._build_system_prompt(series)
        user_prompt = self._build_user_prompt(series, episode_number, history, topic)

        max_attempts = max(1, self.config.openai.max_retries, self.config.app.retry_policy.max_attempts)
        base_delay = self.config.app.retry_policy.base_delay_seconds
        max_delay = self.config.app.retry_policy.max_delay_seconds

        last_error: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            try:
                response = self._client.chat.completions.create(
                    model=self.config.openai.json_model or self.config.openai.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0.75,
                    response_format={"type": "json_object"},
                )
                content = response.choices[0].message.content or "{}"
                parsed = json.loads(content)
                if isinstance(parsed, dict):
                    return parsed
                raise ValueError("OpenAI response was not a JSON object.")
            except Exception as exc:  # pragma: no cover
                last_error = exc
                self.logger.warning("OpenAI generation attempt %s/%s failed: %s", attempt, max_attempts, exc)
                if attempt < max_attempts:
                    _retry_sleep(base_delay, attempt, max_delay)

        if last_error:
            self.logger.error("OpenAI generation failed after retries; falling back locally: %s", last_error)
        return None

    def _build_system_prompt(self, series: SeriesConfig) -> str:
        continuity = "\n".join(f"- {rule}" for rule in series.continuity_rules)
        episode_seeds_json = json.dumps(series.episode_seeds, ensure_ascii=False, indent=2)
        return _clean_text(
            f"""
            You are a senior cinematic short-form series writer.
            Return only valid JSON and no markdown.

            SERIES_ID: {series.series_id}
            SERIES_TITLE: {series.title}
            LANGUAGE: {series.language}
            GENRE: {series.genre}

            VISUAL STYLE:
            {series.visual_style}

            VOICE STYLE:
            {series.voice_style}

            MASTER CHARACTER PROMPT:
            {series.master_character_prompt}

            NEGATIVE PROMPT:
            {series.negative_prompt}

            CONTINUITY RULES:
            {continuity}

            EPISODE SEEDS:
            {episode_seeds_json}

            Required output keys:
            {{
              "series_id": str,
              "series_title": str,
              "episode_number": int,
              "episode_title": str,
              "selected_topic": str,
              "duration_seconds": int,
              "hook": str,
              "summary": str,
              "cliffhanger": str,
              "voiceover_segments": [
                {{
                  "start_second": int,
                  "end_second": int,
                  "line": str,
                  "tone": str,
                  "pause_after": bool,
                  "emphasis": [str]
                }}
              ],
              "scenes": [
                {{
                  "scene_number": int,
                  "start_second": int,
                  "end_second": int,
                  "beat": str,
                  "image_prompt": str,
                  "video_motion_prompt": str,
                  "subtitle": str
                }}
              ],
              "ending": {{
                "cta_end_card": str,
                "pinned_comment": str,
                "caption": str
              }},
              "platform_metadata": {{
                "tiktok": {{...}},
                "instagram_reels": {{...}},
                "youtube_shorts": {{...}},
                "x": {{...}}
              }},
              "continuity_notes": [str],
              "qa_notes": [str],
              "generation": {{
                "mode": "openai",
                "model": str
              }}
            }}
            """
        )

    def _build_user_prompt(
        self,
        series: SeriesConfig,
        episode_number: int,
        history: dict[str, Any],
        topic: str | None,
    ) -> str:
        return _clean_text(
            json.dumps(
                {
                    "episode_number": episode_number,
                    "series_context": series.to_prompt_context(),
                    "history_context": history,
                    "topic_override": topic,
                    "constraints": {
                        "duration_seconds": {
                            "min": series.duration_min_seconds,
                            "max": series.duration_max_seconds,
                        },
                        "scene_count": series.scene_count,
                        "end_card_text": series.end_card_text,
                        "pinned_comment_template": series.pinned_comment_template,
                    },
                    "special_notes": [
                        "The story must read as pure cinematic mystery.",
                        "The story must never mention content creation or selling on-screen.",
                        "Use the end card only in the final 1.5 seconds.",
                        "Platform metadata must not be copy-pasted; each platform should feel native.",
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )

    def _generate_locally(
        self,
        series: SeriesConfig,
        episode_number: int,
        history: dict[str, Any],
        topic: str | None,
    ) -> dict[str, Any]:
        seed = series.first_seed_for_episode(episode_number) or {}
        previous = history.get("recent_episodes", [])
        previous_cliffhanger = previous[-1]["cliffhanger"] if previous else None

        episode_title = str(seed.get("title") or f"Episode {episode_number}")
        hook = str(seed.get("hook") or self._local_hook(series, episode_number, previous))
        cliffhanger = str(seed.get("cliffhanger") or self._local_cliffhanger(series, episode_number, previous))
        duration_seconds = self._clamp_duration(
            series.duration_min_seconds + (episode_number % 4),
            series.duration_min_seconds,
            series.duration_max_seconds,
        )

        scenes = self._build_scenes(series, episode_number, episode_title, hook, cliffhanger, previous_cliffhanger)
        voiceover_segments = self._build_voiceover_segments(series, episode_number, scenes, hook, cliffhanger)
        summary = self._build_summary(series, episode_number, episode_title, hook, cliffhanger)
        platform_metadata = self._build_platform_metadata(series, episode_number, episode_title, summary, cliffhanger)

        payload = {
            "series_id": series.series_id,
            "series_title": series.title,
            "episode_number": episode_number,
            "episode_title": episode_title,
            "selected_topic": topic or episode_title,
            "duration_seconds": duration_seconds,
            "hook": hook,
            "summary": summary,
            "cliffhanger": cliffhanger,
            "voiceover_segments": voiceover_segments,
            "scenes": scenes,
            "ending": {
                "cta_end_card": series.end_card_text,
                "pinned_comment": series.pinned_comment_template,
                "caption": self._build_caption(series, episode_title, cliffhanger),
            },
            "platform_metadata": platform_metadata,
            "continuity_notes": list(series.continuity_rules),
            "qa_notes": [
                "Keep the same character silhouette across all scenes.",
                "Keep the final 1.5 seconds reserved for the glitch end card only.",
                "Avoid revealing the face.",
                "Keep subtitles short, bold, and lower-safe-zone aligned.",
            ],
            "generation": {
                "mode": "local",
                "model": self.config.openai.json_model or self.config.openai.model,
            },
        }
        return payload

    def _normalize_payload(
        self,
        series: SeriesConfig,
        episode_number: int,
        history: dict[str, Any],
        topic: str | None,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        normalized = dict(payload)
        normalized.setdefault("series_id", series.series_id)
        normalized.setdefault("series_title", series.title)
        normalized["episode_number"] = int(normalized.get("episode_number", episode_number))
        normalized.setdefault("episode_title", payload.get("episode_title") or f"Episode {episode_number}")
        normalized.setdefault("selected_topic", topic or normalized["episode_title"])
        normalized["duration_seconds"] = self._clamp_duration(
            int(normalized.get("duration_seconds", series.duration_min_seconds)),
            series.duration_min_seconds,
            series.duration_max_seconds,
        )
        normalized["hook"] = _clean_text(str(normalized.get("hook", ""))) or self._local_hook(series, episode_number, history.get("recent_episodes", []))
        normalized["summary"] = _clean_text(str(normalized.get("summary", ""))) or self._build_summary(
            series,
            episode_number,
            normalized["episode_title"],
            normalized["hook"],
            normalized.get("cliffhanger", ""),
        )
        normalized["cliffhanger"] = _clean_text(str(normalized.get("cliffhanger", ""))) or self._local_cliffhanger(series, episode_number, history.get("recent_episodes", []))
        normalized["voiceover_segments"] = self._ensure_voiceover_segments(normalized.get("voiceover_segments"), series, episode_number, normalized)
        normalized["scenes"] = self._ensure_scenes(normalized.get("scenes"), series, episode_number, normalized)
        normalized["ending"] = self._ensure_ending(normalized.get("ending"), series, normalized)
        normalized["platform_metadata"] = self._ensure_platform_metadata(normalized.get("platform_metadata"), series, episode_number, normalized)
        normalized["continuity_notes"] = [str(item) for item in normalized.get("continuity_notes", series.continuity_rules)]
        normalized["qa_notes"] = [str(item) for item in normalized.get("qa_notes", [])]
        normalized.setdefault("generation", {})
        normalized["generation"].setdefault("mode", "local")
        normalized["generation"].setdefault("model", self.config.openai.json_model or self.config.openai.model)
        normalized["output_slug"] = f"{series.slug}-ep{episode_number:03d}"
        return normalized

    def _build_summary(self, series: SeriesConfig, episode_number: int, episode_title: str, hook: str, cliffhanger: str) -> str:
        return _clean_text(
            f"{series.title} episode {episode_number} ({episode_title}): {hook} The scene escalates into a controlled reality break and ends on the clue: {cliffhanger}"
        )

    def _build_caption(self, series: SeriesConfig, episode_title: str, cliffhanger: str) -> str:
        return _clean_text(
            f"{episode_title}. A new turn in {series.title}. {cliffhanger} {series.story_bridge_text}"
        )

    def _local_hook(self, series: SeriesConfig, episode_number: int, previous: list[dict[str, Any]]) -> str:
        if episode_number == 1:
            return "Somewhere between one second and the next... I woke up here."
        if previous:
            last_title = previous[-1].get("title", "the last door")
            return f"The next door opened where {last_title} left off."
        return f"The hallway changed the moment I touched the next door."

    def _local_cliffhanger(self, series: SeriesConfig, episode_number: int, previous: list[dict[str, Any]]) -> str:
        seed = series.first_seed_for_episode(episode_number)
        if seed and seed.get("cliffhanger"):
            return str(seed["cliffhanger"])
        if episode_number == 1:
            return "You already died here."
        return "The corridor remembered me first."

    def _clamp_duration(self, value: int, min_seconds: int, max_seconds: int) -> int:
        return max(min_seconds, min(max_seconds, value))

    def _build_scenes(
        self,
        series: SeriesConfig,
        episode_number: int,
        episode_title: str,
        hook: str,
        cliffhanger: str,
        previous_cliffhanger: str | None,
    ) -> list[dict[str, Any]]:
        scene_count = max(6, series.scene_count)
        durations = self._scene_durations(series, scene_count)
        scene_texts = self._scene_beats(series, episode_number, episode_title, hook, cliffhanger, previous_cliffhanger)

        scenes: list[dict[str, Any]] = []
        start_second = 0
        for idx in range(scene_count):
            scene_duration = durations[idx]
            end_second = start_second + scene_duration
            beat = scene_texts[idx]["beat"]
            subtitle = scene_texts[idx]["subtitle"]
            scenes.append(
                {
                    "scene_number": idx + 1,
                    "start_second": start_second,
                    "end_second": end_second,
                    "beat": beat,
                    "subtitle": subtitle,
                    "image_prompt": self._scene_image_prompt(series, episode_number, idx + 1, beat, subtitle),
                    "video_motion_prompt": self._scene_motion_prompt(series, episode_number, idx + 1, beat),
                }
            )
            start_second = end_second

        scenes[-1]["subtitle"] = cliffhanger
        scenes[-1]["beat"] = f"Cliffhanger reveal: {cliffhanger}"
        return scenes

    def _scene_durations(self, series: SeriesConfig, scene_count: int) -> list[int]:
        total = self._clamp_duration(series.duration_min_seconds + 2, series.duration_min_seconds, series.duration_max_seconds)
        base = total // scene_count
        remainder = total % scene_count
        durations = [base + (1 if idx < remainder else 0) for idx in range(scene_count)]
        for idx, value in enumerate(durations):
            durations[idx] = max(3, value)
        return durations

    def _scene_beats(
        self,
        series: SeriesConfig,
        episode_number: int,
        episode_title: str,
        hook: str,
        cliffhanger: str,
        previous_cliffhanger: str | None,
    ) -> list[dict[str, str]]:
        if episode_number == 1:
            return [
                {"beat": "A lone wanderer wakes on the corridor floor beneath flickering lights.", "subtitle": "I woke up here."},
                {"beat": "Twelve identical doors frame the hallway in a perfect symmetrical prison.", "subtitle": "No exits."},
                {"beat": "The mask and hood stay still as the corridor hum grows louder.", "subtitle": "It changes."},
                {"beat": "Door 07 is already open, leaking impossible darkness.", "subtitle": "Already open."},
                {"beat": "The corridor beyond is the same place, but burned and older.", "subtitle": "Same place."},
                {"beat": f"Condensation writes the message: {cliffhanger}", "subtitle": cliffhanger},
            ]

        return [
            {"beat": hook, "subtitle": _truncate(hook, 28)},
            {"beat": f"The corridor responds to every movement like a living system.", "subtitle": "It reacts."},
            {"beat": "A detail from the previous loop returns in a different form.", "subtitle": "Something changed."},
            {"beat": f"The next door reveals a reality that should not exist after {episode_title}.", "subtitle": "Wrong time."},
            {"beat": "The wanderer realizes the loop is recording them as much as they are recording it.", "subtitle": "It knows me."},
            {"beat": f"The episode ends on a destabilizing reveal: {cliffhanger}", "subtitle": cliffhanger},
        ]

    def _scene_image_prompt(self, series: SeriesConfig, episode_number: int, scene_number: int, beat: str, subtitle: str) -> str:
        return _clean_text(
            f"""
            Vertical 9:16 cinematic still for {series.title} episode {episode_number}, scene {scene_number}.
            {beat}
            {series.visual_style}
            {series.master_character_prompt}
            Composition: premium film still, symmetrical framing, shallow depth of field, wet reflective metal surfaces, atmospheric fog, cold blue and neon purple reflections, ominous red light accents, no comedy, no extra characters, no branding, no game-engine look.
            """
        )

    def _scene_motion_prompt(self, series: SeriesConfig, episode_number: int, scene_number: int, beat: str) -> str:
        return _clean_text(
            f"""
            Vertical 9:16 motion prompt for {series.title} episode {episode_number}, scene {scene_number}.
            Start with a still cinematic frame, then use a slow deliberate dolly or push-in.
            Keep motion restrained, eerie, and elegant.
            Let the corridor lights flicker subtly and the fog drift naturally.
            Avoid fast cuts, action energy, or flashy camera whip.
            Make the scene feel like a premium 35mm sci-fi thriller trailer shot.
            Beat focus: {beat}
            """
        )

    def _build_voiceover_segments(
        self,
        series: SeriesConfig,
        episode_number: int,
        scenes: list[dict[str, Any]],
        hook: str,
        cliffhanger: str,
    ) -> list[dict[str, Any]]:
        if episode_number == 1:
            lines = [
                ("0-3", "Somewhere between one second and the next… I woke up here.", "whisper-close", True, ["woke", "here"]),
                ("3-7", "No exits. No windows. Only doors.", "controlled tension", False, ["No exits"]),
                ("7-12", "Every time I choose one… the hallway changes.", "low dread", False, ["changes"]),
                ("12-16", "But this time… the door was already open.", "careful suspense", True, ["already open"]),
                ("16-22", "What was waiting inside… was the same place.", "quiet disbelief", False, ["same place"]),
                ("22-28", f"Then I saw the message: {cliffhanger}", "freeze-frame tension", True, ["message"]),
            ]
        else:
            lines = [
                ("0-3", hook, "whisper-close", True, ["hook"]),
                ("3-8", "The corridor doesn’t just move… it remembers.", "controlled tension", False, ["remembers"]),
                ("8-13", "Each door changes the rules by a single degree.", "measured dread", False, ["rules"]),
                ("13-18", "One detail from the last loop always survives.", "uneasy realization", False, ["last loop"]),
                ("18-24", "And every surviving detail points deeper into the system.", "deepening tension", False, ["system"]),
                ("24-30", cliffhanger, "hard stop", True, ["cliffhanger"]),
            ]

        segments: list[dict[str, Any]] = []
        for time_range, line, tone, pause_after, emphasis in lines:
            start, end = [int(part) for part in time_range.split("-")]
            segments.append(
                {
                    "start_second": start,
                    "end_second": end,
                    "line": line,
                    "tone": tone,
                    "pause_after": bool(pause_after),
                    "emphasis": list(emphasis),
                }
            )
        return segments

    def _ensure_voiceover_segments(
        self,
        value: Any,
        series: SeriesConfig,
        episode_number: int,
        payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if isinstance(value, list) and value:
            normalized: list[dict[str, Any]] = []
            for item in value:
                if isinstance(item, dict):
                    normalized.append(
                        {
                            "start_second": int(item.get("start_second", 0)),
                            "end_second": int(item.get("end_second", 0)),
                            "line": str(item.get("line", "")),
                            "tone": str(item.get("tone", "cinematic")),
                            "pause_after": bool(item.get("pause_after", False)),
                            "emphasis": [str(v) for v in item.get("emphasis", []) or []],
                        }
                    )
            if normalized:
                return normalized

        hook = str(payload.get("hook", ""))
        cliffhanger = str(payload.get("cliffhanger", ""))
        scenes = payload.get("scenes", []) or []
        return self._build_voiceover_segments(series, episode_number, scenes, hook, cliffhanger)

    def _ensure_scenes(
        self,
        value: Any,
        series: SeriesConfig,
        episode_number: int,
        payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if isinstance(value, list) and value:
            normalized: list[dict[str, Any]] = []
            for idx, item in enumerate(value, start=1):
                if isinstance(item, dict):
                    normalized.append(
                        {
                            "scene_number": int(item.get("scene_number", idx)),
                            "start_second": int(item.get("start_second", 0)),
                            "end_second": int(item.get("end_second", 0)),
                            "beat": str(item.get("beat", "")),
                            "subtitle": str(item.get("subtitle", "")),
                            "image_prompt": str(item.get("image_prompt", "")),
                            "video_motion_prompt": str(item.get("video_motion_prompt", "")),
                        }
                    )
            if normalized:
                return normalized

        hook = str(payload.get("hook", ""))
        cliffhanger = str(payload.get("cliffhanger", ""))
        return self._build_scenes(series, episode_number, str(payload.get("episode_title", "")), hook, cliffhanger, None)

    def _ensure_ending(self, value: Any, series: SeriesConfig, payload: dict[str, Any]) -> dict[str, Any]:
        if isinstance(value, dict) and value:
            return {
                "cta_end_card": str(value.get("cta_end_card", series.end_card_text)),
                "pinned_comment": str(value.get("pinned_comment", series.pinned_comment_template)),
                "caption": str(value.get("caption", self._build_caption(series, str(payload.get("episode_title", "")), str(payload.get("cliffhanger", ""))))),
            }
        return {
            "cta_end_card": series.end_card_text,
            "pinned_comment": series.pinned_comment_template,
            "caption": self._build_caption(series, str(payload.get("episode_title", "")), str(payload.get("cliffhanger", ""))),
        }

    def _ensure_platform_metadata(
        self,
        value: Any,
        series: SeriesConfig,
        episode_number: int,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        if isinstance(value, dict) and value:
            return value
        title = str(payload.get("episode_title", f"Episode {episode_number}"))
        summary = str(payload.get("summary", ""))
        cliffhanger = str(payload.get("cliffhanger", ""))
        return self._build_platform_metadata(series, episode_number, title, summary, cliffhanger)

    def _build_platform_metadata(
        self,
        series: SeriesConfig,
        episode_number: int,
        episode_title: str,
        summary: str,
        cliffhanger: str,
    ) -> dict[str, Any]:
        tiktok_caption = _clean_text(f"{episode_title}. {cliffhanger} #TheLoopRoom #AIcinema #ScifiMystery")
        instagram_caption = _clean_text(
            f"{episode_title}\n\nA corridor. Twelve doors. One impossible message.\n\n{series.story_bridge_text}"
        )
        youtube_description = _clean_text(
            f"{episode_title} | {series.title}\n\n{summary}\n\n{series.end_card_text}"
        )
        x_post = _clean_text(f"{episode_title}: {cliffhanger} {series.story_bridge_text}")

        return {
            "tiktok": {
                "title": _truncate(f"{series.title} — {episode_title}", 80),
                "caption": tiktok_caption,
                "hashtags": ["#TheLoopRoom", "#AICinema", "#SciFiMystery", "#ShortFilm", "#VerticalStory"],
                "pinned_comment": series.pinned_comment_template,
            },
            "instagram_reels": {
                "caption": instagram_caption,
                "hashtags": ["#TheLoopRoom", "#CinematicMystery", "#AIFilm", "#DarkSciFi", "#Reels"],
                "pinned_comment": series.pinned_comment_template,
            },
            "youtube_shorts": {
                "title": _truncate(f"{series.title} | {episode_title}", 95),
                "description": youtube_description,
                "hashtags": ["#Shorts", "#TheLoopRoom", "#SciFi", "#Mystery", "#AI"],
                "pinned_comment": series.pinned_comment_template,
            },
            "x": {
                "post": x_post,
                "hashtags": ["#TheLoopRoom", "#AIFilm", "#SciFiMystery"],
            },
        }


def generate_episode(
    config: PipelineConfig,
    state_manager: StateManager | None = None,
    series_id: str | None = None,
    topic: str | None = None,
    persist: bool = True,
    prefer_remote: bool = True,
) -> dict[str, Any]:
    engine = ScriptEngine(config=config, state_manager=state_manager)
    return engine.generate_episode(series_id=series_id, topic=topic, persist=persist, prefer_remote=prefer_remote)
