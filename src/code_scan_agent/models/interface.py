"""Interface- and evidence-level artifact contracts."""

from __future__ import annotations

from dataclasses import dataclass

from .base import ArtifactModel, ModelValidationError


@dataclass(slots=True)
class TaskTarget(ArtifactModel):
    method: str
    path: str
    file_path: str
    line: int

    def __post_init__(self) -> None:
        self.method = _clean_required(self.method, "TaskTarget.method").upper()
        self.path = _clean_required(self.path, "TaskTarget.path")
        self.file_path = _clean_required(self.file_path, "TaskTarget.file_path")
        if self.line < 1:
            raise ModelValidationError("TaskTarget.line must be >= 1")


@dataclass(slots=True)
class CodeSpan(ArtifactModel):
    file_path: str
    start_line: int
    end_line: int

    def __post_init__(self) -> None:
        self.file_path = _clean_required(self.file_path, "CodeSpan.file_path")
        if self.start_line < 1:
            raise ModelValidationError("CodeSpan.start_line must be >= 1")
        if self.end_line < self.start_line:
            raise ModelValidationError("CodeSpan.end_line must be >= start_line")


@dataclass(slots=True)
class EvidenceRef(ArtifactModel):
    evidence_id: str
    kind: str
    span: CodeSpan
    source: str
    reason: str
    content_hash: str | None = None

    def __post_init__(self) -> None:
        self.evidence_id = _clean_required(self.evidence_id, "EvidenceRef.evidence_id")
        self.kind = _clean_required(self.kind, "EvidenceRef.kind")
        self.source = _clean_required(self.source, "EvidenceRef.source")
        self.reason = _clean_required(self.reason, "EvidenceRef.reason")
        if self.content_hash is not None:
            self.content_hash = self.content_hash.strip() or None


@dataclass(slots=True)
class InterfaceRecord(ArtifactModel):
    interface_id: str
    method: str
    path: str
    file_path: str
    line: int
    name: str | None = None
    module: str | None = None
    framework: str | None = None
    handler: str | None = None
    auth_hint: str | None = None
    input_schema_hint: str | None = None

    def __post_init__(self) -> None:
        self.interface_id = _clean_required(self.interface_id, "InterfaceRecord.interface_id")
        self.method = _clean_required(self.method, "InterfaceRecord.method").upper()
        self.path = _clean_required(self.path, "InterfaceRecord.path")
        self.file_path = _clean_required(self.file_path, "InterfaceRecord.file_path")
        if self.line < 1:
            raise ModelValidationError("InterfaceRecord.line must be >= 1")
        self.name = _clean_optional(self.name)
        self.module = _clean_optional(self.module)
        self.framework = _clean_optional(self.framework)
        self.handler = _clean_optional(self.handler)
        self.auth_hint = _clean_optional(self.auth_hint)
        self.input_schema_hint = _clean_optional(self.input_schema_hint)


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
