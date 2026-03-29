"""Minimal scanner registry loader for prompt discovery."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from code_scan_agent.models import ScannerDefinition


@dataclass(slots=True)
class ScannerRegistryLoader:
    """List prompt definition files from the scanner prompt directory."""

    prompt_dir: Path

    def list_prompt_files(self) -> list[Path]:
        if not self.prompt_dir.exists():
            return []
        return sorted(path.resolve() for path in self.prompt_dir.glob("*.md"))

    def load(self) -> dict[str, ScannerDefinition]:
        definitions: dict[str, ScannerDefinition] = {}
        for prompt_path in self.list_prompt_files():
            frontmatter, body = self._split_frontmatter(prompt_path.read_text(encoding="utf-8"))
            if not frontmatter:
                raise ValueError(f"scanner prompt is missing frontmatter: {prompt_path}")
            if not body.strip():
                raise ValueError(f"scanner prompt body must not be empty: {prompt_path}")
            scanner_id = prompt_path.stem
            definitions[scanner_id] = ScannerDefinition(
                scanner_id=scanner_id,
                name=str(frontmatter.get("name", "")).strip(),
                description=str(frontmatter.get("description", "")).strip(),
                prompt_path=str(prompt_path),
            )
        return definitions

    def read_prompt_body(self, scanner_id: str) -> str:
        prompt_path = self.prompt_dir / f"{scanner_id}.md"
        if not prompt_path.exists():
            raise FileNotFoundError(f"scanner prompt does not exist: {prompt_path}")
        _, body = self._split_frontmatter(prompt_path.read_text(encoding="utf-8"))
        if not body.strip():
            raise ValueError(f"scanner prompt body must not be empty: {prompt_path}")
        return body.strip()

    @staticmethod
    def _split_frontmatter(text: str) -> tuple[dict[str, object], str]:
        if not text.startswith("---"):
            return {}, text
        lines = text.splitlines()
        try:
            delimiter_index = lines[1:].index("---") + 1
        except ValueError:
            return {}, text
        raw_frontmatter = "\n".join(lines[1:delimiter_index])
        body = "\n".join(lines[delimiter_index + 1 :])
        payload = yaml.safe_load(raw_frontmatter) or {}
        if not isinstance(payload, dict):
            return {}, body
        return payload, body
