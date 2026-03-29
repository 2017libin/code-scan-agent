"""Unit tests for code_scan_agent.storage."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from code_scan_agent.models import ScanEvent, ScanSummary
from code_scan_agent.storage import ArtifactStore


class ArtifactStoreTests(unittest.TestCase):
    def test_store_writes_json_and_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            runs_dir = Path(tmp_dir) / "artifacts" / "runs"
            store = ArtifactStore(runs_dir=runs_dir)
            scan_dir = store.create_run_dir("scan-001")

            summary = ScanSummary(
                scan_id="scan-001",
                project_root="/tmp/project",
                requested_categories=["authorization"],
                status="created",
            )
            event = ScanEvent(
                event_id="evt-0001",
                scan_id="scan-001",
                phase="created",
                event_type="phase_started",
                status="created",
                created_at="2026-03-29T00:00:00Z",
            )

            store.write_json(scan_dir / "summary.json", summary)
            store.append_jsonl(scan_dir / "events.jsonl", event)

            self.assertEqual(store.read_json(scan_dir / "summary.json")["scan_id"], "scan-001")
            self.assertEqual(store.read_jsonl(scan_dir / "events.jsonl")[0]["event_id"], "evt-0001")
            self.assertTrue((scan_dir / "agent_runs").exists())
            self.assertTrue((scan_dir / "logs").exists())

    def test_write_jsonl_rewrites_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            runs_dir = Path(tmp_dir) / "artifacts" / "runs"
            store = ArtifactStore(runs_dir=runs_dir)
            scan_dir = store.create_run_dir("scan-001")
            path = scan_dir / "events.jsonl"

            store.write_jsonl(
                path,
                [
                    ScanEvent(
                        event_id="evt-0001",
                        scan_id="scan-001",
                        phase="created",
                        event_type="phase_started",
                        status="created",
                        created_at="2026-03-29T00:00:00Z",
                    )
                ],
            )
            store.write_jsonl(path, [])

            self.assertEqual(store.read_jsonl(path), [])


if __name__ == "__main__":
    unittest.main()
