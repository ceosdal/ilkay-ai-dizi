from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
from typing import Any, Mapping

import yaml


DEFAULT_SERIES_YAML = """
app:
  project_name: "AI Series Factory"
  default_series_id: "THE_LOOP_ROOM"
  data_dir: "data"
  output_dir: "outputs"
  assets_dir: "assets"
  publish_mode: "dry_run"
  episode_duration_seconds:
    min: 28
    max: 38
  target_video:
    width: 1080
    height: 1920
    fps: 30
  retry_policy:
    max_attempts: 5
    base_delay_seconds: 1.25
    max_delay_seconds: 12.0

openai:
  model: "gpt-4.1-mini"
  json_model: "gpt-4.1-mini"
  timeout_seconds: 90
  max_retries: 5

series:
  THE_LOOP_ROOM:
    series_id: "THE_LOOP_ROOM"
    title: "The Loop Room"
    slug: "the-loop-room"
    genre: "Dark Sci-Fi Mystery / Thriller"
    language: "en"
    audience: "Global faceless short-form viewers who love cinematic mystery and high-retention storytelling"
    duration_seconds:
      min: 28
      max: 38
    scene_count: 6
    visual_style: "Photorealistic 35mm anamorphic cinema, A24 sci-fi thriller aesthetic, dark moody cinematography, cold blue and neon purple accents, wet reflective surfaces, drifting dust, subtle atmospheric fog, ominous red emergency lights, claustrophobic symmetry"
    voice_style: "Deep, restrained, calm, cinematic, close-mic, emotionally contained, slightly exhausted"
    end_card_text: "This entire universe was built with AI — Blueprint in bio."
    pinned_comment_template: "The full AI blueprint behind this universe — character consistency, scene prompts, motion logic, and editing structure — is in the bio."
    story_bridge_text: "Blueprint in bio."
    hook_style: "A single visual paradox in the first 1.5 seconds that instantly interrupts scrolling."
    cliffhanger_style: "Cut at the exact peak of tension and end on a reveal, implication, or impossible message."
    continuity_rules:
      - "Keep the same face, same coat, same silhouette, same color palette, and same camera language in every scene."
      - "Never reveal the character’s full face."
      - "Maintain the same corridor universe, but allow each episode to change reality, time, or memory in a controlled way."
      - "Every episode must end on a cliffhanger that changes the viewer’s understanding of the loop."
      - "The story must feel like pure cinematic mystery, never like marketing."
    master_character_prompt: |
      A mysterious lone wanderer trapped inside an ever-resetting sci-fi corridor labyrinth, wearing a weathered long black coat with subtle metallic texture, layered tactical clothing, matte gloves, and heavy boots, no visible logos, no flashy accessories. Their face is partially hidden by a matte black minimalist smooth mask under a deep dark hood, with only one eye occasionally visible through fractured neon reflections. The character must feel timeless, gender-ambiguous, emotionally restrained, and slightly exhausted, as if they have been surviving the same impossible loop for years. Cinematic dark sci-fi mystery, photorealistic 35mm anamorphic cinema, A24 sci-fi thriller aesthetic, dark moody cinematography, high contrast lighting, deep shadows, cold blue and neon purple accents, wet reflective surfaces, drifting dust, subtle atmospheric fog, ominous red emergency lights, claustrophobic architecture, precise symmetry, slow tension-heavy body language. The same face, same coat, same silhouette, same color palette, same camera language in every scene. Hyper-detailed, premium, haunting, elegant, believable, emotionally silent, designed for vertical short-form cinematic storytelling.
    negative_prompt: |
      cartoonish, comedic, colorful casual outfit, smiling, clean modern city, visible branding, extra characters, different clothes, different face, inconsistent hair, fantasy armor, weapons overload, horror gore, silly expressions, low-detail, low-budget look, overexposed lighting, random neon clutter, social media creator vibe, studio interview vibe, game engine look, Unreal style
    episode_seeds:
      - episode_number: 1
        title: "The First Door"
        hook: "Somewhere between one second and the next... I woke up here."
        cliffhanger: "You already died here."
      - episode_number: 2
        title: "The Wrong Time"
        hook: "The next door opened into a version of the hallway that should not exist."
        cliffhanger: "A version of me was already waiting."
      - episode_number: 3
        title: "The Room That Remembers"
        hook: "The room changed every time I remembered something."
        cliffhanger: "It remembered something that was never mine."
      - episode_number: 4
        title: "The Door Behind the Door"
        hook: "There was a door where there should have been a wall."
        cliffhanger: "The system was watching me sleep."
      - episode_number: 5
        title: "Exit Condition"
        hook: "The final door opened into another corridor."
        cliffhanger: "This was never a prison. It was a test."
"""


@dataclass(slots=True)
class RetryPolicyConfig:
    max_attempts: int = 5
    base_delay_seconds: float = 1.25
    max_delay_seconds: float = 12.0


@dataclass(slots=True)
class TargetVideoConfig:
    width: int = 1080
    height: int = 1920
    fps: int = 30


@dataclass(slots=True)
class OpenAIConfig:
    model: str = "gpt-4.1-mini"
    json_model: str = "gpt-4.1-mini"
    api_key: str | None = None
    timeout_seconds: int = 90
    max_retries: int = 5


@dataclass(slots=True)
class AppConfig:
    project_name: str = "AI Series Factory"
    default_series_id: str = "THE_LOOP_ROOM"
    data_dir: Path = Path("data")
    output_dir: Path = Path("outputs")
    assets_dir: Path = Path("assets")
    publish_mode: str = "dry_run"
    target_video: TargetVideoConfig = field(default_factory=TargetVideoConfig)
    episode_duration_min_seconds: int = 28
    episode_duration_max_seconds: int = 38
    retry_policy: RetryPolicyConfig = field(default_factory=RetryPolicyConfig)


@dataclass(slots=True)
class SeriesConfig:
    series_id: str
    title: str
    slug: str
    genre: str
    language: str
    audience: str
    duration_min_seconds: int
    duration_max_seconds: int
    scene_count: int
    visual_style: str
    voice_style: str
    end_card_text: str
    pinned_comment_template: str
    story_bridge_text: str
    hook_style: str
    cliffhanger_style: str
    continuity_rules: list[str]
    master_character_prompt: str
    negative_prompt: str
    episode_seeds: list[dict[str, Any]]

    def to_prompt_context(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "title": self.title,
            "slug": self.slug,
            "genre": self.genre,
            "language": self.language,
            "audience": self.audience,
            "duration_min_seconds": self.duration_min_seconds,
            "duration_max_seconds": self.duration_max_seconds,
            "scene_count": self.scene_count,
            "visual_style": self.visual_style,
            "voice_style": self.voice_style,
            "end_card_text": self.end_card_text,
            "pinned_comment_template": self.pinned_comment_template,
            "story_bridge_text": self.story_bridge_text,
            "hook_style": self.hook_style,
            "cliffhanger_style": self.cliffhanger_style,
            "continuity_rules": list(self.continuity_rules),
            "master_character_prompt": self.master_character_prompt,
            "negative_prompt": self.negative_prompt,
            "episode_seeds": list(self.episode_seeds),
        }

    def first_seed_for_episode(self, episode_number: int) -> dict[str, Any] | None:
        for seed in self.episode_seeds:
            if int(seed.get("episode_number", 0)) == int(episode_number):
                return dict(seed)
        return None


@dataclass(slots=True)
class RuntimeConfig:
    repo_root: Path
    config_path: Path
    state_db_path: Path
    dotenv_path: Path | None = None


@dataclass(slots=True)
class PipelineConfig:
    app: AppConfig
    openai: OpenAIConfig
    runtime: RuntimeConfig
    series: dict[str, SeriesConfig]

    def series_ids(self) -> list[str]:
        return list(self.series.keys())

    def get_series(self, series_id: str | None = None) -> SeriesConfig:
        sid = series_id or self.app.default_series_id
        if sid not in self.series:
            available = ", ".join(sorted(self.series.keys()))
            raise KeyError(f"Unknown series_id={sid!r}. Available series: {available}")
        return self.series[sid]

    def as_dict(self) -> dict[str, Any]:
        return {
            "app": {
                "project_name": self.app.project_name,
                "default_series_id": self.app.default_series_id,
                "data_dir": str(self.app.data_dir),
                "output_dir": str(self.app.output_dir),
                "assets_dir": str(self.app.assets_dir),
                "publish_mode": self.app.publish_mode,
                "episode_duration_min_seconds": self.app.episode_duration_min_seconds,
                "episode_duration_max_seconds": self.app.episode_duration_max_seconds,
                "target_video": asdict(self.app.target_video),
                "retry_policy": asdict(self.app.retry_policy),
            },
            "openai": {
                "model": self.openai.model,
                "json_model": self.openai.json_model,
                "timeout_seconds": self.openai.timeout_seconds,
                "max_retries": self.openai.max_retries,
                "api_key_set": bool(self.openai.api_key),
            },
            "runtime": {
                "repo_root": str(self.runtime.repo_root),
                "config_path": str(self.runtime.config_path),
                "state_db_path": str(self.runtime.state_db_path),
                "dotenv_path": str(self.runtime.dotenv_path) if self.runtime.dotenv_path else None,
            },
            "series": {sid: series.to_prompt_context() for sid, series in self.series.items()},
        }


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _parse_scalar(value: str) -> str:
    raw = value.strip()
    if not raw:
        return ""
    if (raw.startswith('"') and raw.endswith('"')) or (raw.startswith("'") and raw.endswith("'")):
        return raw[1:-1]
    return raw


def _load_dotenv_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if not key:
            continue
        data[key] = _parse_scalar(value)
    return data


def _apply_env_file(path: Path) -> None:
    env_values = _load_dotenv_file(path)
    for key, value in env_values.items():
        os.environ.setdefault(key, value)


def _coerce_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _coerce_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _ensure_dir(path_value: str | Path, base: Path) -> Path:
    candidate = Path(path_value)
    if not candidate.is_absolute():
        candidate = base / candidate
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


def _load_yaml_document(config_path: Path | None) -> dict[str, Any]:
    if config_path and config_path.exists():
        raw = config_path.read_text(encoding="utf-8")
        parsed = yaml.safe_load(raw) or {}
        if not isinstance(parsed, dict):
            raise ValueError(f"Config file {config_path} must contain a YAML mapping at the top level.")
        return parsed
    parsed = yaml.safe_load(DEFAULT_SERIES_YAML)
    if not isinstance(parsed, dict):
        raise RuntimeError("Embedded default config could not be parsed.")
    return parsed


def _series_from_mapping(series_id: str, payload: Mapping[str, Any]) -> SeriesConfig:
    duration = payload.get("duration_seconds") or {}
    min_seconds = _coerce_int(duration.get("min", 28), 28)
    max_seconds = _coerce_int(duration.get("max", 38), 38)

    return SeriesConfig(
        series_id=str(payload.get("series_id", series_id)),
        title=str(payload.get("title", series_id)),
        slug=str(payload.get("slug", series_id.lower())),
        genre=str(payload.get("genre", "Sci-Fi")),
        language=str(payload.get("language", "en")),
        audience=str(payload.get("audience", "")),
        duration_min_seconds=min_seconds,
        duration_max_seconds=max_seconds,
        scene_count=_coerce_int(payload.get("scene_count", 6), 6),
        visual_style=str(payload.get("visual_style", "")),
        voice_style=str(payload.get("voice_style", "")),
        end_card_text=str(payload.get("end_card_text", "")),
        pinned_comment_template=str(payload.get("pinned_comment_template", "")),
        story_bridge_text=str(payload.get("story_bridge_text", "")),
        hook_style=str(payload.get("hook_style", "")),
        cliffhanger_style=str(payload.get("cliffhanger_style", "")),
        continuity_rules=[str(item) for item in payload.get("continuity_rules", []) or []],
        master_character_prompt=str(payload.get("master_character_prompt", "")),
        negative_prompt=str(payload.get("negative_prompt", "")),
        episode_seeds=[dict(item) for item in payload.get("episode_seeds", []) or []],
    )


def load_config(config_path: Path | str | None = None) -> PipelineConfig:
    repo_root = _repo_root()
    dot_env_candidates = [repo_root / ".env", repo_root / ".env.local"]
    for env_path in dot_env_candidates:
        if env_path.exists():
            _apply_env_file(env_path)

    resolved_config_path = Path(config_path) if config_path else repo_root / "config" / "series.yaml"
    if not resolved_config_path.exists():
        resolved_config_path = repo_root / "config" / "series.yaml"

    parsed = _load_yaml_document(resolved_config_path if resolved_config_path.exists() else None)

    app_raw = parsed.get("app", {}) or {}
    openai_raw = parsed.get("openai", {}) or {}
    series_raw = parsed.get("series", {}) or {}

    app = AppConfig(
        project_name=str(app_raw.get("project_name", "AI Series Factory")),
        default_series_id=str(app_raw.get("default_series_id", "THE_LOOP_ROOM")),
        data_dir=_ensure_dir(app_raw.get("data_dir", "data"), repo_root),
        output_dir=_ensure_dir(app_raw.get("output_dir", "outputs"), repo_root),
        assets_dir=_ensure_dir(app_raw.get("assets_dir", "assets"), repo_root),
        publish_mode=str(os.getenv("PUBLISH_MODE", app_raw.get("publish_mode", "dry_run"))).strip().lower(),
        target_video=TargetVideoConfig(
            width=_coerce_int((app_raw.get("target_video") or {}).get("width", os.getenv("TARGET_WIDTH", 1080)), 1080),
            height=_coerce_int((app_raw.get("target_video") or {}).get("height", os.getenv("TARGET_HEIGHT", 1920)), 1920),
            fps=_coerce_int((app_raw.get("target_video") or {}).get("fps", os.getenv("TARGET_FPS", 30)), 30),
        ),
        episode_duration_min_seconds=_coerce_int(
            (app_raw.get("episode_duration_seconds") or {}).get("min", os.getenv("MIN_EPISODE_SECONDS", 28)),
            28,
        ),
        episode_duration_max_seconds=_coerce_int(
            (app_raw.get("episode_duration_seconds") or {}).get("max", os.getenv("MAX_EPISODE_SECONDS", 38)),
            38,
        ),
        retry_policy=RetryPolicyConfig(
            max_attempts=_coerce_int((app_raw.get("retry_policy") or {}).get("max_attempts", os.getenv("RETRY_MAX_ATTEMPTS", 5)), 5),
            base_delay_seconds=_coerce_float(
                (app_raw.get("retry_policy") or {}).get("base_delay_seconds", os.getenv("RETRY_BASE_DELAY_SECONDS", 1.25)),
                1.25,
            ),
            max_delay_seconds=_coerce_float(
                (app_raw.get("retry_policy") or {}).get("max_delay_seconds", os.getenv("RETRY_MAX_DELAY_SECONDS", 12.0)),
                12.0,
            ),
        ),
    )

    openai = OpenAIConfig(
        model=str(os.getenv("OPENAI_MODEL", openai_raw.get("model", "gpt-4.1-mini"))),
        json_model=str(os.getenv("OPENAI_JSON_MODEL", openai_raw.get("json_model", openai_raw.get("model", "gpt-4.1-mini")))),
        api_key=os.getenv("OPENAI_API_KEY") or None,
        timeout_seconds=_coerce_int(os.getenv("OPENAI_TIMEOUT_SECONDS", openai_raw.get("timeout_seconds", 90)), 90),
        max_retries=_coerce_int(os.getenv("OPENAI_MAX_RETRIES", openai_raw.get("max_retries", 5)), 5),
    )

    series: dict[str, SeriesConfig] = {}
    for series_id, payload in series_raw.items():
        if not isinstance(payload, Mapping):
            raise ValueError(f"Series entry {series_id!r} must be a mapping.")
        series_obj = _series_from_mapping(series_id, payload)
        series[series_obj.series_id] = series_obj

    if not series:
        raise ValueError("No series definitions were loaded from the configuration.")

    if app.default_series_id not in series:
        first_series_id = next(iter(series.keys()))
        app.default_series_id = first_series_id

    runtime = RuntimeConfig(
        repo_root=repo_root,
        config_path=resolved_config_path,
        state_db_path=Path(os.getenv("SERIES_DB_PATH", str(app.data_dir / "series.db"))),
        dotenv_path=next((p for p in dot_env_candidates if p.exists()), None),
    )
    if not runtime.state_db_path.is_absolute():
        runtime.state_db_path = repo_root / runtime.state_db_path
    runtime.state_db_path.parent.mkdir(parents=True, exist_ok=True)

    return PipelineConfig(app=app, openai=openai, runtime=runtime, series=series)


def config_to_json(config: PipelineConfig) -> str:
    return json.dumps(config.as_dict(), ensure_ascii=False, indent=2)
