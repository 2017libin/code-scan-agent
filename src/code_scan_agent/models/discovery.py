"""Registry and discovery artifact contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .base import ArtifactModel, ModelValidationError


@dataclass(slots=True)
class ScannerDefinition(ArtifactModel):
    scanner_id: str
    name: str
    description: str
    prompt_path: str

    def __post_init__(self) -> None:
        self.scanner_id = _clean_required(self.scanner_id, "ScannerDefinition.scanner_id")
        self.name = _clean_required(self.name, "ScannerDefinition.name")
        self.description = _clean_required(self.description, "ScannerDefinition.description")
        self.prompt_path = _clean_required(self.prompt_path, "ScannerDefinition.prompt_path")


@dataclass(slots=True)
class ScanRequest(ArtifactModel):
    scan_id: str
    project_root: str
    requested_categories: list[str]
    output_dir: str

    def __post_init__(self) -> None:
        self.scan_id = _clean_required(self.scan_id, "ScanRequest.scan_id")
        self.project_root = _clean_required(self.project_root, "ScanRequest.project_root")
        self.output_dir = _clean_required(self.output_dir, "ScanRequest.output_dir")
        self.requested_categories = _unique_strings(self.requested_categories, "ScanRequest.requested_categories")


@dataclass(slots=True)
class ArchitectureProfile(ArtifactModel):
    confidence: float
    languages: list[str] = field(default_factory=list)
    frameworks: list[str] = field(default_factory=list)
    route_styles: list[str] = field(default_factory=list)
    api_entrypoints: list[str] = field(default_factory=list)
    openapi_sources: list[str] = field(default_factory=list)
    service_roots: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.languages = _unique_strings(self.languages, "ArchitectureProfile.languages", allow_empty=True)
        self.frameworks = _unique_strings(self.frameworks, "ArchitectureProfile.frameworks", allow_empty=True)
        self.route_styles = _unique_strings(self.route_styles, "ArchitectureProfile.route_styles", allow_empty=True)
        self.api_entrypoints = _unique_strings(
            self.api_entrypoints,
            "ArchitectureProfile.api_entrypoints",
            allow_empty=True,
        )
        self.openapi_sources = _unique_strings(
            self.openapi_sources,
            "ArchitectureProfile.openapi_sources",
            allow_empty=True,
        )
        self.service_roots = _unique_strings(self.service_roots, "ArchitectureProfile.service_roots", allow_empty=True)
        self.evidence = _unique_strings(self.evidence, "ArchitectureProfile.evidence", allow_empty=True)
        if not 0.0 <= self.confidence <= 1.0:
            raise ModelValidationError("ArchitectureProfile.confidence must be between 0.0 and 1.0")


@dataclass(slots=True)
class ScriptCapability(ArtifactModel):
    kind: str
    input_mode: str
    languages: list[str] = field(default_factory=list)
    frameworks: list[str] = field(default_factory=list)
    route_styles: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.kind = _clean_required(self.kind, "ScriptCapability.kind")
        self.input_mode = _clean_required(self.input_mode, "ScriptCapability.input_mode")
        self.languages = _unique_strings(self.languages, "ScriptCapability.languages", allow_empty=True)
        self.frameworks = _unique_strings(self.frameworks, "ScriptCapability.frameworks", allow_empty=True)
        self.route_styles = _unique_strings(self.route_styles, "ScriptCapability.route_styles", allow_empty=True)


@dataclass(slots=True)
class ScriptMatch(ArtifactModel):
    kind: str
    path: str
    confidence: float
    reason: str
    source: str
    input_mode: str | None = None
    matched_frameworks: list[str] = field(default_factory=list)
    matched_route_styles: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.kind = _clean_required(self.kind, "ScriptMatch.kind")
        self.path = _clean_required(self.path, "ScriptMatch.path")
        self.reason = _clean_required(self.reason, "ScriptMatch.reason")
        self.source = _clean_required(self.source, "ScriptMatch.source")
        self.input_mode = _clean_optional(self.input_mode)
        self.matched_frameworks = _unique_strings(
            self.matched_frameworks,
            "ScriptMatch.matched_frameworks",
            allow_empty=True,
        )
        self.matched_route_styles = _unique_strings(
            self.matched_route_styles,
            "ScriptMatch.matched_route_styles",
            allow_empty=True,
        )
        if not 0.0 <= self.confidence <= 1.0:
            raise ModelValidationError("ScriptMatch.confidence must be between 0.0 and 1.0")


@dataclass(slots=True)
class ValidationReport(ArtifactModel):
    sampled_files: list[str] = field(default_factory=list)
    checked_interfaces: int = 0
    matched: int = 0
    mismatched: int = 0
    missing: int = 0
    extra: int = 0
    precision: float | None = None
    recall_hint: float | None = None
    needs_regeneration: bool = False

    def __post_init__(self) -> None:
        self.sampled_files = _unique_strings(self.sampled_files, "ValidationReport.sampled_files", allow_empty=True)
        for field_name in ("checked_interfaces", "matched", "mismatched", "missing", "extra"):
            if getattr(self, field_name) < 0:
                raise ModelValidationError(f"ValidationReport.{field_name} must be >= 0")
        if self.precision is not None and not 0.0 <= self.precision <= 1.0:
            raise ModelValidationError("ValidationReport.precision must be between 0.0 and 1.0")
        if self.recall_hint is not None and not 0.0 <= self.recall_hint <= 1.0:
            raise ModelValidationError("ValidationReport.recall_hint must be between 0.0 and 1.0")


@dataclass(slots=True)
class DiscoveryGenerationRequest(ArtifactModel):
    scan_id: str
    trigger: str
    attempt: int
    architecture_summary: dict[str, Any] = field(default_factory=dict)
    target_contract: dict[str, Any] = field(default_factory=dict)
    context_files: list[dict[str, Any]] = field(default_factory=list)
    output_script_path: str = ""

    def __post_init__(self) -> None:
        self.scan_id = _clean_required(self.scan_id, "DiscoveryGenerationRequest.scan_id")
        self.trigger = _clean_required(self.trigger, "DiscoveryGenerationRequest.trigger")
        self.output_script_path = _clean_required(
            self.output_script_path,
            "DiscoveryGenerationRequest.output_script_path",
        )
        if self.attempt < 1:
            raise ModelValidationError("DiscoveryGenerationRequest.attempt must be >= 1")


@dataclass(slots=True)
class DiscoveryRepairRequest(ArtifactModel):
    scan_id: str
    trigger: str
    attempt: int
    base_script_path: str
    base_script_digest: str | None = None
    runner_error: str | None = None
    validation_summary: dict[str, Any] = field(default_factory=dict)
    diff_examples: list[dict[str, Any]] = field(default_factory=list)
    context_files: list[dict[str, Any]] = field(default_factory=list)
    output_script_path: str = ""

    def __post_init__(self) -> None:
        self.scan_id = _clean_required(self.scan_id, "DiscoveryRepairRequest.scan_id")
        self.trigger = _clean_required(self.trigger, "DiscoveryRepairRequest.trigger")
        self.base_script_path = _clean_required(
            self.base_script_path,
            "DiscoveryRepairRequest.base_script_path",
        )
        self.output_script_path = _clean_required(
            self.output_script_path,
            "DiscoveryRepairRequest.output_script_path",
        )
        self.base_script_digest = _clean_optional(self.base_script_digest)
        self.runner_error = _clean_optional(self.runner_error)
        if self.attempt < 1:
            raise ModelValidationError("DiscoveryRepairRequest.attempt must be >= 1")


@dataclass(slots=True)
class DiscoveryAttemptRecord(ArtifactModel):
    attempt: int
    kind: str
    script_path: str
    status: str
    started_at: str
    finished_at: str
    runner_success: bool | None = None
    validator_success: bool | None = None
    notes: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.kind = _clean_required(self.kind, "DiscoveryAttemptRecord.kind")
        self.script_path = _clean_required(self.script_path, "DiscoveryAttemptRecord.script_path")
        self.status = _clean_required(self.status, "DiscoveryAttemptRecord.status")
        self.started_at = _clean_required(self.started_at, "DiscoveryAttemptRecord.started_at")
        self.finished_at = _clean_required(self.finished_at, "DiscoveryAttemptRecord.finished_at")
        self.notes = _unique_strings(self.notes, "DiscoveryAttemptRecord.notes", allow_empty=True)
        if self.attempt < 0:
            raise ModelValidationError("DiscoveryAttemptRecord.attempt must be >= 0")


@dataclass(slots=True)
class LlmValidationReport(ArtifactModel):
    verdict: str
    summary: str
    likely_causes: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    recommended_action: str = ""
    needs_regeneration: bool = False

    def __post_init__(self) -> None:
        self.verdict = _clean_required(self.verdict, "LlmValidationReport.verdict")
        self.summary = _clean_required(self.summary, "LlmValidationReport.summary")
        self.recommended_action = _clean_required(
            self.recommended_action,
            "LlmValidationReport.recommended_action",
        )
        self.likely_causes = _unique_strings(
            self.likely_causes,
            "LlmValidationReport.likely_causes",
            allow_empty=True,
        )
        self.evidence = _unique_strings(self.evidence, "LlmValidationReport.evidence", allow_empty=True)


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
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        result.append(cleaned)
    if not allow_empty and not result:
        raise ModelValidationError(f"{field_name} must not be empty")
    return result
