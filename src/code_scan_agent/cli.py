"""CLI entry point for the code-scan scaffold."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Iterable

from .app import App
from .config import SettingsError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="code-scan",
        description="Artifact-first scaffold for the code-scan v1 pipeline.",
    )
    parser.add_argument(
        "--settings",
        type=Path,
        help="Optional path to a settings YAML file. Defaults to configs/settings.yaml or configs/settings.example.yaml.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser("scan", help="Create a scan workspace and bootstrap the pipeline.")
    scan_parser.add_argument("--project-root", required=True, help="Path to the project that will be scanned.")
    scan_parser.add_argument(
        "--categories",
        action="append",
        default=None,
        help="Comma-separated scan categories. May be passed multiple times.",
    )
    scan_parser.add_argument("--scan-id", help="Optional explicit scan id.")
    scan_parser.add_argument(
        "--task-limit",
        type=int,
        help="Optional canary limit that only scans the first N planned tasks.",
    )

    resume_parser = subparsers.add_parser("resume", help="Resume an existing scan id.")
    resume_parser.add_argument("--scan-id", required=True, help="Existing scan id to resume.")

    verify_parser = subparsers.add_parser("verify", help="Re-run verification for an existing scan id.")
    verify_parser.add_argument("--scan-id", required=True, help="Existing scan id to verify.")

    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def normalise_categories(values: Iterable[str] | None) -> list[str]:
    categories: list[str] = []
    seen: set[str] = set()
    for raw_value in values or []:
        for token in str(raw_value).split(","):
            item = token.strip()
            if item and item not in seen:
                seen.add(item)
                categories.append(item)
    return categories


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        app = App.from_settings_path(settings_path=args.settings)
        if args.command == "scan":
            categories = normalise_categories(args.categories)
            if not categories:
                categories = list(app.settings.scan.default_categories)
            if not categories:
                raise SettingsError("scan categories must not be empty")
            result = app.scan(
                project_root=args.project_root,
                categories=categories,
                scan_id=args.scan_id,
                task_limit=args.task_limit,
            )
        elif args.command == "resume":
            result = app.resume(scan_id=args.scan_id)
        else:
            result = app.verify(scan_id=args.scan_id)
    except SettingsError as exc:
        parser.exit(status=2, message=f"configuration error: {exc}\n")

    print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    return 0 if result.status != "missing" else 1


if __name__ == "__main__":
    raise SystemExit(main())
