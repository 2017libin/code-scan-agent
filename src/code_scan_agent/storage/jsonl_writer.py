"""Append-friendly JSONL writer used by artifact persistence."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from code_scan_agent.models import serialize_artifact


@dataclass(slots=True)
class JsonlWriter:
    """Persist JSONL records using UTF-8 and stable formatting."""

    path: Path

    def append(self, record: Any) -> Path:
        return self.append_many([record])

    def append_many(self, records: Iterable[Any]) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(serialize_artifact(record), ensure_ascii=False))
                handle.write("\n")
        return self.path
