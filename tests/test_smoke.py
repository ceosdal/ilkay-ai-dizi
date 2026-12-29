from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from core.config import load_config
from core.pipeline import run_pipeline


@pytest.mark.smoke
def test_dry_run_pipeline_smoke(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg is not installed on this machine; smoke test requires FFmpeg.")

    monkeypatch.setenv("PUBLISH_MODE", "dry_run")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "")
    monkeypatch.setenv("TTS_PROVIDER_BACKEND", "edge")
    monkeypatch.setenv("VIDEO_PROVIDER_BACKEND", "ffmpeg")
    monkeypatch.setenv("IMAGE_PROVIDER_BACKEND", "offline")

    config = load_config()
    config.app.data_dir = tmp_path / "data"
    config.app.output_dir = tmp_path / "outputs"
    config.app.assets_dir = tmp_path / "assets"
    config.runtime.state_db_path = tmp_path / "data" / "series.db"
    config.runtime.config_path = tmp_path / "config" / "series.yaml"
    config.runtime.repo_root = tmp_path
    config.app.data_dir.mkdir(parents=True, exist_ok=True)
    config.app.output_dir.mkdir(parents=True, exist_ok=True)
    config.app.assets_dir.mkdir(parents=True, exist_ok=True)

    result = run_pipeline(
        config=config,
        series_id="THE_LOOP_ROOM",
        topic="Smoke test loop mystery",
        dry_run=True,
        prefer_remote=False,
        output_json=False,
    )

    video_path = Path(result["video_path"])
    assert video_path.exists()
    assert video_path.stat().st_size > 0

    carousel_paths = [Path(p) for p in result["carousel_paths"]]
    assert len(carousel_paths) == 6
    for path in carousel_paths:
        assert path.exists()
        assert path.stat().st_size > 0

    qa_report = result["qa_report"]
    assert qa_report["video_ok"] is True
    assert qa_report["carousel_ok"] is True

    publish_report = result["publish_report"]
    assert publish_report["mode"] == "dry_run"
    assert publish_report["published"] is False
    assert "package" in publish_report
