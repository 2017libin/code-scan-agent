"""Integration tests for the end-to-end code-scan CLI pipeline."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

FIXTURE_APP = ROOT / "tests" / "fixtures" / "apps" / "fastapi_auth_demo"
DJANGO_FIXTURE_APP = ROOT / "tests" / "fixtures" / "apps" / "django_drf_demo"
DISCOVERY_SCRIPT = ROOT / "scripts" / "discover_interfaces.py"
DISCOVERY_META = ROOT / "scripts" / "discover_interfaces.meta.json"
AUTHORIZATION_PROMPT = ROOT / "prompts" / "scanners" / "authorization.md"
FAKE_OPENAI_MODULE_DIR = ROOT / "tests" / "fake_modules"
BROKEN_DISCOVERY_SCRIPT = """#!/usr/bin/env python3
from __future__ import annotations

raise SystemExit(2)
"""


class ScanPipelineIntegrationTests(unittest.TestCase):
    def test_cli_scan_resume_verify_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_root = bootstrap_test_repo(Path(tmp_dir))
            scan_id = "integration-fastapi-auth"

            scan_payload = run_cli(
                temp_root,
                "scan",
                "--project-root",
                str(FIXTURE_APP),
                "--categories",
                "authorization",
                "--scan-id",
                scan_id,
            )
            self.assertEqual(scan_payload["status"], "completed")

            run_dir = temp_root / "artifacts" / "runs" / scan_id
            assert_artifacts_exist(
                run_dir,
                [
                    "scanner_registry.json",
                    "architecture_profile.json",
                    "script_match.json",
                    "interfaces.json",
                    "validation_report.json",
                    "tasks.json",
                    "provider_preflight.json",
                    "task_facts.jsonl",
                    "findings.raw.jsonl",
                    "findings.candidates.json",
                    "findings.final.jsonl",
                    "run_state.json",
                    "events.jsonl",
                    "summary.json",
                ],
            )
            self.assertTrue((run_dir / "agent_runs" / "index.jsonl").exists())

            summary = read_json(run_dir / "summary.json")
            self.assertEqual(summary["status"], "completed")
            self.assertEqual(summary["interface_count"], 3)
            self.assertEqual(summary["planned_task_count"], 3)
            self.assertEqual(summary["task_count"], 3)
            self.assertEqual(summary["candidate_finding_count"], 2)
            self.assertEqual(summary["verified_finding_count"], 2)
            self.assertEqual(summary["agent_attempt_count"], 6)
            self.assertEqual(summary["llm_call_count"], 6)
            self.assertEqual(summary["tool_call_count"], 0)
            self.assertEqual(summary["provider_preflight_status"], "passed")

            rewind_run_for_resume(run_dir)
            resume_payload = run_cli(temp_root, "resume", "--scan-id", scan_id)
            self.assertEqual(resume_payload["status"], "completed")

            resumed_summary = read_json(run_dir / "summary.json")
            self.assertEqual(resumed_summary["status"], "completed")
            self.assertEqual(len(read_jsonl(run_dir / "findings.final.jsonl")), 2)

            (run_dir / "findings.final.jsonl").write_text("", encoding="utf-8")
            verify_payload = run_cli(temp_root, "verify", "--scan-id", scan_id)
            self.assertEqual(verify_payload["status"], "completed")

            run_state = read_json(run_dir / "run_state.json")
            final_findings = read_jsonl(run_dir / "findings.final.jsonl")
            events = read_jsonl(run_dir / "events.jsonl")

            self.assertEqual(run_state["current_phase"], "completed")
            self.assertEqual(run_state["status"], "completed")
            self.assertEqual(len(final_findings), 2)
            self.assertTrue(any(event["phase"] == "verifying" for event in events))
            self.assertTrue(any(event["phase"] == "completed" for event in events))

    def test_cli_scan_pipeline_on_django_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_root = bootstrap_test_repo(Path(tmp_dir))
            scan_id = "integration-django-auth"

            scan_payload = run_cli(
                temp_root,
                "scan",
                "--project-root",
                str(DJANGO_FIXTURE_APP),
                "--categories",
                "authorization",
                "--scan-id",
                scan_id,
            )
            self.assertEqual(scan_payload["status"], "completed")

            run_dir = temp_root / "artifacts" / "runs" / scan_id
            summary = read_json(run_dir / "summary.json")
            architecture = read_json(run_dir / "architecture_profile.json")
            validation = read_json(run_dir / "validation_report.json")
            interfaces = read_json(run_dir / "interfaces.json")
            tasks = read_json(run_dir / "tasks.json")

            self.assertGreaterEqual(summary["interface_count"], 8)
            self.assertIn("django", architecture["frameworks"])
            self.assertIn("drf", architecture["frameworks"])
            self.assertFalse(validation["needs_regeneration"])
            self.assertTrue(any(item["path"] == "/api/tasks/" for item in interfaces))
            self.assertTrue(any(item["path"] == "/api/current-user/token" for item in interfaces))
            self.assertTrue(any(item["path"] == "/api/version/" for item in interfaces))
            self.assertFalse(any(item["file_path"] == "tests/test_api.py" for item in interfaces))
            self.assertFalse(any(task["target"]["file_path"] == "tests/test_api.py" for task in tasks))

    def test_cli_scan_pipeline_canary_task_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_root = bootstrap_test_repo(Path(tmp_dir))
            scan_id = "integration-fastapi-canary"

            scan_payload = run_cli(
                temp_root,
                "scan",
                "--project-root",
                str(FIXTURE_APP),
                "--categories",
                "authorization",
                "--scan-id",
                scan_id,
                "--task-limit",
                "1",
            )
            self.assertEqual(scan_payload["status"], "completed")

            run_dir = temp_root / "artifacts" / "runs" / scan_id
            summary = read_json(run_dir / "summary.json")
            tasks = read_json(run_dir / "tasks.json")

            self.assertEqual(summary["planned_task_count"], 3)
            self.assertEqual(summary["task_count"], 1)
            self.assertEqual(summary["task_limit"], 1)
            self.assertEqual(len(tasks), 1)

    def test_cli_scan_pipeline_generates_discovery_script_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_root = bootstrap_test_repo(Path(tmp_dir), copy_discovery_script=False)
            scan_id = "integration-generated-discovery"

            scan_payload = run_cli(
                temp_root,
                "scan",
                "--project-root",
                str(FIXTURE_APP),
                "--categories",
                "authorization",
                "--scan-id",
                scan_id,
            )
            self.assertEqual(scan_payload["status"], "completed")

            run_dir = temp_root / "artifacts" / "runs" / scan_id
            script_match = read_json(run_dir / "script_match.json")
            attempts = read_jsonl(run_dir / "discovery_attempts.jsonl")

            self.assertTrue((run_dir / "generation_request.json").exists())
            self.assertTrue((run_dir / "llm_validation_report.json").exists())
            self.assertEqual(script_match["source"], "generated")
            self.assertTrue(any(item["kind"] == "generated" and item["status"] == "accepted" for item in attempts))

    def test_cli_scan_pipeline_repairs_failing_discovery_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_root = bootstrap_test_repo(Path(tmp_dir))
            write_broken_discovery_script(temp_root)
            scan_id = "integration-repaired-discovery"

            scan_payload = run_cli(
                temp_root,
                "scan",
                "--project-root",
                str(FIXTURE_APP),
                "--categories",
                "authorization",
                "--scan-id",
                scan_id,
            )
            self.assertEqual(scan_payload["status"], "completed")

            run_dir = temp_root / "artifacts" / "runs" / scan_id
            script_match = read_json(run_dir / "script_match.json")
            attempts = read_jsonl(run_dir / "discovery_attempts.jsonl")

            self.assertTrue((run_dir / "repair_request.json").exists())
            self.assertTrue((run_dir / "llm_validation_report.json").exists())
            self.assertEqual(script_match["source"], "generated")
            self.assertTrue(any(item["status"] == "runner_failed" for item in attempts))
            self.assertTrue(any(item["kind"] == "repaired" and item["status"] == "accepted" for item in attempts))

    def test_cli_scan_fails_fast_without_openai_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_root = bootstrap_test_repo(Path(tmp_dir), api_key="")
            scan_id = "integration-missing-key"

            completed = run_cli_raw(
                temp_root,
                "scan",
                "--project-root",
                str(FIXTURE_APP),
                "--categories",
                "authorization",
                "--scan-id",
                scan_id,
                check=False,
            )

            self.assertNotEqual(completed.returncode, 0)
            self.assertEqual(completed.returncode, 2)
            self.assertIn("configuration error", completed.stderr)
            self.assertFalse((temp_root / "artifacts" / "runs" / scan_id).exists())


def bootstrap_test_repo(
    root: Path,
    *,
    api_key: str | None = "test-openai-key",
    copy_discovery_script: bool = True,
) -> Path:
    config_dir = root / "configs"
    scripts_dir = root / "scripts"
    prompts_dir = root / "prompts" / "scanners"
    artifacts_dir = root / "artifacts" / "runs"
    config_dir.mkdir(parents=True, exist_ok=True)
    scripts_dir.mkdir(parents=True, exist_ok=True)
    prompts_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    (config_dir / "settings.example.yaml").write_text(
        "llm:\n"
        "  provider: openai\n"
        "  model: glm-5\n"
        "  verifier_model: glm-5\n"
        f"  api_key: {api_key or ''}\n"
        "scan:\n"
        "  default_categories:\n"
        "    - authorization\n",
        encoding="utf-8",
    )
    if copy_discovery_script:
        shutil.copyfile(DISCOVERY_SCRIPT, scripts_dir / DISCOVERY_SCRIPT.name)
        shutil.copyfile(DISCOVERY_META, scripts_dir / DISCOVERY_META.name)
    shutil.copyfile(AUTHORIZATION_PROMPT, prompts_dir / AUTHORIZATION_PROMPT.name)
    return root


def write_broken_discovery_script(root: Path) -> None:
    scripts_dir = root / "scripts"
    (scripts_dir / "discover_interfaces.py").write_text(BROKEN_DISCOVERY_SCRIPT, encoding="utf-8")
    shutil.copyfile(DISCOVERY_META, scripts_dir / DISCOVERY_META.name)


def run_cli(root: Path, *args: str) -> dict[str, object]:
    completed = run_cli_raw(root, *args, check=True)
    return json.loads(completed.stdout)


def run_cli_raw(root: Path, *args: str, check: bool) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    existing_pythonpath = env.get("PYTHONPATH", "").strip()
    pythonpath_entries = [str(FAKE_OPENAI_MODULE_DIR), str(SRC)]
    if existing_pythonpath:
        pythonpath_entries.append(existing_pythonpath)
    env["PYTHONPATH"] = os.pathsep.join(pythonpath_entries)

    return subprocess.run(
        [sys.executable, "-m", "code_scan_agent.cli", *args],
        cwd=root,
        env=env,
        check=check,
        capture_output=True,
        text=True,
    )


def rewind_run_for_resume(run_dir: Path) -> None:
    tasks = read_json(run_dir / "tasks.json")
    for task in tasks:
        task["status"] = "facts_ready"
        task["completed_scanners"] = []
        task["completed_at"] = None
        task["updated_at"] = None
        task["last_error"] = None
    (run_dir / "tasks.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (run_dir / "findings.raw.jsonl").write_text("", encoding="utf-8")
    (run_dir / "findings.final.jsonl").write_text("", encoding="utf-8")
    (run_dir / "findings.candidates.json").write_text("[]\n", encoding="utf-8")

    run_state = read_json(run_dir / "run_state.json")
    run_state["status"] = "scanning"
    run_state["current_phase"] = "scanning"
    run_state["completed_phases"] = ["created", "discovering", "planning"]
    run_state["last_successful_checkpoint"] = "task_facts.jsonl"
    run_state["finished_at"] = None
    run_state["last_error"] = None
    (run_dir / "run_state.json").write_text(
        json.dumps(run_state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def assert_artifacts_exist(run_dir: Path, artifact_names: list[str]) -> None:
    missing = [name for name in artifact_names if not (run_dir / name).exists()]
    if missing:
        raise AssertionError(f"missing expected artifacts: {missing}")


def read_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


if __name__ == "__main__":
    unittest.main()
