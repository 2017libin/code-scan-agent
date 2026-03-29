#!/usr/bin/env python3
"""Standalone discovery script backed by the package source inspector."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[1]
SRC_ROOT = REPO_ROOT / "src"
if SRC_ROOT.exists():
    sys.path.insert(0, str(SRC_ROOT))

from code_scan_agent.discovery.source_inspector import discover_interfaces


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Discover HTTP interfaces from Python source files.")
    parser.add_argument("--project-root", required=True, help="Path to the repository being scanned.")
    parser.add_argument(
        "--interfaces",
        "--output",
        dest="interfaces_path",
        required=True,
        help="Path to the JSON file that will receive the interface list.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    project_root = Path(args.project_root).expanduser().resolve()
    interfaces_path = Path(args.interfaces_path).expanduser().resolve()

    payload = [interface.as_dict() for interface in discover_interfaces(project_root)]
    interfaces_path.parent.mkdir(parents=True, exist_ok=True)
    interfaces_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
