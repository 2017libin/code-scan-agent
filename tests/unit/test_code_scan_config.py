"""Unit tests for code_scan_agent.config."""

from __future__ import annotations

import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from code_scan_agent.config import RepositoryLayout, Settings, resolve_settings_path


class SettingsTests(unittest.TestCase):
    def test_from_dict_merges_overrides_with_defaults(self) -> None:
        settings = Settings.from_dict(
            {
                "llm": {"provider": "openai", "temperature": 0.2},
                "runtime": {"max_concurrency": 3},
                "scan": {"default_categories": ["authorization", "idor"]},
            }
        )

        self.assertEqual(settings.llm.provider, "openai")
        self.assertEqual(settings.llm.model, "glm-5")
        self.assertEqual(settings.llm.verifier_model, "glm-5")
        self.assertEqual(settings.llm.temperature, 0.2)
        self.assertEqual(settings.runtime.max_concurrency, 3)
        self.assertEqual(settings.scan.default_categories, ["authorization", "idor"])

    def test_resolve_settings_path_prefers_local_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            layout = RepositoryLayout.from_root(root)
            layout.ensure_directories()
            local_settings = layout.configs_dir / "settings.yaml"
            example_settings = layout.configs_dir / "settings.example.yaml"
            local_settings.write_text("llm:\n  provider: openai\n  model: local-model\n", encoding="utf-8")
            example_settings.write_text("llm:\n  provider: openai\n  model: example-model\n", encoding="utf-8")

            resolved = resolve_settings_path(root_dir=root)

            self.assertEqual(resolved, local_settings)

    def test_from_file_reads_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            settings_path = Path(tmp_dir) / "settings.yaml"
            settings_path.write_text(
                textwrap.dedent(
                    """
                    llm:
                      provider: openai
                      model: demo-model
                      api_key: test-key
                      base_url: https://example.com/v1
                    runtime:
                      max_concurrency: 2
                    scan:
                      default_categories:
                        - authorization
                        - sqli
                    """
                ).strip()
                + "\n",
                encoding="utf-8",
            )

            settings = Settings.from_file(settings_path)

            self.assertEqual(settings.llm.model, "demo-model")
            self.assertEqual(settings.llm.api_key, "test-key")
            self.assertEqual(settings.llm.base_url, "https://example.com/v1")
            self.assertEqual(settings.runtime.max_concurrency, 2)
            self.assertEqual(settings.scan.default_categories, ["authorization", "sqli"])


if __name__ == "__main__":
    unittest.main()
