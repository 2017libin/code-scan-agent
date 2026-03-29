"""Finding-level artifact contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .base import ArtifactModel, ModelValidationError


@dataclass(slots=True)
class RawFinding(ArtifactModel):
    task_id: str
    interface_id: str
    scanner_id: str
    findings: list[dict[str, Any]]
    based_on_facts: bool = True
    evidence_ids: list[str] = field(default_factory=list)
    created_at: str | None = None

    def __post_init__(self) -> None:
        self.task_id = _clean_required(self.task_id, "RawFinding.task_id")
        self.interface_id = _clean_required(self.interface_id, "RawFinding.interface_id")
        self.scanner_id = _clean_required(self.scanner_id, "RawFinding.scanner_id")
        if not isinstance(self.findings, list):
            raise ModelValidationError("RawFinding.findings must be a list")
        self.evidence_ids = _unique_strings(self.evidence_ids)
        self.created_at = _clean_optional(self.created_at)


@dataclass(slots=True)
class CandidateFinding(ArtifactModel):
    candidate_id: str
    scan_id: str
    interface_id: str
    category: str
    normalized_title: str
    scanner_ids: list[str] = field(default_factory=list)
    raw_finding_ids: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    title: str | None = None
    summary: str | None = None
    severity: str | None = None
    verdicts: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    source_files: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.candidate_id = _clean_required(self.candidate_id, "CandidateFinding.candidate_id")
        self.scan_id = _clean_required(self.scan_id, "CandidateFinding.scan_id")
        self.interface_id = _clean_required(self.interface_id, "CandidateFinding.interface_id")
        self.category = _clean_required(self.category, "CandidateFinding.category")
        self.normalized_title = _clean_required(
            self.normalized_title,
            "CandidateFinding.normalized_title",
        )
        self.scanner_ids = _unique_strings(self.scanner_ids)
        self.raw_finding_ids = _unique_strings(self.raw_finding_ids)
        self.evidence_ids = _unique_strings(self.evidence_ids)
        self.title = _clean_optional(self.title)
        self.summary = _clean_optional(self.summary)
        self.severity = _clean_optional(self.severity)
        self.verdicts = _unique_strings(self.verdicts)
        self.evidence = _unique_strings(self.evidence)
        self.source_files = _unique_strings(self.source_files)


@dataclass(slots=True)
class VerifiedFinding(ArtifactModel):
    scan_id: str
    interface_id: str
    category: str
    verdict: str
    final_severity: str
    confidence: str
    title: str
    summary: str
    evidence: list[str]
    source_files: list[str]
    recommendation: str
    evidence_ids: list[str] = field(default_factory=list)
    created_at: str | None = None

    def __post_init__(self) -> None:
        self.scan_id = _clean_required(self.scan_id, "VerifiedFinding.scan_id")
        self.interface_id = _clean_required(self.interface_id, "VerifiedFinding.interface_id")
        self.category = _clean_required(self.category, "VerifiedFinding.category")
        self.verdict = _clean_required(self.verdict, "VerifiedFinding.verdict")
        self.final_severity = _clean_required(self.final_severity, "VerifiedFinding.final_severity")
        self.confidence = _clean_required(self.confidence, "VerifiedFinding.confidence")
        self.title = _clean_required(self.title, "VerifiedFinding.title")
        self.summary = _clean_required(self.summary, "VerifiedFinding.summary")
        self.recommendation = _clean_required(self.recommendation, "VerifiedFinding.recommendation")
        self.evidence = _unique_strings(self.evidence, allow_empty=False)
        self.source_files = _unique_strings(self.source_files, allow_empty=False)
        self.evidence_ids = _unique_strings(self.evidence_ids)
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
