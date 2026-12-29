from __future__ import annotations

from pathlib import Path

import pytest

from core.config import load_config
from core.pipeline import run_pipeline


@pytest.mark.smoke
def test_dry_run_pipeline_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUBLISH_MODE", "dry_run")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("UNIFIED_SOCIAL_API_URL", "")
    monkeypatch.setenv("UNIFIED_SOCIAL_API_KEY", "")

    config = load_config()
    config.runtime.repo_root = tmp_path
    config.app.output_dir = tmp_path / "outputs"
    config.app.data_dir = tmp_path / "data"
    config.app.assets_dir = tmp_path / "assets"
    config.runtime.state_db_path = tmp_path / "data" / "series.db"
    config.runtime.config_path = tmp_path / "config" / "series.yaml"
    config.app.output_dir.mkdir(parents=True, exist_ok=True)
    config.app.data_dir.mkdir(parents=True, exist_ok=True)
    config.app.assets_dir.mkdir(parents=True, exist_ok=True)

    result = run_pipeline(
        config=config,
        series_id="THE_LOOP_ROOM",
        topic="Smoke test loop mystery",
        dry_run=True,
        prefer_remote=False,
        generate_brief=False,
        schedule_only=False,
        output_json=False,
    )

    episode_dir = Path(result["episode_dir"])
    brief_path = Path(result["brief_path"])
    package_dir = episode_dir / "dry_run_package"

    assert episode_dir.exists()
    assert brief_path.exists()
    assert (episode_dir / "daily_brief.json").exists()
    assert (episode_dir / "schedule.json").exists()
    assert (episode_dir / "run_manifest.json").exists()
    assert package_dir.exists()
    assert (package_dir / "manifest.json").exists()
    assert (package_dir / "daily_brief.json").exists()
    assert (package_dir / "episode_payload.json").exists()
    assert (package_dir / "schedule_summary.json").exists()

    schedule_summary = result["schedule_summary"]
    publish_report = result["publish_report"]

    assert len(schedule_summary["queue_items"]) == 16
    assert publish_report["mode"] == "dry_run"
    assert publish_report["published"] is False
    assert len(publish_report["queue_items"]) == 16
    assert result["performance_summary"]["recorded"] is True
