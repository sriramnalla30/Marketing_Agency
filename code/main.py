"""Entry point of the campaign agent. The planner arrives in a later build step."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from campaign_agent import config  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    config.utf8_console()
    parser = argparse.ArgumentParser(description="Campaign allocation agent")
    config.add_path_args(parser)
    args = parser.parse_args(argv)
    paths = config.resolve_paths(args.dataset_dir, args.output, args.runs_dir)
    config.require_dataset(paths.dataset_dir)

    print(f"dataset: {paths.dataset_dir}")
    print(f"output:  {paths.output}")
    print(f"runs:    {paths.runs_dir}")
    print("not implemented yet: the planner is built in a later step.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
