"""Runtime-state and observability artifact contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .base import ArtifactModel, ModelValidationError

RUN_PHASES = {
    "created",
    "discovering",
    "planning",
    "preflight",
    "scanning",
    "aggregating",
    "verifying",
    "completed",
    "failed",
    "partially_completed",
}


@dataclass(slots=True)
class ScanRunState(ArtifactModel):
    scan_id: str
    status: str = "created"
    current_phase: str = "created"
    completed_phases: list[str] = field(default_factory=list)
    last_successful_checkpoint: str | None = None
    last_event_id: str | None = None
    last_error: str | None = None
    last_error_category: str | None = None
    last_error_retryable: bool | None = None
    provider_preflight_status: str | None = None
    started_at: str | None = None
    updated_at: str | None = None
    finished_at: str | None = None

    def __post_init__(self) -> None:
        self.scan_id = _clean_required(self.scan_id, "ScanRunState.scan_id")
        self.status = _clean_phase(self.status, "ScanRunState.status")
        self.current_phase = _clean_phase(self.current_phase, "ScanRunState.current_phase")
        self.completed_phases = [_clean_phase(phase, "ScanRunState.completed_phases") for phase in self.completed_phases]
        self.last_successful_checkpoint = _clean_optional(self.last_successful_checkpoint)
        self.last_event_id = _clean_optional(self.last_event_id)
        self.last_error = _clean_optional(self.last_error)
        self.last_error_category = _clean_optional(self.last_error_category)
        self.provider_preflight_status = _clean_optional(self.provider_preflight_status)
        self.started_at = _clean_optional(self.started_at)
        self.updated_at = _clean_optional(self.updated_at)
        self.finished_at = _clean_optional(self.finished_at)


@dataclass(slots=True)
class ProviderPreflightReport(ArtifactModel):
    provider: str
    purpose: str
    status: Literal["passed", "failed", "skipped"]
    models: list[str] = field(default_factory=list)
    checked_at: str | None = None
    error_message: str | None = None
    error_category: str | None = None
    retryable: bool | None = None

    def __post_init__(self) -> None:
        self.provider = _clean_required(self.provider, "ProviderPreflightReport.provider")
        self.purpose = _clean_required(self.purpose, "ProviderPreflightReport.purpose")
        self.models = _unique_strings(self.models)
        self.checked_at = _clean_optional(self.checked_at)
        self.error_message = _clean_optional(self.error_message)
        self.error_category = _clean_optional(self.error_category)


@dataclass(slots=True)
class ScanEvent(ArtifactModel):
    event_id: str
    scan_id: str
    phase: str
    event_type: str
    status: str
    created_at: str
    task_id: str | None = None
    scanner_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.event_id = _clean_required(self.event_id, "ScanEvent.event_id")
        self.scan_id = _clean_required(self.scan_id, "ScanEvent.scan_id")
        self.phase = _clean_phase(self.phase, "ScanEvent.phase")
        self.event_type = _clean_required(self.event_type, "ScanEvent.event_type")
        self.status = _clean_required(self.status, "ScanEvent.status")
        self.created_at = _clean_required(self.created_at, "ScanEvent.created_at")
        self.task_id = _clean_optional(self.task_id)
        self.scanner_id = _clean_optional(self.scanner_id)
        if not isinstance(self.payload, dict):
            raise ModelValidationError("ScanEvent.payload must be a mapping")


@dataclass(slots=True)
class TaskFailureRecord(ArtifactModel):
    task_id: str
    stage: str
    error_type: str
    retryable: bool
    attempt: int
    message: str
    related_artifacts: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.task_id = _clean_required(self.task_id, "TaskFailureRecord.task_id")
        self.stage = _clean_required(self.stage, "TaskFailureRecord.stage")
        self.error_type = _clean_required(self.error_type, "TaskFailureRecord.error_type")
        self.message = _clean_required(self.message, "TaskFailureRecord.message")
        if self.attempt < 0:
            raise ModelValidationError("TaskFailureRecord.attempt must be >= 0")
        self.related_artifacts = _unique_strings(self.related_artifacts)


@dataclass(slots=True)
class AgentRunRecord(ArtifactModel):
    scan_id: str
    role: Literal["script_planner", "scanner", "verifier"]
    agent_name: str
    attempt_id: str
    model: str
    tool_profile: str
    transcript_path: str
    started_at: str
    task_id: str | None = None
    allowed_tools: list[str] = field(default_factory=list)
    status: Literal["running", "completed", "failed", "cancelled"] = "running"
    llm_call_count: int = 0
    tool_call_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    result_path: str | None = None
    finished_at: str | None = None

    def __post_init__(self) -> None:
        self.scan_id = _clean_required(self.scan_id, "AgentRunRecord.scan_id")
        self.agent_name = _clean_required(self.agent_name, "AgentRunRecord.agent_name")
        self.attempt_id = _clean_required(self.attempt_id, "AgentRunRecord.attempt_id")
        self.model = _clean_required(self.model, "AgentRunRecord.model")
        self.tool_profile = _clean_required(self.tool_profile, "AgentRunRecord.tool_profile")
        self.transcript_path = _clean_required(self.transcript_path, "AgentRunRecord.transcript_path")
        self.started_at = _clean_required(self.started_at, "AgentRunRecord.started_at")
        self.task_id = _clean_optional(self.task_id)
        self.allowed_tools = _unique_strings(self.allowed_tools)
        self.result_path = _clean_optional(self.result_path)
        self.finished_at = _clean_optional(self.finished_at)
        for field_name in ("llm_call_count", "tool_call_count", "prompt_tokens", "completion_tokens"):
            if getattr(self, field_name) < 0:
                raise ModelValidationError(f"AgentRunRecord.{field_name} must be >= 0")


@dataclass(slots=True)
class ScanSummary(ArtifactModel):
    scan_id: str
    project_root: str
    requested_categories: list[str]
    interface_count: int = 0
    planned_task_count: int = 0
    task_count: int = 0
    task_limit: int | None = None
    completed_task_count: int = 0
    failed_task_count: int = 0
    agent_attempt_count: int = 0
    llm_call_count: int = 0
    tool_call_count: int = 0
    estimated_preflight_call_count: int = 0
    estimated_scanner_call_count: int = 0
    estimated_verifier_call_count: int = 0
    estimated_llm_call_count: int = 0
    high_cost_run: bool = False
    cost_warning: str | None = None
    scanner_retry_count: int = 0
    insufficient_evidence_count: int = 0
    raw_finding_count: int = 0
    candidate_finding_count: int = 0
    verified_finding_count: int = 0
    final_confirmed_count: int = 0
    provider_preflight_status: str | None = None
    provider_preflight_checked_at: str | None = None
    provider_preflight_models: list[str] = field(default_factory=list)
    last_error_category: str | None = None
    last_error_retryable: bool | None = None
    started_at: str | None = None
    finished_at: str | None = None
    status: str = "created"

    def __post_init__(self) -> None:
        self.scan_id = _clean_required(self.scan_id, "ScanSummary.scan_id")
        self.project_root = _clean_required(self.project_root, "ScanSummary.project_root")
        self.requested_categories = _unique_strings(self.requested_categories, allow_empty=False)
        self.cost_warning = _clean_optional(self.cost_warning)
        self.provider_preflight_status = _clean_optional(self.provider_preflight_status)
        self.provider_preflight_checked_at = _clean_optional(self.provider_preflight_checked_at)
        self.provider_preflight_models = _unique_strings(self.provider_preflight_models)
        self.last_error_category = _clean_optional(self.last_error_category)
        self.started_at = _clean_optional(self.started_at)
        self.finished_at = _clean_optional(self.finished_at)
        self.status = _clean_phase(self.status, "ScanSummary.status")
        for field_name in (
            "interface_count",
            "planned_task_count",
            "task_count",
            "completed_task_count",
            "failed_task_count",
            "agent_attempt_count",
            "llm_call_count",
            "tool_call_count",
            "estimated_preflight_call_count",
            "estimated_scanner_call_count",
            "estimated_verifier_call_count",
            "estimated_llm_call_count",
            "scanner_retry_count",
            "insufficient_evidence_count",
            "raw_finding_count",
            "candidate_finding_count",
            "verified_finding_count",
            "final_confirmed_count",
        ):
            if getattr(self, field_name) < 0:
                raise ModelValidationError(f"ScanSummary.{field_name} must be >= 0")
        if self.task_limit is not None and self.task_limit < 1:
            raise ModelValidationError("ScanSummary.task_limit must be >= 1 when provided")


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


def _clean_phase(value: str, field_name: str) -> str:
    cleaned = _clean_required(value, field_name)
    if cleaned not in RUN_PHASES:
        raise ModelValidationError(f"{field_name} must be one of {sorted(RUN_PHASES)}")
    return cleaned


def _unique_strings(values: list[str], allow_empty: bool = True) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = str(value).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        result.append(cleaned)
    if not allow_empty and not result:
        raise ModelValidationError("at least one non-empty value is required")
    return result
