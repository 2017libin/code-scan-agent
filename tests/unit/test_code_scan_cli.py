"""Unit tests for the code_scan_agent CLI scaffold."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

FIXTURE_APP = ROOT / "tests" / "fixtures" / "apps" / "fastapi_auth_demo"
DISCOVERY_SCRIPT = ROOT / "scripts" / "discover_interfaces.py"
DISCOVERY_META = ROOT / "scripts" / "discover_interfaces.meta.json"
AUTHORIZATION_PROMPT = ROOT / "prompts" / "scanners" / "authorization.md"
FAKE_OPENAI_MODULE_PATH = ROOT / "tests" / "fake_modules" / "openai.py"

from code_scan_agent.app import App
from code_scan_agent.cli import main, normalise_categories, parse_args
from code_scan_agent.config import SettingsError


class CliHelpersTests(unittest.TestCase):
    def test_normalise_categories_supports_csv_and_duplicates(self) -> None:
        categories = normalise_categories(["authorization,sqli", "authorization", "idor"])
        self.assertEqual(categories, ["authorization", "sqli", "idor"])

    def test_parse_args_scan_command(self) -> None:
        args = parse_args(
            [
                "scan",
                "--project-root",
                "/tmp/demo",
                "--categories",
                "authorization,sqli",
                "--scan-id",
                "demo-scan",
                "--task-limit",
                "5",
            ]
        )

        self.assertEqual(args.command, "scan")
        self.assertEqual(args.project_root, "/tmp/demo")
        self.assertEqual(args.categories, ["authorization,sqli"])
        self.assertEqual(args.scan_id, "demo-scan")
        self.assertEqual(args.task_limit, 5)


class AppScaffoldTests(unittest.TestCase):
    def test_scan_creates_end_to_end_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root, settings_path = bootstrap_test_repo(Path(tmp_dir))
            del settings_path

            with patched_fake_openai_module():
                app = App.from_settings_path(root_dir=root)
                result = app.scan(
                    project_root=FIXTURE_APP,
                    categories=["authorization"],
                    scan_id="demo-fastapi-auth",
                )

            self.assertEqual(result.status, "completed")
            run_dir = root / "artifacts" / "runs" / "demo-fastapi-auth"
            self.assertTrue(run_dir.exists())
            self.assertTrue((run_dir / "architecture_profile.json").exists())
            self.assertTrue((run_dir / "interfaces.json").exists())
            self.assertTrue((run_dir / "script_match.json").exists())
            self.assertTrue((run_dir / "validation_report.json").exists())
            self.assertTrue((run_dir / "tasks.json").exists())
            self.assertTrue((run_dir / "provider_preflight.json").exists())
            self.assertTrue((run_dir / "findings.raw.jsonl").exists())
            self.assertTrue((run_dir / "findings.candidates.json").exists())
            self.assertTrue((run_dir / "findings.final.jsonl").exists())
            self.assertTrue((run_dir / "agent_runs" / "index.jsonl").exists())

            run_state = json.loads((run_dir / "run_state.json").read_text(encoding="utf-8"))
            summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
            agent_runs = [
                line
                for line in (run_dir / "agent_runs" / "index.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            task_facts = [
                line
                for line in (run_dir / "task_facts.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            final_findings = [
                line
                for line in (run_dir / "findings.final.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]

            self.assertEqual(run_state["current_phase"], "completed")
            self.assertEqual(summary["interface_count"], 3)
            self.assertEqual(summary["planned_task_count"], 3)
            self.assertEqual(summary["task_count"], 3)
            self.assertEqual(summary["candidate_finding_count"], 2)
            self.assertEqual(summary["verified_finding_count"], 2)
            self.assertEqual(summary["agent_attempt_count"], 6)
            self.assertEqual(summary["llm_call_count"], 6)
            self.assertEqual(summary["tool_call_count"], 0)
            self.assertEqual(summary["provider_preflight_status"], "passed")
            self.assertEqual(summary["estimated_llm_call_count"], 7)
            self.assertEqual(summary["status"], "completed")
            self.assertIn("discovering", run_state["completed_phases"])
            self.assertIn("planning", run_state["completed_phases"])
            self.assertIn("preflight", run_state["completed_phases"])
            self.assertIn("scanning", run_state["completed_phases"])
            self.assertIn("aggregating", run_state["completed_phases"])
            self.assertIn("verifying", run_state["completed_phases"])
            self.assertEqual(len(agent_runs), 6)
            self.assertEqual(len(task_facts), 3)
            self.assertEqual(len(final_findings), 2)

            transcript_candidates = list(run_dir.glob("agent_runs/*/*/*.transcript.jsonl"))
            metrics_candidates = list(run_dir.glob("agent_runs/*/*/*.metrics.json"))
            self.assertTrue(transcript_candidates)
            self.assertTrue(metrics_candidates)

            transcript = [
                json.loads(line)
                for line in transcript_candidates[0].read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            metric_payload = json.loads(metrics_candidates[0].read_text(encoding="utf-8"))
            self.assertTrue({"attempt_started", "llm_request", "llm_output", "attempt_completed"}.issubset(
                {item["event_type"] for item in transcript}
            ))
            self.assertEqual(metric_payload["llm_call_count"], 1)

    def test_main_outputs_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root, settings_path = bootstrap_test_repo(Path(tmp_dir))

            buffer = io.StringIO()
            cwd = Path.cwd()
            try:
                os.chdir(root)
                with patched_fake_openai_module():
                    with redirect_stdout(buffer):
                        exit_code = main(
                            [
                                "--settings",
                                str(settings_path),
                                "scan",
                                "--project-root",
                                str(FIXTURE_APP),
                                "--scan-id",
                                "cli-demo",
                            ]
                        )
            finally:
                os.chdir(cwd)

            payload = json.loads(buffer.getvalue())

            self.assertEqual(exit_code, 0)
            self.assertEqual(payload["scan_id"], "cli-demo")
            self.assertEqual(payload["status"], "completed")
            self.assertEqual(payload["output_dir"], str(root / "artifacts" / "runs" / "cli-demo"))
            self.assertIn("findings.final.jsonl", payload["payload"]["completed_artifacts"])
            self.assertEqual(payload["payload"]["verified_finding_count"], 2)

    def test_scan_can_limit_tasks_for_canary_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root, settings_path = bootstrap_test_repo(Path(tmp_dir))
            del settings_path

            with patched_fake_openai_module():
                app = App.from_settings_path(root_dir=root)
                result = app.scan(
                    project_root=FIXTURE_APP,
                    categories=["authorization"],
                    scan_id="demo-canary-auth",
                    task_limit=1,
                )

            run_dir = root / "artifacts" / "runs" / "demo-canary-auth"
            summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
            tasks = json.loads((run_dir / "tasks.json").read_text(encoding="utf-8"))

            self.assertEqual(result.status, "completed")
            self.assertEqual(summary["planned_task_count"], 3)
            self.assertEqual(summary["task_count"], 1)
            self.assertEqual(summary["task_limit"], 1)
            self.assertEqual(len(tasks), 1)

    def test_resume_completes_remaining_tail_stages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root, settings_path = bootstrap_test_repo(Path(tmp_dir))
            del settings_path

            with patched_fake_openai_module():
                app = App.from_settings_path(root_dir=root)
                app.scan(
                    project_root=FIXTURE_APP,
                    categories=["authorization"],
                    scan_id="resume-demo",
                )

                run_dir = root / "artifacts" / "runs" / "resume-demo"
                tasks = json.loads((run_dir / "tasks.json").read_text(encoding="utf-8"))
                for task in tasks:
                    task["status"] = "facts_ready"
                    task["completed_scanners"] = []
                    task["completed_at"] = None
                (run_dir / "tasks.json").write_text(
                    json.dumps(tasks, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                (run_dir / "findings.raw.jsonl").write_text("", encoding="utf-8")
                (run_dir / "findings.final.jsonl").write_text("", encoding="utf-8")
                (run_dir / "findings.candidates.json").write_text("[]\n", encoding="utf-8")

                run_state = json.loads((run_dir / "run_state.json").read_text(encoding="utf-8"))
                run_state["status"] = "scanning"
                run_state["current_phase"] = "scanning"
                run_state["completed_phases"] = ["created", "discovering", "planning"]
                run_state["last_successful_checkpoint"] = "task_facts.jsonl"
                run_state["finished_at"] = None
                (run_dir / "run_state.json").write_text(
                    json.dumps(run_state, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )

                result = app.resume("resume-demo")

            summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
            final_findings = [
                line
                for line in (run_dir / "findings.final.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]

            self.assertEqual(result.status, "completed")
            self.assertEqual(summary["status"], "completed")
            self.assertEqual(len(final_findings), 2)

    def test_verify_rewrites_final_findings_from_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root, settings_path = bootstrap_test_repo(Path(tmp_dir))
            del settings_path

            with patched_fake_openai_module():
                app = App.from_settings_path(root_dir=root)
                app.scan(
                    project_root=FIXTURE_APP,
                    categories=["authorization"],
                    scan_id="verify-demo",
                )
                run_dir = root / "artifacts" / "runs" / "verify-demo"
                (run_dir / "findings.final.jsonl").write_text("", encoding="utf-8")

                result = app.verify("verify-demo")

            final_findings = [
                line
                for line in (run_dir / "findings.final.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(result.status, "completed")
            self.assertEqual(len(final_findings), 2)

    def test_app_from_settings_path_raises_settings_error_when_openai_key_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root, settings_path = bootstrap_test_repo(Path(tmp_dir), api_key="")
            del settings_path

            with patched_fake_openai_module():
                with patch_env_without_openai_key():
                    with self.assertRaisesRegex(
                        SettingsError,
                        "openai provider requires llm.api_key or OPENAI_API_KEY",
                    ):
                        App.from_settings_path(root_dir=root)

    def test_main_exits_with_code_2_when_openai_key_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root, settings_path = bootstrap_test_repo(Path(tmp_dir), api_key="")
            stderr_buffer = io.StringIO()

            with patched_fake_openai_module():
                with patch_env_without_openai_key():
                    with redirect_stderr(stderr_buffer):
                        with self.assertRaises(SystemExit) as context:
                            main(
                                [
                                    "--settings",
                                    str(settings_path),
                                    "scan",
                                    "--project-root",
                                    str(FIXTURE_APP),
                                    "--scan-id",
                                    "missing-key-demo",
                                ]
                            )

            self.assertEqual(context.exception.code, 2)
            self.assertIn("configuration error", stderr_buffer.getvalue())
            self.assertFalse((root / "artifacts" / "runs" / "missing-key-demo").exists())


def bootstrap_test_repo(
    root: Path,
    *,
    provider: str = "openai",
    model: str = "glm-5",
    verifier_model: str = "glm-5",
    api_key: str | None = "test-openai-key",
    base_url: str | None = None,
) -> tuple[Path, Path]:
    config_dir = root / "configs"
    scripts_dir = root / "scripts"
    prompts_dir = root / "prompts" / "scanners"
    config_dir.mkdir(parents=True, exist_ok=True)
    scripts_dir.mkdir(parents=True, exist_ok=True)
    prompts_dir.mkdir(parents=True, exist_ok=True)
    settings_path = config_dir / "settings.example.yaml"
    llm_lines = [
        "llm:",
        f"  provider: {provider}",
        f"  model: {model}",
        f"  verifier_model: {verifier_model}",
        f"  api_key: {api_key or ''}",
        f"  base_url: {base_url or ''}",
        "scan:",
        "  default_categories:",
        "    - authorization",
    ]
    settings_path.write_text("\n".join(llm_lines) + "\n", encoding="utf-8")
    shutil.copyfile(DISCOVERY_SCRIPT, scripts_dir / DISCOVERY_SCRIPT.name)
    shutil.copyfile(DISCOVERY_META, scripts_dir / DISCOVERY_META.name)
    shutil.copyfile(AUTHORIZATION_PROMPT, prompts_dir / AUTHORIZATION_PROMPT.name)
    return root, settings_path


@contextmanager
def patched_fake_openai_module():
    spec = importlib.util.spec_from_file_location("openai", FAKE_OPENAI_MODULE_PATH)
    if spec is None or spec.loader is None:
        raise AssertionError(f"failed to load fake OpenAI module: {FAKE_OPENAI_MODULE_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    original = sys.modules.get("openai")
    original_pythonpath = os.environ.get("PYTHONPATH")
    pythonpath_entries = [str(FAKE_OPENAI_MODULE_PATH.parent), str(SRC)]
    if original_pythonpath and original_pythonpath.strip():
        pythonpath_entries.append(original_pythonpath.strip())
    sys.modules["openai"] = module
    os.environ["PYTHONPATH"] = os.pathsep.join(pythonpath_entries)
    try:
        yield module
    finally:
        if original is None:
            sys.modules.pop("openai", None)
        else:
            sys.modules["openai"] = original
        if original_pythonpath is None:
            os.environ.pop("PYTHONPATH", None)
        else:
            os.environ["PYTHONPATH"] = original_pythonpath


@contextmanager
def patch_env_without_openai_key():
    original = os.environ.get("OPENAI_API_KEY")
    try:
        os.environ.pop("OPENAI_API_KEY", None)
        yield
    finally:
        if original is None:
            os.environ.pop("OPENAI_API_KEY", None)
        else:
            os.environ["OPENAI_API_KEY"] = original


if __name__ == "__main__":
    unittest.main()
