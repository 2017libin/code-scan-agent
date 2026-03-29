"""Structured decision protocols for scanners and verifiers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from .base import ArtifactModel, ModelValidationError


@dataclass(slots=True)
class ScannerDecision(ArtifactModel):
    verdict: Literal["confirmed", "suspicious", "none", "insufficient_evidence"]
    category: str
    title: str
    summary: str
    confidence: str
    referenced_evidence_ids: list[str] = field(default_factory=list)
    rationale: list[str] = field(default_factory=list)
    follow_up: str | None = None

    def __post_init__(self) -> None:
        self.category = _clean_required(self.category, "ScannerDecision.category")
        self.title = _clean_required(self.title, "ScannerDecision.title")
        self.summary = _clean_required(self.summary, "ScannerDecision.summary")
        self.confidence = _clean_required(self.confidence, "ScannerDecision.confidence")
        self.referenced_evidence_ids = _unique_strings(self.referenced_evidence_ids)
        self.rationale = _unique_strings(self.rationale)
        self.follow_up = _clean_optional(self.follow_up)


@dataclass(slots=True)
class VerifierDecision(ArtifactModel):
    verdict: Literal["confirmed", "discarded", "needs_review"]
    final_severity: str
    confidence: str
    title: str
    summary: str
    recommendation: str
    evidence_ids: list[str] = field(default_factory=list)
    disagreement_note: str | None = None

    def __post_init__(self) -> None:
        self.final_severity = _clean_required(self.final_severity, "VerifierDecision.final_severity")
        self.confidence = _clean_required(self.confidence, "VerifierDecision.confidence")
        self.title = _clean_required(self.title, "VerifierDecision.title")
        self.summary = _clean_required(self.summary, "VerifierDecision.summary")
        self.recommendation = _clean_required(self.recommendation, "VerifierDecision.recommendation")
        self.evidence_ids = _unique_strings(self.evidence_ids)
        self.disagreement_note = _clean_optional(self.disagreement_note)


@dataclass(slots=True)
class RepairResult(ArtifactModel):
    action: Literal["reused", "generated", "patched"]
    script_path: str
    validation_status: Literal["passed", "failed"]
    change_summary: str
    referenced_artifacts: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.script_path = _clean_required(self.script_path, "RepairResult.script_path")
        self.change_summary = _clean_required(self.change_summary, "RepairResult.change_summary")
        self.referenced_artifacts = _unique_strings(self.referenced_artifacts)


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


def _unique_strings(values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = str(value).strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        result.append(cleaned)
    return result
