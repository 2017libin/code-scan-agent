"""Unit tests for discovery-phase components."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from code_scan_agent.architecture import ArchitectureAnalyzer
from code_scan_agent.config import RepositoryLayout
from code_scan_agent.discovery import (
    DiscoveryLlmValidator,
    DiscoveryRunner,
    DiscoveryScriptGenerator,
    DiscoveryScriptRepairer,
    DiscoveryScriptResolver,
    DiscoveryValidator,
)
from code_scan_agent.discovery.source_inspector import discover_interfaces
from code_scan_agent.models import InterfaceRecord, ValidationReport
from code_scan_agent.orchestrator.lead import LeadOrchestrator

FIXTURE_APP = ROOT / "tests" / "fixtures" / "apps" / "fastapi_auth_demo"
DJANGO_FIXTURE_APP = ROOT / "tests" / "fixtures" / "apps" / "django_drf_demo"


class ArchitectureAnalyzerTests(unittest.TestCase):
    def test_analyze_fastapi_fixture(self) -> None:
        profile = ArchitectureAnalyzer().analyze(FIXTURE_APP)

        self.assertIn("python", profile.languages)
        self.assertIn("fastapi", profile.frameworks)
        self.assertIn("decorator", profile.route_styles)
        self.assertIn("app/main.py", profile.api_entrypoints)
        self.assertGreaterEqual(profile.confidence, 0.6)

    def test_analyze_django_fixture(self) -> None:
        profile = ArchitectureAnalyzer().analyze(DJANGO_FIXTURE_APP)

        self.assertIn("python", profile.languages)
        self.assertIn("django", profile.frameworks)
        self.assertIn("drf", profile.frameworks)
        self.assertIn("urlpatterns", profile.route_styles)
        self.assertIn("core/urls.py", profile.api_entrypoints)
        self.assertIn("users/urls.py", profile.api_entrypoints)
        self.assertIn("tasks/urls.py", profile.api_entrypoints)
        self.assertFalse(any("tests/" in path for path in profile.api_entrypoints))
        self.assertGreaterEqual(profile.confidence, 0.6)


class DiscoveryResolverTests(unittest.TestCase):
    def test_resolver_prefers_builtin_script(self) -> None:
        architecture = ArchitectureAnalyzer().analyze(FIXTURE_APP)
        layout = RepositoryLayout.from_root(ROOT)

        match = DiscoveryScriptResolver(layout=layout).resolve(FIXTURE_APP, architecture)

        self.assertEqual(match.source, "scripts")
        self.assertTrue(match.path.endswith("scripts/discover_interfaces.py"))
        self.assertIn("fastapi", match.matched_frameworks)


class DiscoveryRunnerTests(unittest.TestCase):
    def test_runner_extracts_interfaces_from_fixture(self) -> None:
        layout = RepositoryLayout.from_root(ROOT)
        runner = DiscoveryRunner(layout=layout)
        script_path = ROOT / "scripts" / "discover_interfaces.py"

        with tempfile.TemporaryDirectory() as tmp_dir:
            interfaces = runner.run(
                script_path=script_path,
                project_root=FIXTURE_APP,
                scan_dir=Path(tmp_dir),
            )

        self.assertEqual(len(interfaces), 3)
        self.assertEqual(interfaces[0].file_path, "app/main.py")
        self.assertEqual(interfaces[0].path, "/health")
        self.assertEqual(interfaces[1].auth_hint, "Depends")

    def test_runner_extracts_interfaces_from_django_fixture(self) -> None:
        layout = RepositoryLayout.from_root(ROOT)
        runner = DiscoveryRunner(layout=layout)
        script_path = ROOT / "scripts" / "discover_interfaces.py"

        with tempfile.TemporaryDirectory() as tmp_dir:
            interfaces = runner.run(
                script_path=script_path,
                project_root=DJANGO_FIXTURE_APP,
                scan_dir=Path(tmp_dir),
            )

        paths = {item.path for item in interfaces}
        self.assertIn("/api/tasks/", paths)
        self.assertIn("/api/current-user/token", paths)
        self.assertIn("/api/version/", paths)
        self.assertFalse(any(item.file_path == "tests/test_api.py" for item in interfaces))
        self.assertTrue(any(item.file_path == "users/api.py" for item in interfaces))


class DiscoveryValidatorTests(unittest.TestCase):
    def test_validator_accepts_complete_fixture_output(self) -> None:
        architecture = ArchitectureAnalyzer().analyze(FIXTURE_APP)
        interfaces = discover_interfaces(FIXTURE_APP)

        report = DiscoveryValidator().validate(
            project_root=FIXTURE_APP,
            architecture=architecture,
            interfaces=interfaces,
        )

        self.assertFalse(report.needs_regeneration)
        self.assertEqual(report.missing, 0)
        self.assertEqual(report.mismatched, 0)
        self.assertGreaterEqual(report.matched, 3)

    def test_validator_flags_missing_routes(self) -> None:
        architecture = ArchitectureAnalyzer().analyze(FIXTURE_APP)
        interfaces = discover_interfaces(FIXTURE_APP)

        report = DiscoveryValidator().validate(
            project_root=FIXTURE_APP,
            architecture=architecture,
            interfaces=interfaces[:2],
        )

        self.assertTrue(report.needs_regeneration)
        self.assertGreater(report.missing, 0)

    def test_validator_accepts_django_fixture_output(self) -> None:
        architecture = ArchitectureAnalyzer().analyze(DJANGO_FIXTURE_APP)
        interfaces = discover_interfaces(DJANGO_FIXTURE_APP)

        report = DiscoveryValidator().validate(
            project_root=DJANGO_FIXTURE_APP,
            architecture=architecture,
            interfaces=interfaces,
        )

        self.assertFalse(report.needs_regeneration)
        self.assertIn("core/urls.py", report.sampled_files)
        self.assertGreaterEqual(report.matched, 3)

    def test_validator_flags_django_test_only_interfaces(self) -> None:
        architecture = ArchitectureAnalyzer().analyze(DJANGO_FIXTURE_APP)
        interfaces = [
            InterfaceRecord(
                interface_id="iface-test-only",
                method="GET",
                path="/should-not-be-discovered",
                file_path="tests/test_api.py",
                line=1,
                name="fake_test_route",
                module="tests.test_api",
                framework="fastapi",
                handler="fake_test_route",
            )
        ]

        report = DiscoveryValidator().validate(
            project_root=DJANGO_FIXTURE_APP,
            architecture=architecture,
            interfaces=interfaces,
        )

        self.assertTrue(report.needs_regeneration)


class DiscoveryLlmEnhancementTests(unittest.TestCase):
    def test_generator_writes_candidate_script_and_meta(self) -> None:
        architecture = ArchitectureAnalyzer().analyze(FIXTURE_APP)

        with tempfile.TemporaryDirectory() as tmp_dir:
            layout = RepositoryLayout.from_root(tmp_dir)
            layout.ensure_directories()
            generator = DiscoveryScriptGenerator(
                layout=layout,
                llm_client=FakeDiscoveryLlmClient(
                    {
                        "script_text": GOOD_DISCOVERY_SCRIPT,
                        "summary": "generated",
                        "meta": {
                            "kind": "discovery",
                            "input_mode": "source_scan",
                            "languages": ["python"],
                            "frameworks": ["fastapi"],
                            "route_styles": ["decorator"],
                        },
                    }
                ),
            )

            result = generator.generate(
                scan_id="scan-generated",
                project_root=FIXTURE_APP,
                architecture=architecture,
                attempt=1,
                trigger="resolver_miss",
                context_files=[],
            )

            self.assertTrue(Path(result.script_match.path).exists())
            meta = json.loads(Path(result.script_match.path).with_suffix(".meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["frameworks"], ["fastapi"])
            self.assertEqual(result.request.trigger, "resolver_miss")

    def test_repairer_writes_candidate_script_after_validation_failure(self) -> None:
        architecture = ArchitectureAnalyzer().analyze(FIXTURE_APP)

        with tempfile.TemporaryDirectory() as tmp_dir:
            layout = RepositoryLayout.from_root(tmp_dir)
            layout.ensure_directories()
            base_script = layout.scripts_dir / "discover_interfaces.py"
            base_script.write_text("raise SystemExit(2)\n", encoding="utf-8")
            repairer = DiscoveryScriptRepairer(
                layout=layout,
                llm_client=FakeDiscoveryLlmClient(
                    {
                        "script_text": GOOD_DISCOVERY_SCRIPT,
                        "summary": "repaired",
                        "meta": {
                            "kind": "discovery",
                            "input_mode": "source_scan",
                            "languages": ["python"],
                            "frameworks": ["fastapi"],
                            "route_styles": ["decorator"],
                        },
                    }
                ),
            )

            result = repairer.repair(
                scan_id="scan-repair",
                project_root=FIXTURE_APP,
                architecture=architecture,
                attempt=2,
                trigger="validation_failed",
                base_script_path=base_script,
                runner_error=None,
                validation=ValidationReport(
                    sampled_files=["app/main.py"],
                    checked_interfaces=3,
                    matched=2,
                    mismatched=0,
                    missing=1,
                    extra=0,
                    precision=1.0,
                    recall_hint=0.66,
                    needs_regeneration=True,
                ),
                context_files=[],
            )

            self.assertTrue(Path(result.script_match.path).exists())
            self.assertEqual(result.request.trigger, "validation_failed")
            self.assertIsNotNone(result.request.base_script_digest)

    def test_llm_validator_returns_structured_report(self) -> None:
        llm_validator = DiscoveryLlmValidator(
            llm_client=FakeDiscoveryLlmClient(
                {
                    "verdict": "repair_recommended",
                    "summary": "need repair",
                    "likely_causes": ["missing routes"],
                    "evidence": ["missing=1"],
                    "recommended_action": "repair and retry",
                    "needs_regeneration": True,
                }
            )
        )

        report = llm_validator.explain(
            scan_id="scan-001",
            trigger="validation_failed",
            runner_error=None,
            validation=ValidationReport(
                sampled_files=["app/main.py"],
                checked_interfaces=3,
                matched=2,
                mismatched=0,
                missing=1,
                extra=0,
                precision=1.0,
                recall_hint=0.66,
                needs_regeneration=True,
            ),
            script_path="/tmp/discover_interfaces.py",
        )

        self.assertEqual(report.verdict, "repair_recommended")
        self.assertEqual(report.likely_causes, ["missing routes"])
        self.assertTrue(report.needs_regeneration)

    def test_llm_validator_can_validate_candidate(self) -> None:
        llm_validator = DiscoveryLlmValidator(
            llm_client=FakeDiscoveryLlmClient(
                {
                    "verdict": "accepted",
                    "summary": "candidate looks good",
                    "likely_causes": ["static and llm validation align"],
                    "evidence": ["missing=0"],
                    "recommended_action": "continue",
                    "needs_regeneration": False,
                }
            )
        )

        report = llm_validator.validate_candidate(
            scan_id="scan-001",
            trigger="generated_candidate_validation",
            script_path="/tmp/discover_interfaces.py",
            interfaces=[
                InterfaceRecord(
                    interface_id="iface-001",
                    method="GET",
                    path="/health",
                    file_path="app/main.py",
                    line=10,
                )
            ],
            validation=ValidationReport(
                sampled_files=["app/main.py"],
                checked_interfaces=1,
                matched=1,
                mismatched=0,
                missing=0,
                extra=0,
                precision=1.0,
                recall_hint=1.0,
                needs_regeneration=False,
            ),
            context_files=[],
        )

        self.assertEqual(report.verdict, "accepted")
        self.assertFalse(report.needs_regeneration)

    def test_llm_validation_context_includes_deterministic_random_files(self) -> None:
        architecture = ArchitectureAnalyzer().analyze(DJANGO_FIXTURE_APP)

        first = LeadOrchestrator._build_discovery_context_files(
            DJANGO_FIXTURE_APP,
            architecture,
            extra_files=["core/urls.py"],
            random_seed="scan-001:generated:candidate",
            random_sample_size=3,
        )
        second = LeadOrchestrator._build_discovery_context_files(
            DJANGO_FIXTURE_APP,
            architecture,
            extra_files=["core/urls.py"],
            random_seed="scan-001:generated:candidate",
            random_sample_size=3,
        )

        self.assertEqual(first, second)
        self.assertTrue(any(item["reason"] in {"validation_sample", "api_entrypoint"} for item in first))
        self.assertTrue(any(item["reason"] == "llm_random_validation_sample" for item in first))


class FakeDiscoveryLlmClient:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def request_json(self, **kwargs: object) -> dict[str, object]:
        del kwargs
        return dict(self.payload)


GOOD_DISCOVERY_SCRIPT = """#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path.cwd().resolve()
SRC_ROOT = REPO_ROOT / "src"
if SRC_ROOT.exists():
    sys.path.insert(0, str(SRC_ROOT))

from code_scan_agent.discovery.source_inspector import discover_interfaces


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--interfaces", "--output", dest="interfaces_path", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    project_root = Path(args.project_root).expanduser().resolve()
    interfaces_path = Path(args.interfaces_path).expanduser().resolve()
    payload = [item.as_dict() for item in discover_interfaces(project_root)]
    interfaces_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""


if __name__ == "__main__":
    unittest.main()
