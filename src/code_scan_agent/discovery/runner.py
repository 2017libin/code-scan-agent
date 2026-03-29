"""Execution wrapper for interface-discovery scripts."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from code_scan_agent.config import RepositoryLayout
from code_scan_agent.models import InterfaceRecord


class DiscoveryRunError(RuntimeError):
    """Raised when the discovery script cannot be executed successfully."""


@dataclass(slots=True)
class DiscoveryRunner:
    """Execute a discovery script and normalise its interface output."""

    layout: RepositoryLayout
    command_timeout_seconds: int = 120

    def run(
        self,
        script_path: str | Path,
        project_root: str | Path,
        scan_dir: str | Path,
    ) -> list[InterfaceRecord]:
        resolved_script_path = Path(script_path).expanduser().resolve()
        resolved_project_root = Path(project_root).expanduser().resolve()
        resolved_scan_dir = Path(scan_dir).expanduser().resolve()
        raw_output_path = resolved_scan_dir / "interfaces.raw.json"
        log_path = resolved_scan_dir / "logs" / "discovery.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)

        command = [
            sys.executable,
            str(resolved_script_path),
            "--project-root",
            str(resolved_project_root),
            "--interfaces",
            str(raw_output_path),
        ]
        try:
            completed = subprocess.run(
                command,
                cwd=self.layout.root_dir,
                capture_output=True,
                text=True,
                timeout=self.command_timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise DiscoveryRunError(f"discovery script timed out after {self.command_timeout_seconds}s") from exc

        log_path.write_text(
            "\n".join(
                [
                    f"command: {' '.join(command)}",
                    f"returncode: {completed.returncode}",
                    "",
                    "stdout:",
                    completed.stdout.strip(),
                    "",
                    "stderr:",
                    completed.stderr.strip(),
                    "",
                ]
            ),
            encoding="utf-8",
        )

        if completed.returncode != 0:
            raise DiscoveryRunError(
                f"discovery script exited with status {completed.returncode}: {completed.stderr.strip() or completed.stdout.strip()}"
            )

        payload = self._load_output(raw_output_path, completed.stdout)
        if not isinstance(payload, list):
            raise DiscoveryRunError("discovery output must be a JSON list")

        interfaces = [InterfaceRecord.from_dict(item) for item in payload]
        return _deduplicate_interfaces(interfaces)

    @staticmethod
    def _load_output(raw_output_path: Path, stdout: str) -> object:
        if raw_output_path.exists():
            return json.loads(raw_output_path.read_text(encoding="utf-8"))
        stripped = stdout.strip()
        if not stripped:
            raise DiscoveryRunError("discovery script produced no output")
        return json.loads(stripped)


def _deduplicate_interfaces(interfaces: list[InterfaceRecord]) -> list[InterfaceRecord]:
    ordered: list[InterfaceRecord] = []
    seen: set[tuple[str, str, str, int]] = set()
    for interface in sorted(
        interfaces,
        key=lambda item: (item.file_path, item.line, item.method, item.path),
    ):
        key = (interface.method, interface.path, interface.file_path, interface.line)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(interface)
    return ordered
