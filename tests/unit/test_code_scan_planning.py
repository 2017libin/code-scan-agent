"""Unit tests for task planning, task lifecycle, and checker facts."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from code_scan_agent.checkers import AuthChecker, CallGraphChecker, CheckerRunner
from code_scan_agent.discovery.source_inspector import discover_interfaces
from code_scan_agent.orchestrator import TaskManager
from code_scan_agent.planning import TaskBuilder
from code_scan_agent.storage import ArtifactStore

FIXTURE_APP = ROOT / "tests" / "fixtures" / "apps" / "fastapi_auth_demo"


class TaskBuilderTests(unittest.TestCase):
    def test_build_creates_one_task_per_interface(self) -> None:
        interfaces = discover_interfaces(FIXTURE_APP)

        tasks = TaskBuilder().build(
            scan_id="demo-scan",
            interfaces=interfaces,
            requested_categories=["authorization"],
        )

        self.assertEqual(len(tasks), 3)
        self.assertEqual(tasks[0].task_id, "task-0001")
        self.assertEqual(tasks[0].target.path, "/health")
        self.assertEqual(tasks[1].target.method, "GET")
        self.assertEqual(tasks[2].requested_categories, ["authorization"])


class TaskManagerTests(unittest.TestCase):
    def test_task_manager_flushes_tasks_json_on_status_changes(self) -> None:
        interfaces = discover_interfaces(FIXTURE_APP)
        tasks = TaskBuilder().build(
            scan_id="demo-scan",
            interfaces=interfaces,
            requested_categories=["authorization"],
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            store = ArtifactStore(runs_dir=Path(tmp_dir) / "artifacts" / "runs")
            scan_dir = store.create_run_dir("scan-001")
            store.touch_jsonl(scan_dir / "events.jsonl")

            manager = TaskManager(artifact_store=store)
            manager.initialize(
                scan_dir=scan_dir,
                scan_id="scan-001",
                tasks=tasks,
                next_event_counter=4,
            )
            manager.start_task("task-0001", ["authorization"])
            manager.mark_facts_ready("task-0001")

            snapshot = store.read_json(scan_dir / "tasks.json")
            events = store.read_jsonl(scan_dir / "events.jsonl")

            self.assertEqual(snapshot[0]["status"], "facts_ready")
            self.assertEqual(snapshot[0]["scanner_ids"], ["authorization"])
            self.assertEqual(events[0]["event_id"], "evt-0004")
            self.assertEqual(events[1]["event_id"], "evt-0005")
            self.assertEqual(events[1]["event_type"], "task_facts_ready")


class CheckerRunnerTests(unittest.TestCase):
    def test_checker_runner_extracts_auth_facts_for_protected_route(self) -> None:
        interfaces = discover_interfaces(FIXTURE_APP)
        task = next(
            item
            for item in TaskBuilder().build(
                scan_id="demo-scan",
                interfaces=interfaces,
                requested_categories=["authorization"],
            )
            if item.target.path == "/api/users/{user_id}"
        )
        runner = CheckerRunner(checkers=[CallGraphChecker(), AuthChecker()])

        facts = runner.run_for_task(task, FIXTURE_APP)

        self.assertEqual(facts.facts["callgraph"]["entry_function"], "read_user")
        self.assertIn("require_user", facts.facts["auth"]["auth_middleware"])
        self.assertEqual(facts.facts["auth"]["principal_source"], "dependency:require_user->current_user")
        self.assertIn("user_id", facts.facts["auth"]["client_id_sources"])
        self.assertGreaterEqual(len(facts.evidence_refs), 2)


if __name__ == "__main__":
    unittest.main()
