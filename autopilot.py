from __future__ import annotations

import argparse
import json
from pathlib import Path

from core.config import load_config
from core.pipeline import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Ilkay AI Dizi content autopilot")
    parser.add_argument("--config", default="config.yaml", help="Path to config.yaml (optional)")
    parser.add_argument("--topic", default=None, help="Optional topic override")
    parser.add_argument("--output-json", action="store_true", help="Print JSON summary")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    config_path = Path(args.config)
    config = load_config(config_path if config_path.exists() else None)
    result = run_pipeline(config=config, topic=args.topic)

    if args.output_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Selected topic: {result['selected_topic']}")
        print(f"Video output: {result['output_path']}")
        print("Last run summary saved to outputs/last_run.json")


if __name__ == "__main__":
    main()
