"""Task lifecycle persistence for the scan pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from code_scan_agent.models import ScanEvent, ScanTask
from code_scan_agent.storage import ArtifactStore

TASK_RUNNABLE_STATUSES = {"pending", "running", "facts_ready", "failed"}


@dataclass(slots=True)
class TaskManager:
    """Persist task snapshots and task-level lifecycle events."""

    artifact_store: ArtifactStore
    tracked_task_ids: list[str] = field(default_factory=list)
    scan_dir: Path | None = None
    scan_id: str | None = None
    next_event_counter: int = 1
    last_event_id: str | None = None
    _tasks_by_id: dict[str, ScanTask] = field(default_factory=dict)

    def initialize(
        self,
        scan_dir: str | Path,
        scan_id: str,
        tasks: list[ScanTask],
        *,
        next_event_counter: int = 1,
    ) -> None:
        self.scan_dir = Path(scan_dir).expanduser().resolve()
        self.scan_id = scan_id
        self.next_event_counter = max(1, next_event_counter)
        self.tracked_task_ids = [task.task_id for task in tasks]
        self._tasks_by_id = {task.task_id: task for task in tasks}
        self._write_tasks_snapshot()

    def load(
        self,
        scan_dir: str | Path,
        scan_id: str,
        *,
        next_event_counter: int = 1,
    ) -> list[ScanTask]:
        resolved_scan_dir = Path(scan_dir).expanduser().resolve()
        payload = self.artifact_store.read_json(resolved_scan_dir / "tasks.json")
        tasks = [ScanTask.from_dict(item) for item in payload]
        self.initialize(
            scan_dir=resolved_scan_dir,
            scan_id=scan_id,
            tasks=tasks,
            next_event_counter=next_event_counter,
        )
        return self.snapshot()

    def iter_runnable_tasks(self) -> list[ScanTask]:
        return [
            self._tasks_by_id[task_id]
            for task_id in self.tracked_task_ids
            if self._tasks_by_id[task_id].status in TASK_RUNNABLE_STATUSES
        ]

    def snapshot(self) -> list[ScanTask]:
        return [self._tasks_by_id[task_id] for task_id in self.tracked_task_ids]

    def iter_tasks_with_status(self, *statuses: str) -> list[ScanTask]:
        selected = set(statuses)
        return [
            self._tasks_by_id[task_id]
            for task_id in self.tracked_task_ids
            if self._tasks_by_id[task_id].status in selected
        ]

    def start_task(self, task_id: str, scanner_ids: list[str]) -> None:
        task = self._require_task(task_id)
        if task.status == "failed" and task.started_at is not None:
            task.retry_count += 1
        now = _timestamp()
        task.status = "running"
        task.last_error = None
        task.started_at = task.started_at or now
        task.updated_at = now
        task.completed_at = None
        task.scanner_ids = _deduplicate_strings(scanner_ids)
        task.completed_scanners = [item for item in task.completed_scanners if item in task.scanner_ids]
        self._write_tasks_snapshot()
        self._append_event(
            phase="scanning",
            event_type="task_started",
            task=task,
            status=task.status,
            payload={"scanner_ids": task.scanner_ids},
        )

    def mark_facts_ready(self, task_id: str) -> None:
        task = self._require_task(task_id)
        task.status = "facts_ready"
        task.last_error = None
        task.updated_at = _timestamp()
        self._write_tasks_snapshot()
        self._append_event(
            phase="scanning",
            event_type="task_facts_ready",
            task=task,
            status=task.status,
            payload={"completed_scanners": task.completed_scanners},
        )

    def mark_scanner_finished(self, task_id: str, scanner_id: str) -> None:
        task = self._require_task(task_id)
        cleaned_scanner_id = str(scanner_id).strip()
        if cleaned_scanner_id and cleaned_scanner_id not in task.completed_scanners:
            task.completed_scanners.append(cleaned_scanner_id)
            task.updated_at = _timestamp()
            self._write_tasks_snapshot()
        self._append_event(
            phase="scanning",
            event_type="scanner_finished",
            task=task,
            status=task.status,
            scanner_id=cleaned_scanner_id or None,
            payload={"completed_scanners": task.completed_scanners},
        )

    def mark_task_completed(self, task_id: str) -> None:
        task = self._require_task(task_id)
        now = _timestamp()
        task.status = "completed"
        task.last_error = None
        task.updated_at = now
        task.completed_at = now
        self._write_tasks_snapshot()
        self._append_event(
            phase="scanning",
            event_type="task_completed",
            task=task,
            status=task.status,
            payload={"completed_scanners": task.completed_scanners},
        )

    def mark_task_failed(self, task_id: str, error: Exception) -> None:
        task = self._require_task(task_id)
        task.status = "failed"
        task.last_error = str(error)
        task.updated_at = _timestamp()
        task.completed_at = None
        self._write_tasks_snapshot()
        self._append_event(
            phase="scanning",
            event_type="task_failed",
            task=task,
            status=task.status,
            payload={
                "error": str(error),
                "retry_count": task.retry_count,
            },
        )

    def mark_task_verified(self, task_id: str, verdict: str) -> None:
        task = self._require_task(task_id)
        task.status = "verified"
        task.last_error = None
        task.updated_at = _timestamp()
        self._write_tasks_snapshot()
        self._append_event(
            phase="verifying",
            event_type="task_verified",
            task=task,
            status=task.status,
            payload={"verdict": verdict},
        )

    def mark_task_discarded(self, task_id: str, verdict: str) -> None:
        task = self._require_task(task_id)
        task.status = "discarded"
        task.last_error = None
        task.updated_at = _timestamp()
        self._write_tasks_snapshot()
        self._append_event(
            phase="verifying",
            event_type="task_discarded",
            task=task,
            status=task.status,
            payload={"verdict": verdict},
        )

    def _require_task(self, task_id: str) -> ScanTask:
        if task_id not in self._tasks_by_id:
            raise KeyError(f"unknown task_id: {task_id}")
        return self._tasks_by_id[task_id]

    def _write_tasks_snapshot(self) -> None:
        if self.scan_dir is None:
            raise RuntimeError("task manager is not initialized")
        self.artifact_store.write_json(self.scan_dir / "tasks.json", self.snapshot())

    def _append_event(
        self,
        *,
        phase: str,
        event_type: str,
        task: ScanTask,
        status: str,
        payload: dict[str, object] | None = None,
        scanner_id: str | None = None,
    ) -> None:
        if self.scan_dir is None or self.scan_id is None:
            raise RuntimeError("task manager is not initialized")
        event = ScanEvent(
            event_id=f"evt-{self.next_event_counter:04d}",
            scan_id=self.scan_id,
            phase=phase,
            event_type=event_type,
            status=status,
            task_id=task.task_id,
            scanner_id=scanner_id,
            created_at=_timestamp(),
            payload=payload or {},
        )
        self.artifact_store.append_jsonl(self.scan_dir / "events.jsonl", event)
        self.last_event_id = event.event_id
        self.next_event_counter += 1


def _deduplicate_strings(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = str(value).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        result.append(cleaned)
    return result


def _timestamp() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat().replace("+00:00", "Z")
