#!/usr/bin/env python3
"""Run the full artifact-first smoke pipeline against a real project path."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run scan/resume/verify against a real project path.")
    parser.add_argument("--project-root", required=True, help="Absolute path to the real project to scan.")
    parser.add_argument(
        "--settings",
        default="configs/settings.example.yaml",
        help="Settings file passed to code_scan_agent.cli.",
    )
    parser.add_argument(
        "--categories",
        nargs="+",
        default=["authorization"],
        help="Requested scanner categories.",
    )
    parser.add_argument(
        "--scan-id",
        required=True,
        help="Stable scan id used for the smoke run.",
    )
    parser.add_argument(
        "--task-limit",
        type=int,
        help="Optional canary limit that only scans the first N planned tasks.",
    )
    parser.add_argument("--skip-resume", action="store_true", help="Skip the resume command.")
    parser.add_argument("--skip-verify", action="store_true", help="Skip the verify command.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo_root = Path(__file__).resolve().parents[1]
    settings_path = Path(args.settings)
    if not settings_path.is_absolute():
        settings_path = repo_root / settings_path

    commands = [
        [
            sys.executable,
            "-m",
            "code_scan_agent.cli",
            "--settings",
            str(settings_path),
            "scan",
            "--project-root",
            str(Path(args.project_root).expanduser().resolve()),
            "--categories",
            *args.categories,
            "--scan-id",
            args.scan_id,
        ]
    ]
    if args.task_limit is not None:
        commands[0].extend(["--task-limit", str(args.task_limit)])
    if not args.skip_resume:
        commands.append(
            [
                sys.executable,
                "-m",
                "code_scan_agent.cli",
                "--settings",
                str(settings_path),
                "resume",
                "--scan-id",
                args.scan_id,
            ]
        )
    if not args.skip_verify:
        commands.append(
            [
                sys.executable,
                "-m",
                "code_scan_agent.cli",
                "--settings",
                str(settings_path),
                "verify",
                "--scan-id",
                args.scan_id,
            ]
        )

    last_payload: dict[str, object] | None = None
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH", "").strip()
    pythonpath_entries = [str(repo_root / "src")]
    if existing_pythonpath:
        pythonpath_entries.append(existing_pythonpath)
    env["PYTHONPATH"] = os.pathsep.join(pythonpath_entries)

    for command in commands:
        try:
            completed = subprocess.run(
                command,
                cwd=repo_root,
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
        except subprocess.CalledProcessError as exc:
            if exc.stdout:
                print(exc.stdout, end="", file=sys.stderr)
            if exc.stderr:
                print(exc.stderr, end="", file=sys.stderr)
            return exc.returncode or 1
        last_payload = json.loads(completed.stdout)
        print(json.dumps(last_payload, ensure_ascii=False, indent=2))

    return 0 if last_payload is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
