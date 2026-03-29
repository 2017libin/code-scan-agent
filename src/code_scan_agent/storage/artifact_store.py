"""Helpers for writing scan artifacts into the fixed run directory layout."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from code_scan_agent.models import ArtifactModel, serialize_artifact

from .jsonl_writer import JsonlWriter


@dataclass(slots=True)
class ArtifactStore:
    """Persist JSON and JSONL artifacts under ``artifacts/runs/<scan_id>``."""

    runs_dir: Path

    def create_run_dir(self, scan_id: str) -> Path:
        scan_dir = self.runs_dir / scan_id
        scan_dir.mkdir(parents=True, exist_ok=True)
        for child in ("agent_runs", "logs"):
            (scan_dir / child).mkdir(parents=True, exist_ok=True)
        return scan_dir

    def get_run_dir(self, scan_id: str) -> Path:
        return self.runs_dir / scan_id

    def write_json(self, path: Path, payload: Any) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(serialize_artifact(payload), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return path

    def append_jsonl(self, path: Path, record: Any) -> Path:
        return JsonlWriter(path).append(record)

    def append_many_jsonl(self, path: Path, records: Iterable[Any]) -> Path:
        return JsonlWriter(path).append_many(records)

    def write_jsonl(self, path: Path, records: Iterable[Any]) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            json.dumps(serialize_artifact(record), ensure_ascii=False)
            for record in records
        ]
        payload = "\n".join(lines)
        if payload:
            payload += "\n"
        path.write_text(payload, encoding="utf-8")
        return path

    def read_json(self, path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def read_jsonl(self, path: Path) -> list[Any]:
        if not path.exists():
            return []
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [json.loads(line) for line in lines]

    def touch_jsonl(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)
        return path
