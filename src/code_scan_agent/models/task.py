"""Task- and checker-level artifact contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .base import ArtifactModel, ModelValidationError
from .interface import EvidenceRef, TaskTarget

TASK_STATUSES = {
    "pending",
    "running",
    "facts_ready",
    "completed",
    "failed",
    "verified",
    "discarded",
    "aggregated",
}


@dataclass(slots=True)
class ScanTask(ArtifactModel):
    task_id: str
    interface_id: str
    requested_categories: list[str]
    target: TaskTarget
    status: str = "pending"
    scanner_ids: list[str] = field(default_factory=list)
    completed_scanners: list[str] = field(default_factory=list)
    retry_count: int = 0
    last_error: str | None = None
    started_at: str | None = None
    updated_at: str | None = None
    completed_at: str | None = None

    def __post_init__(self) -> None:
        self.task_id = _clean_required(self.task_id, "ScanTask.task_id")
        self.interface_id = _clean_required(self.interface_id, "ScanTask.interface_id")
        self.requested_categories = _unique_strings(self.requested_categories, "ScanTask.requested_categories")
        self.scanner_ids = _unique_strings(self.scanner_ids, "ScanTask.scanner_ids", allow_empty=True)
        self.completed_scanners = _unique_strings(
            self.completed_scanners,
            "ScanTask.completed_scanners",
            allow_empty=True,
        )
        self.status = _clean_required(self.status, "ScanTask.status")
        if self.status not in TASK_STATUSES:
            raise ModelValidationError(f"unsupported ScanTask.status: {self.status}")
        if self.retry_count < 0:
            raise ModelValidationError("ScanTask.retry_count must be >= 0")
        self.last_error = _clean_optional(self.last_error)
        self.started_at = _clean_optional(self.started_at)
        self.updated_at = _clean_optional(self.updated_at)
        self.completed_at = _clean_optional(self.completed_at)


@dataclass(slots=True)
class TaskFacts(ArtifactModel):
    task_id: str
    interface_id: str
    checker_version: str
    facts: dict[str, dict[str, Any]]
    relevant_files: list[str] = field(default_factory=list)
    evidence_refs: list[EvidenceRef] = field(default_factory=list)
    created_at: str | None = None

    def __post_init__(self) -> None:
        self.task_id = _clean_required(self.task_id, "TaskFacts.task_id")
        self.interface_id = _clean_required(self.interface_id, "TaskFacts.interface_id")
        self.checker_version = _clean_required(self.checker_version, "TaskFacts.checker_version")
        if not isinstance(self.facts, dict):
            raise ModelValidationError("TaskFacts.facts must be a mapping")
        self.relevant_files = _unique_strings(self.relevant_files, "TaskFacts.relevant_files", allow_empty=True)
        self.created_at = _clean_optional(self.created_at)


def _clean_required(value: str, field_name: str) -> str:
    cleaned = str(value).strip()
    if not cleaned:
        raise ModelValidationError(f"{field_name} must not be empty")
    return cleaned


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _unique_strings(values: list[str], field_name: str, allow_empty: bool = False) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = str(value).strip()
        if not cleaned:
            continue
        if cleaned in seen:
            continue
        seen.add(cleaned)
        result.append(cleaned)
    if not allow_empty and not result:
        raise ModelValidationError(f"{field_name} must not be empty")
    return result
