"""Unit tests for code_scan_agent.models."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from code_scan_agent.models import (
    CodeSpan,
    EvidenceRef,
    ModelValidationError,
    ScanRunState,
    ScanTask,
    TaskFacts,
    TaskTarget,
)


class ArtifactModelTests(unittest.TestCase):
    def test_scan_task_round_trips_nested_target(self) -> None:
        task = ScanTask.from_dict(
            {
                "task_id": "task-001",
                "interface_id": "iface-001",
                "requested_categories": ["authorization", "authorization"],
                "target": {
                    "method": "post",
                    "path": "/users/{id}",
                    "file_path": "app/api.py",
                    "line": 42,
                },
                "scanner_ids": ["authorization"],
            }
        )

        self.assertEqual(task.target.method, "POST")
        self.assertEqual(task.requested_categories, ["authorization"])
        self.assertEqual(task.as_dict()["target"]["line"], 42)

    def test_task_facts_round_trip_preserves_evidence_refs(self) -> None:
        facts = TaskFacts(
            task_id="task-001",
            interface_id="iface-001",
            checker_version="auth-checker@v1",
            facts={"auth": {"guard_present": False}},
            relevant_files=["app/api.py"],
            evidence_refs=[
                EvidenceRef(
                    evidence_id="evi-001",
                    kind="route_handler",
                    span=CodeSpan(file_path="app/api.py", start_line=40, end_line=55),
                    source="auth_checker",
                    reason="handler has no ownership check",
                )
            ],
        )

        restored = TaskFacts.from_dict(facts.as_dict())

        self.assertEqual(restored.evidence_refs[0].span.start_line, 40)
        self.assertEqual(restored.relevant_files, ["app/api.py"])
        self.assertEqual(restored.facts["auth"]["guard_present"], False)

    def test_invalid_code_span_is_rejected(self) -> None:
        with self.assertRaises(ModelValidationError):
            CodeSpan(file_path="demo.py", start_line=10, end_line=9)

    def test_run_state_requires_known_phase(self) -> None:
        with self.assertRaises(ModelValidationError):
            ScanRunState(scan_id="scan-001", current_phase="mystery")


if __name__ == "__main__":
    unittest.main()
