from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from core.config import load_config
from core.pipeline import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="AI Series Factory autopilot")
    parser.add_argument("--config", default="config/series.yaml", help="Path to config YAML")
    parser.add_argument("--series", default=None, help="Series ID override")
    parser.add_argument("--topic", default=None, help="Optional topic override")
    parser.add_argument("--dry-run", action="store_true", help="Force dry-run packaging and local outputs")
    parser.add_argument("--generate-brief", action="store_true", help="Generate the daily content brief only")
    parser.add_argument("--schedule-only", action="store_true", help="Update queue/schedule without publishing")
    parser.add_argument("--output-json", action="store_true", help="Print JSON summary")
    return parser


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(name)s | %(message)s")

    parser = build_parser()
    args = parser.parse_args()

    config_path = Path(args.config)
    config = load_config(config_path if config_path.exists() else None)

    dry_run = bool(args.dry_run) or config.app.publish_mode != "live"
    result = run_pipeline(
        config=config,
        series_id=args.series,
        topic=args.topic,
        dry_run=dry_run,
        prefer_remote=bool(config.openai.api_key),
        generate_brief=bool(args.generate_brief),
        schedule_only=bool(args.schedule_only),
        output_json=args.output_json,
    )

    if args.output_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Series: {result['series_id']}")
        print(f"Episode: {result['episode_number']} — {result['episode_title']}")
        print(f"Video: {result.get('video_path', 'n/a')}")
        print(f"Package: {result.get('publish_report', {}).get('package', {}).get('package_dir', 'n/a')}")
        print(f"Brief: {result.get('brief_path', 'n/a')}")
        print(f"Dry run: {result['dry_run']}")


if __name__ == "__main__":
    main()
